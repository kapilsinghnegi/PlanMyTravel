"""Wikivoyage MediaWiki Action API adapter and deterministic wikitext listing parser.

Retrieves English Wikivoyage destination guides via the official unauthenticated
MediaWiki Action API (``https://en.wikivoyage.org/w/api.php``), extracts core
travel sections (``Understand``, ``Get in``, ``Get around``, ``Stay safe``) and
structured listing templates (``{{see}}``, ``{{do}}``, ``{{eat}}``, ``{{sleep}}``),
and normalizes them conservatively as ``ReliabilityState.ESTIMATED`` evidence
with CC BY-SA 4.0 attribution.
"""

from __future__ import annotations

import logging
import re
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from planmytravel.ai.llm.errors import parse_duration
from planmytravel.ai.research.providers.contracts import (
    ProviderCategory,
    ProviderErrorCategory,
    ProviderFailure,
    ProviderItem,
    ProviderRequest,
    ProviderResult,
)
from planmytravel.ai.research.providers.reliability import (
    FreshnessState,
    ReliabilityState,
    evaluate_freshness,
)
from planmytravel.ai.research.sources import normalize_url
from planmytravel.core.config import Settings
from planmytravel.planning.geo.hierarchy import sanitize_coordinates
from planmytravel.planning.money import parse_monetary_text
from planmytravel.planning.zones import normalize_place_identity
from planmytravel.schemas.evidence import EvidenceSourceType

logger = logging.getLogger(__name__)

_LISTING_TEMPLATE_TYPES = frozenset({"see", "do", "eat", "sleep"})
_EXCLUDED_SECTIONS = frozenset(
    {
        "go next",
        "external links",
        "references",
        "see also",
        "notes",
    }
)
_TARGET_SECTION_ALIASES: dict[str, str] = {
    "understand": "Understand",
    "get in": "Get in",
    "get around": "Get around",
    "stay safe": "Stay safe",
    "see": "See",
    "do": "Do",
    "eat": "Eat",
    "sleep": "Sleep",
    "buy": "Buy",
    "drink": "Drink",
    "respect": "Respect",
    "cope": "Cope",
    "connect": "Connect",
}
_LISTING_CATEGORY_MAP: dict[str, ProviderCategory] = {
    "see": ProviderCategory.ATTRACTIONS,
    "do": ProviderCategory.ATTRACTIONS,
    "eat": ProviderCategory.RESTAURANTS,
    "sleep": ProviderCategory.ACCOMMODATION,
}

_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_REF_RE = re.compile(r"<ref\b[^>]*>.*?</ref>|<ref\b[^>]*/\s*>", re.DOTALL | re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HEADING_RE = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$", re.MULTILINE)
_EXT_LINK_RE = re.compile(r"\[(https?://[^\s\]]+)(?:\s+([^\]]+))?\]")
_BOLD_ITALIC_RE = re.compile(r"'{2,5}")
_MULTI_WS_RE = re.compile(r"[ \t]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")

# Standard positional fallback order for legacy positional Wikivoyage listings.
_POSITIONAL_LISTING_KEYS: tuple[str, ...] = (
    "name",
    "alt",
    "address",
    "directions",
    "phone",
    "url",
    "hours",
    "price",
    "lat",
    "long",
    "content",
)


@dataclass(frozen=True, slots=True)
class WikivoyageListing:
    """Deterministically parsed Wikivoyage ``{{see/do/eat/sleep}}`` entry."""

    listing_type: str
    name: str
    alt: str | None = None
    description: str | None = None
    address: str | None = None
    directions: str | None = None
    phone: str | None = None
    website: str | None = None
    wikivoyage_url: str | None = None
    hours: str | None = None
    price_text: str | None = None
    price_amount: float | None = None
    price_currency: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    checkin: str | None = None
    checkout: str | None = None
    email: str | None = None
    section: str | None = None


@dataclass(frozen=True, slots=True)
class WikivoyageArticle:
    """Resolved Wikivoyage article with extracted sections and listings."""

    canonical_title: str
    canonical_url: str
    revision_timestamp: str | None
    retrieved_at: datetime
    sections: dict[str, str] = field(default_factory=dict)
    listings: tuple[WikivoyageListing, ...] = field(default_factory=tuple)


@dataclass
class _CacheEntry:
    article: WikivoyageArticle
    expires_at: float


class WikivoyageCache:
    """In-memory TTL+LRU cache for successful Wikivoyage article fetches."""

    def __init__(self, *, ttl_seconds: int = 86_400, max_entries: int = 256) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._entries: OrderedDict[str, _CacheEntry] = OrderedDict()

    def get(self, key: str) -> WikivoyageArticle | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry.expires_at <= time.monotonic():
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return entry.article

    def set(self, key: str, article: WikivoyageArticle) -> None:
        if self.ttl_seconds <= 0:
            return
        self._entries[key] = _CacheEntry(
            article=article,
            expires_at=time.monotonic() + self.ttl_seconds,
        )
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)


def _strip_comments_and_refs(text: str) -> str:
    cleaned = _COMMENT_RE.sub("", text)
    cleaned = _REF_RE.sub("", cleaned)
    return cleaned


def _find_matching_delimiter(
    text: str,
    start: int,
    open_tok: str,
    close_tok: str,
) -> int:
    """Return index right after matching closing delimiter, or -1 if unclosed."""
    depth = 0
    i = start
    n = len(text)
    olen = len(open_tok)
    clen = len(close_tok)
    while i < n:
        if text.startswith(open_tok, i):
            depth += 1
            i += olen
        elif text.startswith(close_tok, i):
            depth -= 1
            i += clen
            if depth == 0:
                return i
        else:
            i += 1
    return -1


def _split_top_level_pipes(body: str) -> list[str]:
    """Split template body on ``|`` only at depth 0 across ``{{}}`` and ``[[]]``."""
    parts: list[str] = []
    buf: list[str] = []
    brace_depth = 0
    bracket_depth = 0
    i = 0
    n = len(body)
    while i < n:
        if body.startswith("{{", i):
            brace_depth += 1
            buf.append("{{")
            i += 2
        elif body.startswith("}}", i) and brace_depth > 0:
            brace_depth -= 1
            buf.append("}}")
            i += 2
        elif body.startswith("[[", i):
            bracket_depth += 1
            buf.append("[[")
            i += 2
        elif body.startswith("]]", i) and bracket_depth > 0:
            bracket_depth -= 1
            buf.append("]]")
            i += 2
        elif body[i] == "|" and brace_depth == 0 and bracket_depth == 0:
            parts.append("".join(buf))
            buf.clear()
            i += 1
        else:
            buf.append(body[i])
            i += 1
    parts.append("".join(buf))
    return parts


def _render_inline_template(inner: str) -> str:
    """Convert common inline Wikivoyage helper templates into plain text."""
    parts = _split_top_level_pipes(inner)
    if not parts:
        return ""
    name = parts[0].strip().lower()
    args = [p.strip() for p in parts[1:] if p.strip()]
    # Ignore pure metadata/layout templates
    if name in {
        "pagebanner",
        "quickbar",
        "routebox",
        "infobox",
        "ispartof",
        "geo",
        "mapframe",
        "mapmask",
        "outline",
        "usablecity",
        "guidecity",
        "star",
        "climate",
        "flag",
    }:
        return ""
    if name in {"km", "mi", "m", "cm", "kg"} and args:
        return f"{args[0]} {name}"
    if name == "convert" and len(args) >= 2:
        return f"{args[0]} {args[1]}"
    if name in {"jpy", "yen", "usd", "eur", "gbp", "inr", "thb", "sgd", "aud", "cad", "krw"}:
        val = next((a for a in args if "=" not in a), "")
        return f"{name.upper()} {val}".strip()
    if name in {"currency", "cost"} and len(args) >= 2:
        return f"{args[0]} {args[1]}"
    if name in {"time", "24h"} and args:
        return args[0]
    if name in {"station", "rint", "rail"} and args:
        return args[-1]
    # Named param fallback (e.g. name=... or text=...)
    for arg in args:
        if "=" in arg:
            k, v = arg.split("=", 1)
            if k.strip().lower() in {"name", "text", "label", "1"} and v.strip():
                return v.strip()
        else:
            return arg
    return ""


def _resolve_wiki_links(text: str) -> str:
    """Resolve ``[[Target|Label]]`` and ``[[File:...]]`` without inventing URLs."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("[[", i):
            end = _find_matching_delimiter(text, i, "[[", "]]")
            if end == -1:
                out.append(text[i:])
                break
            inner = text[i + 2 : end - 2].strip()
            low = inner.lower()
            if low.startswith(("file:", "image:", "category:", "media:")):
                i = end
                continue
            parts = _split_top_level_pipes(inner)
            if len(parts) >= 2 and parts[-1].strip():
                label = parts[-1].strip()
            else:
                target = parts[0].strip()
                label = target.split("#", 1)[0].split("/")[-1] if "/" in target else target
            out.append(label)
            i = end
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def clean_wikitext(raw: str) -> str:
    """Normalize inline wikitext (templates, links, tags, whitespace) deterministically."""
    if not raw:
        return ""
    text = _strip_comments_and_refs(raw)

    # Iteratively flatten inline templates from inside out (bounded iterations).
    for _ in range(4):
        if "{{" not in text:
            break
        out: list[str] = []
        i = 0
        n = len(text)
        changed = False
        while i < n:
            if text.startswith("{{", i):
                end = _find_matching_delimiter(text, i, "{{", "}}")
                if end == -1:
                    # Unclosed template: drop marker safely rather than crashing.
                    out.append(text[i + 2 :])
                    changed = True
                    break
                inner = text[i + 2 : end - 2]
                out.append(_render_inline_template(inner))
                changed = True
                i = end
            else:
                out.append(text[i])
                i += 1
        text = "".join(out)
        if not changed:
            break

    text = _resolve_wiki_links(text)
    text = _EXT_LINK_RE.sub(lambda m: (m.group(2) or m.group(1)).strip(), text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = _BOLD_ITALIC_RE.sub("", text)
    lines = [_MULTI_WS_RE.sub(" ", line).strip() for line in text.splitlines()]
    joined = "\n".join(line for line in lines if line)
    return _MULTI_NL_RE.sub("\n\n", joined).strip()


def _parse_listing_template(
    inner: str,
    *,
    article_url: str,
    section: str | None,
    context_text: str = "",
) -> WikivoyageListing | None:
    """Parse a single ``{{see/do/eat/sleep/listing}}`` template body deterministically."""
    parts = _split_top_level_pipes(inner)
    if not parts:
        return None
    template_name = parts[0].strip().lower()
    if template_name == "listing":
        listing_type = ""
    elif template_name in _LISTING_TEMPLATE_TYPES:
        listing_type = template_name
    else:
        return None

    params: dict[str, str] = {}
    positional_idx = 0
    for raw_part in parts[1:]:
        part = raw_part.strip()
        # Parameter names in MediaWiki templates are alphanumeric/underscores/hyphens;
        # avoid treating URL query strings (`https://ex.com?a=1`) as named parameters.
        eq_pos = part.find("=") if part else -1
        is_named = False
        if eq_pos > 0:
            cand_key = part[:eq_pos].strip()
            if cand_key and re.fullmatch(r"[A-Za-z0-9_-]+", cand_key):
                is_named = True
                key = cand_key.lower()
                val = part[eq_pos + 1 :].strip()
                if key not in params or val:
                    params[key] = val
        if not is_named:
            if part:
                if positional_idx < len(_POSITIONAL_LISTING_KEYS):
                    pos_key = _POSITIONAL_LISTING_KEYS[positional_idx]
                    params.setdefault(pos_key, part)
                else:
                    # Extra unnamed trailing text treated as content if content is absent
                    existing = params.get("content", "")
                    params["content"] = f"{existing} {part}".strip() if existing else part
            positional_idx += 1

    if not listing_type:
        listing_type = params.get("type", "").strip().lower()
        if listing_type not in _LISTING_TEMPLATE_TYPES:
            return None

    name = clean_wikitext(params.get("name", ""))
    if not name:
        return None

    alt = clean_wikitext(params.get("alt", "")) or None
    description = clean_wikitext(params.get("content") or params.get("description") or "") or None
    address = clean_wikitext(params.get("address", "")) or None
    directions = clean_wikitext(params.get("directions", "")) or None
    phone = clean_wikitext(params.get("phone") or params.get("tollfree") or "") or None
    hours = clean_wikitext(params.get("hours", "")) or None
    checkin = clean_wikitext(params.get("checkin", "")) or None
    checkout = clean_wikitext(params.get("checkout", "")) or None
    email = clean_wikitext(params.get("email", "")) or None

    raw_url = params.get("url", "").strip()
    website = normalize_url(raw_url) if raw_url else None

    raw_price = clean_wikitext(params.get("price", "")) or None
    price_amount: float | None = None
    price_currency: str | None = None
    if raw_price:
        parsed_price = parse_monetary_text(
            raw_price,
            context_text=context_text or article_url,
        )
        if parsed_price is not None and parsed_price.amount is not None:
            price_amount = float(parsed_price.amount)
            price_currency = parsed_price.currency

    raw_lat = clean_wikitext(params.get("lat", ""))
    raw_lon = clean_wikitext(params.get("long") or params.get("lon") or "")
    lat_val: float | None = None
    lon_val: float | None = None
    try:
        if raw_lat and raw_lon:
            lat_val, lon_val, _, _ = sanitize_coordinates(
                float(raw_lat), float(raw_lon), reject_null_island=True
            )
    except ValueError:
        lat_val, lon_val = None, None

    return WikivoyageListing(
        listing_type=listing_type,
        name=name[:160],
        alt=alt[:160] if alt else None,
        description=description[:1200] if description else None,
        address=address[:300] if address else None,
        directions=directions[:300] if directions else None,
        phone=phone[:80] if phone else None,
        website=website,
        wikivoyage_url=article_url,
        hours=hours[:200] if hours else None,
        price_text=raw_price[:200] if raw_price else None,
        price_amount=price_amount,
        price_currency=price_currency,
        latitude=lat_val,
        longitude=lon_val,
        checkin=checkin[:80] if checkin else None,
        checkout=checkout[:80] if checkout else None,
        email=email[:120] if email else None,
        section=section,
    )


def extract_listings_from_wikitext(
    wikitext: str,
    *,
    article_url: str,
    context_text: str = "",
) -> list[WikivoyageListing]:
    """Deterministically extract and deduplicate ``{{see/do/eat/sleep}}`` listings."""
    cleaned_source = _strip_comments_and_refs(wikitext)
    headings = list(_HEADING_RE.finditer(cleaned_source))

    def section_at(offset: int) -> str | None:
        current: str | None = None
        for match in headings:
            if match.start() > offset:
                break
            if len(match.group(1)) == 2:
                current = match.group(2).strip()
        return current

    listings: list[WikivoyageListing] = []
    seen_keys: set[tuple[str, str]] = set()
    i = 0
    n = len(cleaned_source)
    while i < n:
        if cleaned_source.startswith("{{", i):
            end = _find_matching_delimiter(cleaned_source, i, "{{", "}}")
            if end == -1:
                i += 2
                continue
            inner = cleaned_source[i + 2 : end - 2]
            parsed = _parse_listing_template(
                inner,
                article_url=article_url,
                section=section_at(i),
                context_text=context_text,
            )
            if parsed is not None:
                dedupe_key = (parsed.listing_type, normalize_place_identity(parsed.name))
                if dedupe_key[1] and dedupe_key not in seen_keys:
                    seen_keys.add(dedupe_key)
                    listings.append(parsed)
                i = end
                continue
            # Also scan inside outer wrapper templates (if any) gracefully
            i += 2
        else:
            i += 1
    return listings


def _strip_listing_templates(text: str) -> str:
    """Remove listing templates from prose section extracts so narrative stays clean."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("{{", i):
            end = _find_matching_delimiter(text, i, "{{", "}}")
            if end == -1:
                out.append("{{")
                i += 2
                continue
            inner = text[i + 2 : end - 2]
            head = inner.split("|", 1)[0].strip().lower()
            if head in _LISTING_TEMPLATE_TYPES or head == "listing":
                i = end
                continue
            out.append(text[i:end])
            i = end
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def extract_sections_from_wikitext(wikitext: str) -> dict[str, str]:
    """Extract clean prose sections (Understand, Get in, Get around, Stay safe, etc.)."""
    source = _strip_comments_and_refs(wikitext)
    matches = list(_HEADING_RE.finditer(source))
    if not matches:
        return {}

    sections: dict[str, str] = {}
    current_top: str | None = None
    buffers: dict[str, list[str]] = {}

    for idx, match in enumerate(matches):
        level = len(match.group(1))
        raw_title = clean_wikitext(match.group(2))
        norm_title = raw_title.lower().strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(source)
        body_raw = source[start:end]

        if level == 2:
            if norm_title in _EXCLUDED_SECTIONS:
                current_top = None
                continue
            canonical_name = _TARGET_SECTION_ALIASES.get(norm_title, raw_title)
            current_top = canonical_name
            buffers.setdefault(canonical_name, [])
            cleaned_body = clean_wikitext(_strip_listing_templates(body_raw))
            if cleaned_body:
                buffers[canonical_name].append(cleaned_body)
        elif current_top is not None:
            cleaned_body = clean_wikitext(_strip_listing_templates(body_raw))
            if cleaned_body:
                buffers[current_top].append(f"{raw_title}: {cleaned_body}")

    for sec_name, parts in buffers.items():
        text = "\n\n".join(p for p in parts if p).strip()
        if text:
            sections[sec_name] = text[:3500]
    return sections


def _normalize_title_token(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.lower()).split())


def _is_reliable_title_match(candidate_title: str, destination: str) -> bool:
    """Reject unrelated search hits; require exact or comma-qualified destination match."""
    cand_norm = _normalize_title_token(candidate_title)
    dest_norm = _normalize_title_token(destination)
    if not cand_norm or not dest_norm:
        return False
    if cand_norm == dest_norm:
        return True

    # Handle "City, Country/Region" -> match "City" or "City (Country/Region)"
    parts = [p.strip() for p in destination.split(",") if p.strip()]
    if len(parts) >= 2:
        primary = _normalize_title_token(parts[0])
        qualifier = _normalize_title_token(parts[-1])
        if cand_norm == primary:
            return True
        if cand_norm == f"{primary} {qualifier}":
            return True
    return False


class WikivoyageTravelProvider:
    """Official English Wikivoyage MediaWiki Action API adapter."""

    provider_id = "wikivoyage"
    supported_categories: frozenset[ProviderCategory] = frozenset(
        {
            ProviderCategory.DESTINATION,
            ProviderCategory.ATTRACTIONS,
            ProviderCategory.RESTAURANTS,
            ProviderCategory.ACCOMMODATION,
            ProviderCategory.LOCAL_TRANSPORT,
            ProviderCategory.INTERCITY_TRANSPORT,
            ProviderCategory.PRACTICAL_INFO,
            ProviderCategory.GENERAL,
        }
    )

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
        cache: WikivoyageCache | None = None,
        api_url: str | None = None,
        user_agent: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self.settings = settings
        self._api_url = (api_url if api_url is not None else settings.wikivoyage_api_url).strip()
        self._user_agent = (
            user_agent if user_agent is not None else settings.wikivoyage_user_agent
        ).strip()
        self._timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else settings.wikivoyage_timeout_seconds
        )
        self._cache = (
            cache
            if cache is not None
            else WikivoyageCache(
                ttl_seconds=settings.wikivoyage_cache_ttl_seconds,
                max_entries=settings.wikivoyage_cache_max_entries,
            )
        )
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=self._timeout_seconds,
            headers={
                "User-Agent": self._user_agent,
                "Accept": "application/json",
            },
        )

    def is_configured(self) -> bool:
        return not self.validate_configuration()

    def validate_configuration(self) -> list[str]:
        issues: list[str] = []
        if not self.settings.wikivoyage_enabled:
            issues.append("Wikivoyage provider is disabled")
        if not self._api_url or not self._api_url.startswith(("http://", "https://")):
            issues.append("WIKIVOYAGE_API_URL must be an HTTP(S) URL")
        if not self._user_agent:
            issues.append("WIKIVOYAGE_USER_AGENT must be a non-empty User-Agent string")
        return issues

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def _api_get(self, params: dict[str, Any]) -> dict[str, Any]:
        query_params = {**params, "format": "json", "formatversion": "2"}
        headers = {
            "User-Agent": self._user_agent,
            "Accept": "application/json",
        }
        try:
            response = await self._client.get(
                self._api_url,
                params=query_params,
                headers=headers,
                timeout=self._timeout_seconds,
            )
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise ProviderFailure(
                "Wikivoyage request timed out",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.TIMEOUT,
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderFailure(
                f"Wikivoyage network error: {type(exc).__name__}",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.UNAVAILABLE,
            ) from exc

        if response.status_code == 429:
            retry_after = parse_duration(response.headers.get("retry-after"))
            raise ProviderFailure(
                "Wikivoyage rate limit exceeded",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.RATE_LIMIT,
                retry_after=retry_after,
                status_code=429,
            )
        if response.status_code in {401, 403}:
            raise ProviderFailure(
                f"Wikivoyage rejected request ({response.status_code})",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.AUTH,
                status_code=response.status_code,
            )
        if response.status_code >= 500:
            raise ProviderFailure(
                f"Wikivoyage server error ({response.status_code})",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.UNAVAILABLE,
                status_code=response.status_code,
            )
        if response.status_code >= 400:
            raise ProviderFailure(
                f"Wikivoyage HTTP error ({response.status_code})",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
                status_code=response.status_code,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderFailure(
                "Wikivoyage returned malformed JSON",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            ) from exc

        if not isinstance(payload, dict):
            raise ProviderFailure(
                "Wikivoyage returned unexpected non-object JSON",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            )
        if "error" in payload:
            err = payload["error"]
            info = err.get("info") if isinstance(err, dict) else str(err)
            raise ProviderFailure(
                f"Wikivoyage API error: {info or 'unknown error'}",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            )
        if "query" not in payload or not isinstance(payload["query"], dict):
            raise ProviderFailure(
                "Wikivoyage response missing 'query' object",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            )
        return payload

    def _candidate_titles(self, destination: str) -> list[str]:
        raw = " ".join(destination.split()).strip()
        if not raw:
            return []
        candidates = [raw]
        if "," in raw:
            primary = raw.split(",", 1)[0].strip()
            if primary and primary.lower() != raw.lower():
                candidates.append(primary)
        return candidates

    def _extract_page_record(self, query_data: dict[str, Any]) -> dict[str, Any] | None:
        pages = query_data.get("pages")
        if not isinstance(pages, list):
            return None
        for page in pages:
            if not isinstance(page, dict):
                continue
            if page.get("missing") or page.get("invalid"):
                continue
            props = page.get("pageprops")
            if isinstance(props, dict) and "disambiguation" in props:
                continue
            if isinstance(page.get("title"), str) and page["title"].strip():
                return page
        return None

    async def _resolve_destination_title(self, destination: str) -> str | None:
        for candidate in self._candidate_titles(destination):
            data = await self._api_get(
                {
                    "action": "query",
                    "titles": candidate,
                    "redirects": "1",
                    "prop": "info|pageprops",
                    "inprop": "url",
                }
            )
            page = self._extract_page_record(data["query"])
            if page is not None:
                return str(page["title"])

        # Fallback: MediaWiki search strictly filtered for exact destination match.
        search_data = await self._api_get(
            {
                "action": "query",
                "list": "search",
                "srsearch": destination,
                "srlimit": "5",
                "srnamespace": "0",
            }
        )
        hits = search_data["query"].get("search")
        if not isinstance(hits, list):
            return None
        for hit in hits:
            if not isinstance(hit, dict):
                continue
            cand_title = str(hit.get("title") or "").strip()
            if not cand_title or ("/" in cand_title and "/" not in destination):
                continue
            if _is_reliable_title_match(cand_title, destination):
                verified = await self._api_get(
                    {
                        "action": "query",
                        "titles": cand_title,
                        "redirects": "1",
                        "prop": "info|pageprops",
                        "inprop": "url",
                    }
                )
                page = self._extract_page_record(verified["query"])
                if page is not None:
                    return str(page["title"])
        return None

    async def _fetch_article(self, destination: str) -> WikivoyageArticle | None:
        cache_key = f"{self._api_url}|{_normalize_title_token(destination)}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        resolved_title = await self._resolve_destination_title(destination)
        if resolved_title is None:
            return None

        data = await self._api_get(
            {
                "action": "query",
                "titles": resolved_title,
                "redirects": "1",
                "prop": "revisions|info",
                "rvprop": "content|timestamp",
                "rvslots": "main",
                "inprop": "url",
            }
        )
        page = self._extract_page_record(data["query"])
        if page is None:
            return None

        canonical_title = str(page["title"]).strip()
        fallback_url = f"https://en.wikivoyage.org/wiki/{quote(canonical_title.replace(' ', '_'))}"
        canonical_url = normalize_url(str(page.get("fullurl") or fallback_url)) or fallback_url

        revisions = page.get("revisions")
        if not isinstance(revisions, list) or not revisions or not isinstance(revisions[0], dict):
            raise ProviderFailure(
                "Wikivoyage page response missing revision content",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            )
        rev = revisions[0]
        revision_ts = str(rev.get("timestamp") or "") or None
        wikitext = ""
        slots = rev.get("slots")
        if isinstance(slots, dict) and isinstance(slots.get("main"), dict):
            wikitext = str(slots["main"].get("content") or "")
        elif "*" in rev:
            wikitext = str(rev.get("*") or "")
        if not wikitext.strip():
            raise ProviderFailure(
                "Wikivoyage page revision returned empty wikitext",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.INVALID_RESPONSE,
            )

        retrieved_at = datetime.now(UTC)
        sections = extract_sections_from_wikitext(wikitext)
        listings = tuple(
            extract_listings_from_wikitext(
                wikitext,
                article_url=canonical_url,
                context_text=f"{canonical_title} {destination}",
            )
        )
        article = WikivoyageArticle(
            canonical_title=canonical_title,
            canonical_url=canonical_url,
            revision_timestamp=revision_ts,
            retrieved_at=retrieved_at,
            sections=sections,
            listings=listings,
        )
        self._cache.set(cache_key, article)
        return article

    def _select_sections_for_category(
        self,
        category: ProviderCategory,
        sections: dict[str, str],
    ) -> list[tuple[str, str]]:
        if category in {ProviderCategory.LOCAL_TRANSPORT, ProviderCategory.INTERCITY_TRANSPORT}:
            keys = ("Get around", "Get in")
        elif category is ProviderCategory.PRACTICAL_INFO:
            keys = ("Stay safe", "Understand", "Respect", "Cope")
        elif category in {ProviderCategory.DESTINATION, ProviderCategory.GENERAL}:
            keys = ("Understand", "Get in", "Get around", "Stay safe")
        else:
            keys = ()

        selected: list[tuple[str, str]] = []
        for k in keys:
            if k in sections:
                selected.append((k, sections[k]))
        return selected

    def _select_listings_for_category(
        self,
        category: ProviderCategory,
        listings: tuple[WikivoyageListing, ...],
        *,
        limit: int,
    ) -> list[WikivoyageListing]:
        if category is ProviderCategory.ATTRACTIONS:
            matched = [it for it in listings if it.listing_type in {"see", "do"}]
        elif category is ProviderCategory.RESTAURANTS:
            matched = [it for it in listings if it.listing_type == "eat"]
        elif category is ProviderCategory.ACCOMMODATION:
            matched = [it for it in listings if it.listing_type == "sleep"]
        elif category in {ProviderCategory.DESTINATION, ProviderCategory.GENERAL}:
            matched = list(listings)
        else:
            matched = []
        return matched[:limit]

    async def fetch(self, request: ProviderRequest) -> ProviderResult:
        if request.category not in self.supported_categories:
            raise ProviderFailure(
                f"Wikivoyage does not support category '{request.category.value}'",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.UNSUPPORTED_CATEGORY,
            )
        if not self.is_configured():
            issues = self.validate_configuration()
            raise ProviderFailure(
                "; ".join(issues) or "Wikivoyage provider is not configured",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.NOT_CONFIGURED,
            )

        article = await self._fetch_article(request.destination)
        if article is None:
            return ProviderResult(
                provider_id=self.provider_id,
                category=request.category,
                status="empty",
                items=[],
                retrieved_at=datetime.now(UTC),
                expires_at=None,
                freshness=FreshnessState.UNKNOWN,
                reliability=ReliabilityState.UNAVAILABLE,
                limitations=[
                    f"No reliable Wikivoyage guide article was found for '{request.destination}'."
                ],
            )

        freshness = evaluate_freshness(
            article.retrieved_at,
            expires_at=None,
            max_age_days=self.settings.research_evidence_max_age_days,
        )
        source_title = f"{article.canonical_title} — Wikivoyage"
        items: list[ProviderItem] = []

        for sec_name, sec_text in self._select_sections_for_category(
            request.category, article.sections
        ):
            items.append(
                ProviderItem(
                    title=sec_name,
                    summary=sec_text,
                    data={
                        "kind": "section",
                        "section": sec_name,
                        "article_title": article.canonical_title,
                        "revision_timestamp": article.revision_timestamp,
                    },
                    source_url=article.canonical_url,
                    source_title=source_title,
                    source_type=EvidenceSourceType.ENCYCLOPEDIA,
                    # Community-maintained travel guides are always ESTIMATED.
                    reliability=ReliabilityState.ESTIMATED,
                    freshness=freshness,
                    retrieved_at=article.retrieved_at,
                    expires_at=None,
                    score=0.72,
                    license="CC BY-SA 4.0",
                )
            )

        listing_limit = max(request.max_results * 3, 24)
        for listing in self._select_listings_for_category(
            request.category, article.listings, limit=listing_limit
        ):
            summary_parts = [p for p in (listing.description, listing.address, listing.hours) if p]
            if listing.price_text:
                summary_parts.append(f"Listed price: {listing.price_text}")
            items.append(
                ProviderItem(
                    title=listing.name,
                    summary=" — ".join(summary_parts) if summary_parts else None,
                    data={
                        "kind": "listing",
                        "listing_type": listing.listing_type,
                        "name": listing.name,
                        "alt": listing.alt,
                        "description": listing.description,
                        "address": listing.address,
                        "directions": listing.directions,
                        "phone": listing.phone,
                        "website": listing.website,
                        "wikivoyage_url": listing.wikivoyage_url,
                        "hours": listing.hours,
                        "price_text": listing.price_text,
                        "price_amount": listing.price_amount,
                        "price_currency": listing.price_currency,
                        "latitude": listing.latitude,
                        "longitude": listing.longitude,
                        "checkin": listing.checkin,
                        "checkout": listing.checkout,
                        "email": listing.email,
                        "section": listing.section,
                    },
                    source_url=article.canonical_url,
                    source_title=source_title,
                    source_type=EvidenceSourceType.ENCYCLOPEDIA,
                    reliability=ReliabilityState.ESTIMATED,
                    freshness=freshness,
                    retrieved_at=article.retrieved_at,
                    expires_at=None,
                    score=0.75,
                    license="CC BY-SA 4.0",
                )
            )

        if not items:
            return ProviderResult(
                provider_id=self.provider_id,
                category=request.category,
                status="empty",
                data={
                    "canonical_title": article.canonical_title,
                    "canonical_url": article.canonical_url,
                    "revision_timestamp": article.revision_timestamp,
                    "license": "CC BY-SA 4.0",
                },
                items=[],
                source_url=article.canonical_url,
                source_title=source_title,
                retrieved_at=article.retrieved_at,
                expires_at=None,
                freshness=freshness,
                reliability=ReliabilityState.UNAVAILABLE,
                limitations=[
                    f"Wikivoyage article '{article.canonical_title}' has no matching "
                    f"{request.category.value} sections or listings."
                ],
            )

        return ProviderResult(
            provider_id=self.provider_id,
            category=request.category,
            status="ok",
            data={
                "canonical_title": article.canonical_title,
                "canonical_url": article.canonical_url,
                "revision_timestamp": article.revision_timestamp,
                "license": "CC BY-SA 4.0",
                "sections": {
                    k: v
                    for k, v in article.sections.items()
                    if k in {"Understand", "Get in", "Get around", "Stay safe"}
                },
                "listing_count": sum(1 for it in items if it.data.get("kind") == "listing"),
            },
            items=items,
            source_url=article.canonical_url,
            source_title=source_title,
            retrieved_at=article.retrieved_at,
            expires_at=None,
            freshness=freshness,
            reliability=ReliabilityState.ESTIMATED,
            warnings=[
                "Wikivoyage is community-maintained (CC BY-SA 4.0); confirm current hours, "
                "prices, and availability independently."
            ],
            limitations=[
                "Static guide listings do not verify live room availability or live ticket prices."
            ],
        )


__all__ = [
    "WikivoyageArticle",
    "WikivoyageCache",
    "WikivoyageListing",
    "WikivoyageTravelProvider",
    "clean_wikitext",
    "extract_listings_from_wikitext",
    "extract_sections_from_wikitext",
]
