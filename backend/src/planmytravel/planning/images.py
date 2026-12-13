"""Google Images discovery, open-license visual search, and safe media enrichment.

Constructs descriptive Google Images search URLs without scraping result HTML
or calling paid image APIs. Direct ``image_url`` embedding is restricted to
verified, explicitly licensed/reusable media (e.g. Wikimedia Commons CC/PD or
verified evidence) — never Unsplash/Pexels stock defaults or Google thumbnails.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from planmytravel.planning.booking import BookingLinkBuilder
from planmytravel.planning.image_validation import (
    validate_remote_image_url,
    verify_remote_image,
)

_VERIFIED_COMMONS_HOSTS = (
    "https://upload.wikimedia.org/",
    "https://commons.wikimedia.org/",
)
_COMMONS_API_URL = "https://commons.wikimedia.org/w/api.php"
_HTML_TAG_RE = re.compile(r"<[^>]+>")

_REUSABLE_LICENSE_MARKERS = (
    "cc0",
    "cc by",
    "cc-by",
    "public domain",
    "pdm",
    "ogl",
    "open government",
)
_BLOCKED_LICENSE_MARKERS = (
    "copyrighted",
    "all rights reserved",
    "fair use",
    "non-commercial",
    "cc by-nc",
    "cc-by-nc",
    "no derivatives",
    "unknown",
)


def is_reusable_license(license_name: str | None) -> bool:
    """Return True strictly when a license string explicitly grants open reuse."""
    if not license_name:
        return False
    low = license_name.strip().lower()
    if not low or any(bad in low for bad in _BLOCKED_LICENSE_MARKERS):
        return False
    return any(ok in low for ok in _REUSABLE_LICENSE_MARKERS)


def _strip_html(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = html.unescape(_HTML_TAG_RE.sub(" ", raw))
    cleaned = " ".join(cleaned.split())
    return cleaned[:280] or None


def _stable_image_id(entity_key: str, image_url: str | None) -> str:
    raw = f"{entity_key}:{image_url or 'discovery'}"
    return f"img-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12]}"


@dataclass(frozen=True)
class ImageCandidate:
    """Validated candidate image with attribution, license, and reuse status."""

    id: str
    entity_type: str | None
    entity_id: str | None
    image_url: str | None
    image_search_url: str
    source_name: str | None = None
    source_url: str | None = None
    source_domain: str | None = None
    alt_text: str | None = None
    attribution: str | None = None
    license: str | None = None
    license_url: str | None = None
    reuse_status: str = "discovery_only"  # "licensed_reusable" | "discovery_only" | "unavailable"
    width: int | None = None
    height: int | None = None
    discovered_at: datetime | None = None
    validated_at: datetime | None = None
    image_status: str = (
        "discovery_only"  # "verified" | "discovery_only" | "expired" | "unavailable"
    )
    is_primary: bool = True


@dataclass(frozen=True)
class EnrichedImage:
    """Google Images discovery URL plus optional verified primary image & candidates."""

    id: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    image_url: str | None = None
    image_search_url: str | None = None
    image_source_name: str | None = None
    image_source_url: str | None = None
    source_domain: str | None = None
    alt_text: str | None = None
    image_attribution: str | None = None
    image_license: str | None = None
    license_url: str | None = None
    reuse_status: str = "discovery_only"
    width: int | None = None
    height: int | None = None
    discovered_at: datetime | None = None
    validated_at: datetime | None = None
    image_status: str = "discovery_only"
    is_primary: bool = True
    candidates: tuple[ImageCandidate, ...] = field(default_factory=tuple)

    @property
    def has_image(self) -> bool:
        return bool(self.image_url)


class _DiscoveryCache:
    """In-memory TTL cache preventing repeated visual lookups for the same entity."""

    def __init__(self, *, ttl_seconds: float = 3600.0) -> None:
        self.ttl_seconds = ttl_seconds
        self._entries: dict[tuple[str, str], tuple[float, list[ImageCandidate]]] = {}

    def get(self, key: tuple[str, str]) -> list[ImageCandidate] | None:
        hit = self._entries.get(key)
        if not hit:
            return None
        expires_at, candidates = hit
        if time.monotonic() > expires_at:
            self._entries.pop(key, None)
            return None
        return candidates

    def set(self, key: tuple[str, str], candidates: list[ImageCandidate]) -> None:
        if len(self._entries) > 512:
            self._entries.pop(next(iter(self._entries)), None)
        self._entries[key] = (time.monotonic() + self.ttl_seconds, candidates)

    def clear(self) -> None:
        self._entries.clear()


_DISCOVERY_CACHE = _DiscoveryCache()


class WikimediaImageDiscovery:
    """Discovers openly licensed real-world photography via Wikimedia Commons API."""

    @classmethod
    async def search(
        cls,
        *,
        name: str,
        destination: str | None = None,
        entity_type: str = "attraction",
        entity_id: str | None = None,
        search_url: str,
        strict_entity_match: bool = False,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 3.5,
        limit: int = 3,
    ) -> list[ImageCandidate]:
        clean_name = (
            re.sub(r"\([^)]*\)", "", " ".join(name.split())).strip()
            or " ".join(name.split()).strip()
        )
        if not clean_name:
            return []
        dest_clean = " ".join((destination or "").split()).strip()
        cache_key = (entity_type, f"{clean_name.lower()}|{dest_clean.lower()}")
        cached = _DISCOVERY_CACHE.get(cache_key)
        if cached is not None:
            return cached

        primary_place = (
            clean_name.split(",", 1)[0].strip()
            if entity_type == "destination" and "," in clean_name
            else clean_name
        )
        primary_query = (
            f"{clean_name} {dest_clean}".strip()
            if dest_clean and dest_clean.lower() not in clean_name.lower()
            else clean_name
        )
        candidate_queries = [primary_query]
        if not strict_entity_match:
            if primary_query != clean_name:
                candidate_queries.append(clean_name)
            if primary_place and primary_place not in candidate_queries:
                candidate_queries.append(primary_place)
            if " to " in clean_name.lower() and entity_type in {"day_trip", "excursion"}:
                route_dest = clean_name.rsplit(" to ", 1)[-1].replace("Road Trip", "").strip()
                if route_dest and route_dest not in candidate_queries:
                    candidate_queries.append(route_dest)

        headers = {"User-Agent": "PlanMyTravel/1.0 (https://planmytravel.local; open-media-lookup)"}

        owns_client = client is None
        http = client or httpx.AsyncClient(timeout=timeout_seconds)
        now = datetime.now(UTC)
        discovered: list[ImageCandidate] = []
        seen_urls: set[str] = set()

        try:
            pages: dict[str, Any] = {}
            matched_query_name = primary_place if entity_type == "destination" else clean_name
            for q in candidate_queries:
                params = {
                    "action": "query",
                    "format": "json",
                    "generator": "search",
                    "gsrnamespace": "6",
                    "gsrsearch": q,
                    "gsrlimit": "6",
                    "prop": "imageinfo",
                    "iiprop": "url|size|mime|extmetadata",
                    "iiurlwidth": "960",
                }
                resp = await http.get(
                    _COMMONS_API_URL, params=params, headers=headers, timeout=timeout_seconds
                )
                if resp.status_code != 200:
                    return []
                data = resp.json()
                pages = (data.get("query") or {}).get("pages") or {}
                if pages:
                    if q != primary_query and q != clean_name:
                        matched_query_name = q
                    break
            name_tokens = [
                tok.rstrip("s") if len(tok) >= 6 else tok
                for tok in re.sub(r"[^\w\s]", " ", matched_query_name.lower()).split()
                if len(tok) >= 3 and tok not in {"hotel", "resort", "the", "and", "near"}
            ]

            for page in pages.values():
                info_list = page.get("imageinfo") or []
                if not info_list:
                    continue
                info = info_list[0]
                mime = str(info.get("mime") or "").lower()
                if mime not in {"image/jpeg", "image/jpg", "image/png", "image/webp"}:
                    continue
                width = info.get("width")
                height = info.get("height")
                if isinstance(width, int) and width < 320:
                    continue
                if isinstance(height, int) and height < 200:
                    continue

                ext = info.get("extmetadata") or {}
                license_name = _strip_html((ext.get("LicenseShortName") or {}).get("value"))
                if not is_reusable_license(license_name):
                    continue
                raw_license_url = str((ext.get("LicenseUrl") or {}).get("value") or "").strip()
                if raw_license_url.startswith("http://"):
                    raw_license_url = "https://" + raw_license_url.removeprefix("http://")
                license_url = validate_remote_image_url(raw_license_url or None)

                raw_url = str(info.get("thumburl") or info.get("url") or "").strip()
                image_url = validate_remote_image_url(raw_url)
                if not image_url or image_url in seen_urls:
                    continue

                page_title = str(page.get("title") or "").removeprefix("File:")
                low_title = page_title.lower()
                if any(
                    noise in low_title
                    for noise in (
                        "logo",
                        "flag of",
                        "coat of arms",
                        "locator map",
                        "locator_map",
                        "location map",
                        "location_map",
                        "cma cgm",
                    )
                ):
                    continue
                desc_text = _strip_html((ext.get("ImageDescription") or {}).get("value")) or ""
                searchable = f"{page_title} {desc_text}".lower()
                if name_tokens:
                    matches = sum(1 for tok in name_tokens if tok in searchable)
                    required = (
                        max(1, (len(name_tokens) + 1) // 2)
                        if strict_entity_match
                        else min(len(name_tokens), 2)
                    )
                    if matches < required:
                        continue

                seen_urls.add(image_url)
                artist = _strip_html((ext.get("Artist") or {}).get("value"))
                if artist:
                    attribution = f"{artist[:240].rstrip()} (via Wikimedia Commons)"
                else:
                    attribution = "Wikimedia Commons contributor"
                src_url = validate_remote_image_url(str(info.get("descriptionurl") or ""))
                domain = (urlparse(image_url).hostname or "upload.wikimedia.org")[:120]
                alt_raw = f"{clean_name} — {dest_clean}" if dest_clean else clean_name

                discovered.append(
                    ImageCandidate(
                        id=_stable_image_id(cache_key[1], image_url),
                        entity_type=entity_type,
                        entity_id=entity_id,
                        image_url=image_url,
                        image_search_url=search_url,
                        source_name="Wikimedia Commons",
                        source_url=src_url or image_url,
                        source_domain=domain,
                        alt_text=alt_raw[:300],
                        attribution=attribution[:300],
                        license=license_name[:120] if license_name else None,
                        license_url=license_url,
                        reuse_status="licensed_reusable",
                        width=width if isinstance(width, int) else None,
                        height=height if isinstance(height, int) else None,
                        discovered_at=now,
                        validated_at=now,
                        image_status="verified",
                        is_primary=(len(discovered) == 0),
                    )
                )
                if len(discovered) >= limit:
                    break
        except (httpx.HTTPError, ValueError, OSError):
            return []
        finally:
            if owns_client:
                await http.aclose()

        _DISCOVERY_CACHE.set(cache_key, discovered)
        return discovered


class ImageEnricher:
    """Enriches entities with Google Images discovery links and verified licensed images only.

    Never returns Unsplash/Pexels stock defaults, temporary Google thumbnail URLs,
    or unverified images of unknown license status.
    """

    def __init__(self, allow_category_fallback: bool = False) -> None:
        self.allow_category_fallback = allow_category_fallback

    def enrich(
        self,
        name: str,
        *,
        destination: str | None = None,
        category: str | None = None,
        evidence: list[dict[str, Any]] | None = None,
        entity_type: str | None = None,
        entity_id: str | None = None,
    ) -> EnrichedImage:
        """Resolve Google Images discovery URL and optional verified evidence image."""
        search_url = BookingLinkBuilder.google_images_search_url(
            entity_name=name,
            destination=destination,
            category=category,
        )
        alt_text = f"{name.strip()} — {destination.strip()}" if destination else name.strip()

        if evidence:
            matched = self._match_evidence_image(
                name=name,
                evidence=evidence,
                search_url=search_url,
                alt_text=alt_text,
                entity_type=entity_type,
                entity_id=entity_id,
            )
            if matched is not None:
                return matched

        return EnrichedImage(
            id=_stable_image_id(name.lower(), None),
            entity_type=entity_type,
            entity_id=entity_id,
            image_search_url=search_url,
            alt_text=alt_text,
            reuse_status="discovery_only",
            image_status="discovery_only",
            is_primary=True,
        )

    async def discover_and_enrich(
        self,
        name: str,
        *,
        destination: str | None = None,
        category: str | None = None,
        entity_type: str = "attraction",
        entity_id: str | None = None,
        evidence: list[dict[str, Any]] | None = None,
        validate_http: bool = True,
        client: httpx.AsyncClient | None = None,
    ) -> EnrichedImage:
        """Async discovery using Wikimedia Commons open-licensed media + safe URL check."""
        sync_match = self.enrich(
            name,
            destination=destination,
            category=category,
            evidence=evidence,
            entity_type=entity_type,
            entity_id=entity_id,
        )
        if sync_match.has_image:
            return sync_match

        search_url = sync_match.image_search_url or BookingLinkBuilder.google_images_search_url(
            entity_name=name,
            destination=destination,
            category=category,
        )
        # Strict match for hotels prevents showing an unrelated property's photo
        strict = entity_type == "hotel"
        candidates = await WikimediaImageDiscovery.search(
            name=name,
            destination=destination,
            entity_type=entity_type,
            entity_id=entity_id,
            search_url=search_url,
            strict_entity_match=strict,
            client=client,
        )
        if not candidates:
            return sync_match

        primary = candidates[0]
        if validate_http and primary.image_url:
            validation = await verify_remote_image(primary.image_url, client=client)
            if not validation.is_valid:
                return sync_match

        return EnrichedImage(
            id=primary.id,
            entity_type=entity_type,
            entity_id=entity_id,
            image_url=primary.image_url,
            image_search_url=search_url,
            image_source_name=primary.source_name,
            image_source_url=primary.source_url,
            source_domain=primary.source_domain,
            alt_text=primary.alt_text,
            image_attribution=primary.attribution,
            image_license=primary.license,
            license_url=primary.license_url,
            reuse_status=primary.reuse_status,
            width=primary.width,
            height=primary.height,
            discovered_at=primary.discovered_at,
            validated_at=primary.validated_at,
            image_status=primary.image_status,
            is_primary=True,
            candidates=tuple(candidates),
        )

    def _match_evidence_image(
        self,
        *,
        name: str,
        evidence: list[dict[str, Any]],
        search_url: str,
        alt_text: str,
        entity_type: str | None,
        entity_id: str | None,
    ) -> EnrichedImage | None:
        name_tokens = {tok for tok in self._normalize_text(name).split() if len(tok) >= 3}
        now = datetime.now(UTC)
        for item in evidence:
            raw_url = str(item.get("image_url") or item.get("url") or "").strip()
            candidate_url = validate_remote_image_url(raw_url)
            if not candidate_url or not self._is_verified_commons_image(candidate_url):
                continue

            explicit_license = item.get("license")
            if explicit_license is not None and not is_reusable_license(str(explicit_license)):
                continue

            title = str(item.get("title") or name)
            url_text = self._normalize_text(candidate_url)
            title_text = self._normalize_text(title)
            if not name_tokens or any(tok in title_text or tok in url_text for tok in name_tokens):
                domain = urlparse(candidate_url).hostname or "upload.wikimedia.org"
                license_label = str(explicit_license) if explicit_license else "CC / Public Domain"
                cand = ImageCandidate(
                    id=_stable_image_id(name.lower(), candidate_url),
                    entity_type=entity_type,
                    entity_id=entity_id,
                    image_url=candidate_url,
                    image_search_url=search_url,
                    source_name="Wikimedia Commons",
                    source_url=validate_remote_image_url(str(item.get("url") or ""))
                    or candidate_url,
                    source_domain=domain,
                    alt_text=alt_text,
                    attribution=str(
                        item.get("attribution") or f"Photo via Wikimedia Commons: {title}"
                    ),
                    license=license_label,
                    license_url=validate_remote_image_url(
                        str(item.get("license_url") or "") or None
                    ),
                    reuse_status="licensed_reusable",
                    discovered_at=now,
                    validated_at=now,
                    image_status="verified",
                    is_primary=True,
                )
                return EnrichedImage(
                    id=cand.id,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    image_url=cand.image_url,
                    image_search_url=search_url,
                    image_source_name=cand.source_name,
                    image_source_url=cand.source_url,
                    source_domain=cand.source_domain,
                    alt_text=cand.alt_text,
                    image_attribution=cand.attribution,
                    image_license=cand.license,
                    license_url=cand.license_url,
                    reuse_status=cand.reuse_status,
                    discovered_at=now,
                    validated_at=now,
                    image_status="verified",
                    is_primary=True,
                    candidates=(cand,),
                )
        return None

    def _normalize_text(self, text: str) -> str:
        return re.sub(r"[^\w\s-]", "", text).lower().strip()

    def _is_verified_commons_image(self, url: str) -> bool:
        lower = url.lower()
        return lower.startswith(_VERIFIED_COMMONS_HOSTS) and any(
            ext in lower for ext in (".jpg", ".jpeg", ".png", ".webp")
        )


async def gather_bounded(
    coros: list[Any], *, concurrency: int = 4, timeout_seconds: float = 8.0
) -> list[Any]:
    """Run optional async image tasks under a timeout, preserving partial successes."""
    if not coros:
        return []
    sem = asyncio.Semaphore(concurrency)

    async def _run(coro: Any) -> Any:
        async with sem:
            return await coro

    tasks = [asyncio.create_task(_run(c)) for c in coros]
    done, pending = await asyncio.wait(tasks, timeout=timeout_seconds)
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)

    outcomes: list[Any] = []
    for task in tasks:
        if task in done and not task.cancelled():
            exc = task.exception()
            outcomes.append(exc if exc is not None else task.result())
        else:
            outcomes.append(TimeoutError("Image discovery timed out"))
    return outcomes


__all__ = [
    "_DISCOVERY_CACHE",
    "EnrichedImage",
    "ImageCandidate",
    "ImageEnricher",
    "WikimediaImageDiscovery",
    "gather_bounded",
    "is_reusable_license",
]
