"""Unified claim-level evidence normalization, validation, and citation utilities."""

from __future__ import annotations

import hashlib
import ipaddress
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from planmytravel.schemas.evidence import (
    EvidenceClaimType,
    EvidenceCoverageStatus,
    EvidenceRef,
    EvidenceSource,
    EvidenceSourceType,
    EvidenceTrustLevel,
)

_TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "gclid",
        "fbclid",
        "mc_cid",
        "mc_eid",
    }
)

_EXPLICIT_HIGH_TRUST_DOMAINS = (
    ".gov",
    ".gob.",
    ".gouv.",
    ".edu",
    "unesco.org",
    "nps.gov",
    "japan-guide.com",
    "jnto.go.jp",
    "japan.travel",
    "jreast.co.jp",
    "jr-central.co.jp",
    "jrpass.com",
    "visitsingapore.com",
    "visitlondon.com",
    "parisinfo.com",
    "rome2rio.com",
)

_BOOKING_DOMAINS = (
    "booking.com",
    "expedia.com",
    "hotels.com",
    "agoda.com",
    "airbnb.com",
    "skyscanner.com",
    "kayak.com",
    "google.com/travel",
    "trainline.com",
    "omio.com",
    "raileurope.com",
    "klook.com",
    "getyourguide.com",
    "viator.com",
    "opentable.com",
    "resy.com",
    "tabelog.com",
)

_ENCYCLOPEDIA_DOMAINS = ("wikipedia.org", "wikivoyage.org", "britannica.com")
_REVIEW_DOMAINS = ("tripadvisor.", "yelp.", "foursquare.", "michelin.com")
_EDITORIAL_DOMAINS = (
    "lonelyplanet.com",
    "timeout.com",
    "cntraveler.com",
    "afar.com",
    "fodors.com",
    "frommers.com",
    "culturetrip.com",
    "eater.com",
)
_SOCIAL_DOMAINS = (
    "reddit.com",
    "medium.com",
    "wordpress.com",
    "blogspot.com",
    "substack.com",
    "youtube.com",
    "instagram.com",
    "tiktok.com",
    "x.com",
    "twitter.com",
    "quora.com",
)

_CITATION_MARKER_RE = re.compile(r"\[(\d{1,3}|s[0-9a-f]{6,12})\]", re.IGNORECASE)


def _is_unsafe_host(hostname: str | None) -> bool:
    if not hostname:
        return True
    lower = hostname.strip().lower().rstrip(".")
    if not lower or lower == "localhost" or lower.endswith(".local") or lower.endswith(".internal"):
        return True
    try:
        ip = ipaddress.ip_address(lower)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast


def normalize_evidence_url(url: str | None) -> str | None:
    """Validate and canonicalize an external http(s) URL, rejecting unsafe schemes/hosts."""
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        return None
    if not parsed.netloc or parsed.username or parsed.password:
        return None
    if _is_unsafe_host(parsed.hostname):
        return None
    filtered_query = sorted(
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS
    )
    host = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError:
        return None
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return urlunparse((scheme, netloc, path, "", urlencode(filtered_query), ""))


def extract_evidence_domain(url: str) -> str:
    """Return lowercase hostname without leading 'www.'."""
    parsed = urlparse(url)
    host = (parsed.hostname or parsed.netloc or "unknown").lower()
    if host.startswith("www."):
        host = host[4:]
    return host[:200] or "unknown"


def canonical_source_id(normalized_url: str) -> str:
    """Deterministic SHA-1 source ID ('s' + 10 hex chars) backwards-compatible with sources.py."""
    digest = hashlib.sha1(normalized_url.encode("utf-8")).hexdigest()[:10]
    return f"s{digest}"


def _derive_publisher(domain: str, title: str | None = None) -> str | None:
    if not domain or domain == "unknown":
        return None
    parts = [p for p in domain.split(".") if p and p not in {"www", "m", "en"}]
    if not parts:
        return domain
    root = parts[-2] if len(parts) >= 2 and len(parts[-1]) <= 3 and len(parts) >= 3 else parts[0]
    if domain.endswith(".go.jp"):
        return domain
    pretty = root.replace("-", " ").title()
    if title and pretty.lower() in title.lower():
        return pretty
    return pretty[:200]


def classify_source_type(
    url: str,
    *,
    category: str | None = None,
    explicit_source_type: str | None = None,
) -> EvidenceSourceType:
    """Map category, URL domain, or explicit hint into canonical EvidenceSourceType."""
    if explicit_source_type:
        try:
            return EvidenceSourceType(explicit_source_type)
        except ValueError:
            pass

    lower_url = url.lower()
    domain = extract_evidence_domain(url)
    cat = (category or "").strip().lower()

    if cat in {"official", "safety"}:
        return EvidenceSourceType.OFFICIAL_PROVIDER
    if cat in {"official_tourism", "tourism"}:
        if any(
            tok in domain
            for tok in ("museum", "hotel", "resort", "air", "rail", "ferry", "metro", "pass")
        ):
            return EvidenceSourceType.OFFICIAL_PROVIDER
        return EvidenceSourceType.OFFICIAL_TOURISM
    if cat in {"booking_platform", "booking", "accommodation"}:
        if any(b in lower_url for b in _BOOKING_DOMAINS):
            return EvidenceSourceType.BOOKING_PLATFORM
        return (
            EvidenceSourceType.OFFICIAL_PROVIDER
            if ".gov" in domain
            else EvidenceSourceType.BOOKING_PLATFORM
        )
    if cat == "encyclopedia":
        return EvidenceSourceType.ENCYCLOPEDIA
    if cat in {"travel_guide", "guide"}:
        return EvidenceSourceType.EDITORIAL_GUIDE
    if cat in {"review_platform", "review", "food"}:
        return (
            EvidenceSourceType.REVIEW_PLATFORM
            if any(r in domain for r in _REVIEW_DOMAINS)
            else EvidenceSourceType.EDITORIAL_GUIDE
        )
    if cat == "blog_or_news":
        if any(s in domain for s in _SOCIAL_DOMAINS):
            return EvidenceSourceType.BLOG_OR_SOCIAL
        return EvidenceSourceType.EDITORIAL_GUIDE

    if any(b in lower_url for b in _BOOKING_DOMAINS):
        return EvidenceSourceType.BOOKING_PLATFORM
    if any(e in domain for e in _ENCYCLOPEDIA_DOMAINS):
        return EvidenceSourceType.ENCYCLOPEDIA
    if any(r in domain for r in _REVIEW_DOMAINS):
        return EvidenceSourceType.REVIEW_PLATFORM
    if any(ed in domain for ed in _EDITORIAL_DOMAINS):
        return EvidenceSourceType.EDITORIAL_GUIDE
    if any(soc in domain for soc in _SOCIAL_DOMAINS):
        return EvidenceSourceType.BLOG_OR_SOCIAL
    if any(gov in domain for gov in _EXPLICIT_HIGH_TRUST_DOMAINS):
        return EvidenceSourceType.OFFICIAL_TOURISM
    if ".gov" in domain or ".go." in domain or ".org" in domain:
        return EvidenceSourceType.OFFICIAL_PROVIDER
    return EvidenceSourceType.UNKNOWN


def classify_trust_level(
    *,
    source_type: EvidenceSourceType,
    verification: str = "unverified",
    confidence: float = 0.5,
    domain: str = "",
) -> EvidenceTrustLevel:
    """Assign deterministic EvidenceTrustLevel without trusting LLM claims blindly."""
    lower_domain = domain.lower()
    if source_type in {EvidenceSourceType.OFFICIAL_TOURISM, EvidenceSourceType.OFFICIAL_PROVIDER}:
        if (
            verification == "verified"
            or confidence >= 0.7
            or any(d in lower_domain for d in _EXPLICIT_HIGH_TRUST_DOMAINS)
        ):
            return EvidenceTrustLevel.HIGH
        return EvidenceTrustLevel.MEDIUM
    if source_type in {EvidenceSourceType.BOOKING_PLATFORM, EvidenceSourceType.ENCYCLOPEDIA}:
        if verification == "verified" and confidence >= 0.85:
            return EvidenceTrustLevel.HIGH
        return EvidenceTrustLevel.MEDIUM
    if source_type in {EvidenceSourceType.EDITORIAL_GUIDE, EvidenceSourceType.REVIEW_PLATFORM}:
        return (
            EvidenceTrustLevel.MEDIUM
            if confidence >= 0.5 or verification == "verified"
            else EvidenceTrustLevel.LOW
        )
    if source_type == EvidenceSourceType.BLOG_OR_SOCIAL:
        return EvidenceTrustLevel.LOW
    if verification == "verified" and confidence >= 0.7:
        return EvidenceTrustLevel.MEDIUM
    if confidence >= 0.45:
        return EvidenceTrustLevel.LOW
    return EvidenceTrustLevel.UNVERIFIED


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def coerce_evidence_source(raw: Any) -> EvidenceSource | None:
    """Coerce dict, ResearchSource, or SharedSource into a canonical validated EvidenceSource."""
    url_raw = _field(raw, "url")
    normalized_url = normalize_evidence_url(url_raw)
    if not normalized_url:
        return None

    domain = (_field(raw, "domain") or extract_evidence_domain(normalized_url)).lower()
    title = str(_field(raw, "title") or domain).strip()[:300] or domain
    category_val = _field(raw, "category")
    category_str = (
        category_val.value
        if hasattr(category_val, "value")
        else (str(category_val) if category_val else None)
    )
    src_type_val = _field(raw, "source_type")
    src_type_str = (
        src_type_val.value
        if hasattr(src_type_val, "value")
        else (str(src_type_val) if src_type_val else None)
    )
    source_type = classify_source_type(
        normalized_url,
        category=category_str,
        explicit_source_type=src_type_str,
    )

    verification_raw = _field(raw, "verification", "unverified")
    verification_str = (
        verification_raw.value
        if hasattr(verification_raw, "value")
        else str(verification_raw or "unverified")
    )
    if verification_str not in {"verified", "unverified", "stale"}:
        verification_str = "unverified"

    try:
        confidence = float(_field(raw, "confidence", 0.5) or 0.5)
    except (TypeError, ValueError):
        confidence = 0.5
    confidence = max(0.0, min(1.0, confidence))

    trust_raw = _field(raw, "trust_level")
    trust_str = (
        trust_raw.value if hasattr(trust_raw, "value") else (str(trust_raw) if trust_raw else None)
    )
    if trust_str:
        try:
            trust_level = EvidenceTrustLevel(trust_str)
        except ValueError:
            trust_level = classify_trust_level(
                source_type=source_type,
                verification=verification_str,
                confidence=confidence,
                domain=domain,
            )
    else:
        trust_level = classify_trust_level(
            source_type=source_type,
            verification=verification_str,
            confidence=confidence,
            domain=domain,
        )

    canon_id = canonical_source_id(normalized_url)
    publisher = _field(raw, "publisher") or _derive_publisher(domain, title)
    retrieved_at = _field(raw, "retrieved_at")
    published_at = _field(raw, "published_at")
    section = str(_field(raw, "section") or "general")[:60]
    content_hash = _field(raw, "content_hash")
    citation_number = _field(raw, "citation_number")

    return EvidenceSource(
        id=canon_id,
        title=title,
        url=normalized_url,
        publisher=str(publisher)[:200] if publisher else None,
        domain=domain[:200],
        source_type=source_type,
        category=category_str[:40] if category_str else None,
        trust_level=trust_level,
        verification=verification_str,  # type: ignore[arg-type]
        confidence=confidence,
        retrieved_at=retrieved_at,
        published_at=str(published_at)[:40] if published_at else None,
        section=section,
        content_hash=str(content_hash)[:64] if content_hash else None,
        citation_number=citation_number
        if isinstance(citation_number, int) and citation_number >= 1
        else None,
    )


_TRUST_RANK = {
    EvidenceTrustLevel.HIGH: 4,
    EvidenceTrustLevel.MEDIUM: 3,
    EvidenceTrustLevel.LOW: 2,
    EvidenceTrustLevel.UNVERIFIED: 1,
}
_VERIFICATION_RANK = {"verified": 3, "unverified": 2, "stale": 1}


def deduplicate_canonical_sources(
    raw_sources: Iterable[Any],
) -> tuple[list[EvidenceSource], dict[str, str]]:
    """Deduplicate sources by canonical normalized URL and return (sources, id_alias_map)."""
    by_id: dict[str, EvidenceSource] = {}
    order: list[str] = []
    aliases: dict[str, str] = {}

    for raw in raw_sources:
        canon = coerce_evidence_source(raw)
        if canon is None:
            continue
        raw_id = _field(raw, "id")
        if isinstance(raw_id, str) and raw_id.strip():
            aliases[raw_id.strip()] = canon.id
        aliases[canon.id] = canon.id

        existing = by_id.get(canon.id)
        if existing is None:
            by_id[canon.id] = canon
            order.append(canon.id)
            continue

        # Merge conservatively, keeping highest trust/verification and non-empty provenance.
        merged_trust = (
            canon.trust_level
            if _TRUST_RANK[canon.trust_level] > _TRUST_RANK[existing.trust_level]
            else existing.trust_level
        )
        merged_ver = (
            canon.verification
            if _VERIFICATION_RANK[canon.verification] > _VERIFICATION_RANK[existing.verification]
            else existing.verification
        )
        merged_retrieved = max(
            [dt for dt in (existing.retrieved_at, canon.retrieved_at) if dt is not None],
            default=None,
        )
        by_id[canon.id] = existing.model_copy(
            update={
                "title": existing.title if len(existing.title) >= len(canon.title) else canon.title,
                "publisher": existing.publisher or canon.publisher,
                "source_type": (
                    canon.source_type
                    if existing.source_type == EvidenceSourceType.UNKNOWN
                    else existing.source_type
                ),
                "category": existing.category or canon.category,
                "trust_level": merged_trust,
                "verification": merged_ver,
                "confidence": max(existing.confidence, canon.confidence),
                "retrieved_at": merged_retrieved,
                "published_at": existing.published_at or canon.published_at,
                "content_hash": existing.content_hash or canon.content_hash,
                "citation_number": existing.citation_number or canon.citation_number,
            }
        )

    return [by_id[sid] for sid in order], aliases


def build_source_lookup(
    raw_sources: Iterable[Any],
) -> tuple[dict[str, EvidenceSource], dict[str, str], dict[str, str]]:
    """Build (id -> EvidenceSource, url -> id, id_alias_map) lookup tables."""
    sources, aliases = deduplicate_canonical_sources(raw_sources)
    by_id = {src.id: src for src in sources}
    by_url = {src.url: src.id for src in sources}
    return by_id, by_url, aliases


def resolve_valid_source_ids(
    candidate_ids: Iterable[str] | None,
    candidate_urls: Iterable[str] | None,
    *,
    source_map: Mapping[str, EvidenceSource],
    url_map: Mapping[str, str] | None = None,
    aliases: Mapping[str, str] | None = None,
    limit: int = 4,
) -> list[str]:
    """Resolve and validate source IDs for one entity (never guesses unrelated sources)."""
    seen: set[str] = set()
    resolved: list[str] = []

    for raw_id in candidate_ids or ():
        if not isinstance(raw_id, str):
            continue
        cid = aliases.get(raw_id.strip(), raw_id.strip()) if aliases else raw_id.strip()
        if cid in source_map and cid not in seen:
            seen.add(cid)
            resolved.append(cid)
            if len(resolved) >= limit:
                return resolved

    if url_map is not None:
        for raw_url in candidate_urls or ():
            norm = normalize_evidence_url(raw_url)
            if not norm:
                continue
            cid = url_map.get(norm)
            if cid and cid in source_map and cid not in seen:
                seen.add(cid)
                resolved.append(cid)
                if len(resolved) >= limit:
                    return resolved

    return resolved


def validate_evidence_refs(
    refs: Iterable[EvidenceRef | Mapping[str, Any]],
    *,
    source_map: Mapping[str, EvidenceSource],
    aliases: Mapping[str, str] | None = None,
    limit: int = 24,
) -> list[EvidenceRef]:
    """Validate claim-level EvidenceRefs against active sources, degrading missing refs."""
    out: list[EvidenceRef] = []
    seen: set[tuple[str, str, str | None]] = set()

    for raw in refs:
        try:
            ref = raw if isinstance(raw, EvidenceRef) else EvidenceRef.model_validate(raw)
        except Exception:
            continue

        mapped_sid: str | None = None
        if ref.source_id:
            candidate = aliases.get(ref.source_id, ref.source_id) if aliases else ref.source_id
            if candidate in source_map:
                mapped_sid = candidate

        dedup_key = (ref.claim_type.value, ref.claim_key, mapped_sid)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        if mapped_sid is None:
            # Never pretend an unsourced claim is verified.
            honest_status = (
                EvidenceCoverageStatus.UNVERIFIED
                if ref.status == EvidenceCoverageStatus.VERIFIED
                else ref.status
            )
            note = ref.note
            if ref.source_id and not note:
                note = "Original source is unavailable; treat this detail as unverified."
            out.append(
                ref.model_copy(
                    update={
                        "source_id": None,
                        "status": honest_status,
                        "trust_level": EvidenceTrustLevel.UNVERIFIED,
                        "citation_number": None,
                        "note": note,
                    }
                )
            )
        else:
            src = source_map[mapped_sid]
            status = ref.status
            if src.verification == "stale" and status == EvidenceCoverageStatus.VERIFIED:
                status = EvidenceCoverageStatus.ESTIMATED
            out.append(
                ref.model_copy(
                    update={
                        "source_id": mapped_sid,
                        "status": status,
                        "trust_level": src.trust_level,
                        "retrieved_at": ref.retrieved_at or src.retrieved_at,
                        "published_at": ref.published_at or src.published_at,
                    }
                )
            )

        if len(out) >= limit:
            break

    return out


def _clean_excerpt(
    text: str | None, *, entity_name: str | None = None, max_len: int = 240
) -> str | None:
    if not text or not isinstance(text, str):
        return None
    normalized = " ".join(text.split())
    if not normalized:
        return None
    if entity_name:
        tokens = [t.lower() for t in re.findall(r"[a-z0-9]{3,}", entity_name)]
        lower = normalized.lower()
        for tok in tokens:
            idx = lower.find(tok)
            if idx > 40:
                start = max(0, idx - 40)
                snippet = normalized[start : start + max_len].strip()
                return snippet if start == 0 else f"...{snippet}"
    return normalized[:max_len]


def index_evidence_snippets(
    evidence: Iterable[Mapping[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    """Index raw ResearchEvidence dicts by canonical source_id for excerpt/content_hash lookup."""
    indexed: dict[str, dict[str, Any]] = {}
    for item in evidence or ():
        norm_url = normalize_evidence_url(item.get("url"))
        if not norm_url:
            continue
        sid = canonical_source_id(norm_url)
        if sid not in indexed:
            indexed[sid] = dict(item)
    return indexed


def _status_from_source(
    src: EvidenceSource,
    *,
    is_estimated: bool = False,
    is_unavailable: bool = False,
) -> EvidenceCoverageStatus:
    if is_unavailable:
        return EvidenceCoverageStatus.UNAVAILABLE
    if is_estimated or src.verification == "stale":
        return EvidenceCoverageStatus.ESTIMATED
    if src.verification == "verified":
        return EvidenceCoverageStatus.VERIFIED
    return EvidenceCoverageStatus.ESTIMATED


def build_entity_evidence_refs(
    *,
    entity_name: str,
    source_ids: Sequence[str],
    source_map: Mapping[str, EvidenceSource],
    evidence_by_sid: Mapping[str, Mapping[str, Any]] | None = None,
    has_price: bool = False,
    price_text: str | None = None,
    price_is_estimated: bool = True,
    price_is_unavailable: bool = False,
    opening_hours: str | None = None,
    has_location: bool = False,
    location_text: str | None = None,
    coordinate_source: str | None = None,
    listing_url: str | None = None,
    url_map: Mapping[str, str] | None = None,
    primary_claim_type: EvidenceClaimType = EvidenceClaimType.FACT,
    extra_note: str | None = None,
) -> list[EvidenceRef]:
    """Construct claim-level EvidenceRefs for one entity using only its own sources."""
    refs: list[EvidenceRef] = []
    valid_sids = [sid for sid in source_ids if sid in source_map]
    ev_map = evidence_by_sid or {}

    for sid in valid_sids[:3]:
        src = source_map[sid]
        snippet = _clean_excerpt(ev_map.get(sid, {}).get("content"), entity_name=entity_name)
        refs.append(
            EvidenceRef(
                claim_type=primary_claim_type,
                claim_key="overview",
                claim_text=entity_name[:300],
                source_id=sid,
                excerpt=snippet,
                status=_status_from_source(src),
                trust_level=src.trust_level,
                retrieved_at=src.retrieved_at,
                published_at=src.published_at,
            )
        )

    if not valid_sids:
        refs.append(
            EvidenceRef(
                claim_type=primary_claim_type,
                claim_key="overview",
                claim_text=entity_name[:300],
                source_id=None,
                status=EvidenceCoverageStatus.UNVERIFIED,
                trust_level=EvidenceTrustLevel.UNVERIFIED,
                note=extra_note or "No direct research source was matched for this item.",
            )
        )

    primary_sid = valid_sids[0] if valid_sids else None
    primary_src = source_map.get(primary_sid) if primary_sid else None
    primary_excerpt = (
        _clean_excerpt(ev_map.get(primary_sid, {}).get("content"), entity_name=entity_name)
        if primary_sid
        else None
    )

    if has_price or price_is_unavailable or price_text:
        if price_is_unavailable:
            refs.append(
                EvidenceRef(
                    claim_type=EvidenceClaimType.PRICE,
                    claim_key="price",
                    claim_text=(price_text or "Pricing unavailable")[:300],
                    source_id=primary_sid,
                    excerpt=primary_excerpt,
                    status=EvidenceCoverageStatus.UNAVAILABLE,
                    trust_level=primary_src.trust_level
                    if primary_src
                    else EvidenceTrustLevel.UNVERIFIED,
                    retrieved_at=primary_src.retrieved_at if primary_src else None,
                    published_at=primary_src.published_at if primary_src else None,
                    note="Exact price could not be verified from retrieved sources.",
                )
            )
        else:
            refs.append(
                EvidenceRef(
                    claim_type=EvidenceClaimType.PRICE,
                    claim_key="price",
                    claim_text=(price_text or entity_name)[:300],
                    source_id=primary_sid,
                    excerpt=primary_excerpt,
                    status=(
                        EvidenceCoverageStatus.ESTIMATED
                        if (price_is_estimated or primary_src is None)
                        else _status_from_source(primary_src)
                    ),
                    trust_level=primary_src.trust_level
                    if primary_src
                    else EvidenceTrustLevel.UNVERIFIED,
                    retrieved_at=primary_src.retrieved_at if primary_src else None,
                    published_at=primary_src.published_at if primary_src else None,
                    note=None
                    if primary_src and not price_is_estimated
                    else "Indicative estimate; confirm live pricing on provider site.",
                )
            )

    if opening_hours:
        refs.append(
            EvidenceRef(
                claim_type=EvidenceClaimType.OPENING_HOURS,
                claim_key="opening_hours",
                claim_text=opening_hours[:300],
                source_id=primary_sid,
                excerpt=primary_excerpt,
                status=(
                    _status_from_source(primary_src, is_estimated=True)
                    if primary_src
                    and primary_src.source_type
                    in {EvidenceSourceType.OFFICIAL_PROVIDER, EvidenceSourceType.OFFICIAL_TOURISM}
                    else (
                        EvidenceCoverageStatus.ESTIMATED
                        if primary_src
                        else EvidenceCoverageStatus.UNVERIFIED
                    )
                ),
                trust_level=primary_src.trust_level
                if primary_src
                else EvidenceTrustLevel.UNVERIFIED,
                retrieved_at=primary_src.retrieved_at if primary_src else None,
                published_at=primary_src.published_at if primary_src else None,
            )
        )

    if has_location or location_text:
        loc_verified = bool(
            primary_src and coordinate_source in {"official", "research_evidence", "dataset"}
        )
        refs.append(
            EvidenceRef(
                claim_type=EvidenceClaimType.LOCATION,
                claim_key="location",
                claim_text=(location_text or entity_name)[:300],
                source_id=primary_sid,
                status=(
                    _status_from_source(primary_src, is_estimated=not loc_verified)
                    if primary_src
                    else EvidenceCoverageStatus.UNVERIFIED
                ),
                trust_level=primary_src.trust_level
                if primary_src
                else EvidenceTrustLevel.UNVERIFIED,
                retrieved_at=primary_src.retrieved_at if primary_src else None,
            )
        )

    if listing_url:
        norm_listing = normalize_evidence_url(listing_url)
        listing_sid = url_map.get(norm_listing) if (norm_listing and url_map) else None
        if listing_sid and listing_sid in source_map:
            listing_src = source_map[listing_sid]
            refs.append(
                EvidenceRef(
                    claim_type=EvidenceClaimType.BOOKING_PROVIDER,
                    claim_key="booking_provider",
                    claim_text=listing_src.title[:300],
                    source_id=listing_sid,
                    status=_status_from_source(listing_src),
                    trust_level=listing_src.trust_level,
                    retrieved_at=listing_src.retrieved_at,
                    published_at=listing_src.published_at,
                )
            )

    return validate_evidence_refs(refs, source_map=source_map)


def assign_citation_numbers(
    refs: Iterable[EvidenceRef],
    source_map: Mapping[str, EvidenceSource],
) -> tuple[list[EvidenceRef], list[EvidenceSource]]:
    """Assign deterministic 1-based [n] numbers to referenced sources in order."""
    sid_to_num: dict[str, int] = {}
    ordered_sources: list[EvidenceSource] = []
    updated_refs: list[EvidenceRef] = []

    for ref in refs:
        if not ref.source_id or ref.source_id not in source_map:
            updated_refs.append(ref.model_copy(update={"citation_number": None}))
            continue
        num = sid_to_num.get(ref.source_id)
        if num is None:
            num = len(ordered_sources) + 1
            sid_to_num[ref.source_id] = num
            ordered_sources.append(
                source_map[ref.source_id].model_copy(update={"citation_number": num})
            )
        updated_refs.append(ref.model_copy(update={"citation_number": num}))

    return updated_refs, ordered_sources


def sanitize_message_citations(
    text: str,
    *,
    source_map: Mapping[str, EvidenceSource],
    scoped_sources: Sequence[EvidenceSource] | None = None,
    candidate_refs: Sequence[EvidenceRef] | None = None,
    aliases: Mapping[str, str] | None = None,
) -> tuple[str, list[EvidenceRef], list[EvidenceSource]]:
    """Validate and normalize inline [n] markers in assistant text against allowed EvidenceSources.

    Invalid, dangling, or unbacked markers are stripped rather than rendered.
    Returns (cleaned_text, validated_refs, ordered_message_sources).
    """
    url_to_sid = {src.url: sid for sid, src in source_map.items()}

    def _resolve_sid(raw_sid: str | None, url: str | None = None) -> str | None:
        if raw_sid:
            cand = aliases.get(raw_sid, raw_sid) if aliases else raw_sid
            if cand in source_map:
                return cand
        if url:
            norm = normalize_evidence_url(url)
            if norm and norm in url_to_sid:
                return url_to_sid[norm]
        return None

    available_by_num: dict[int, EvidenceSource] = {}
    for idx, src in enumerate(scoped_sources or (), start=1):
        resolved_sid = _resolve_sid(src.id, src.url)
        if resolved_sid and resolved_sid in source_map:
            available_by_num[src.citation_number or idx] = source_map[resolved_sid]

    used_sids: list[str] = []
    sid_to_final_num: dict[str, int] = {}

    def _register_sid(sid: str) -> int | None:
        if sid not in source_map:
            return None
        if sid not in sid_to_final_num:
            used_sids.append(sid)
            sid_to_final_num[sid] = len(used_sids)
        return sid_to_final_num[sid]

    def _replace_marker(match: re.Match[str]) -> str:
        token = match.group(1)
        if token.lower().startswith("s"):
            sid = token.lower()
            num = _register_sid(sid)
            return f"[{num}]" if num is not None else ""
        try:
            idx = int(token)
        except ValueError:
            return ""
        src = available_by_num.get(idx)
        if src is None:
            return ""
        num = _register_sid(src.id)
        return f"[{num}]" if num is not None else ""

    cleaned = _CITATION_MARKER_RE.sub(_replace_marker, text or "")
    cleaned = re.sub(r"[ \t]+([.,;:!?])", r"\1", cleaned)
    cleaned = re.sub(r" {2,}", " ", cleaned).strip()

    # Validate candidate refs and keep only cited sources or explicit unsourced claims.
    valid_refs = validate_evidence_refs(candidate_refs or (), source_map=source_map)
    final_refs: list[EvidenceRef] = []
    covered_sids: set[str] = set()
    for ref in valid_refs:
        if ref.source_id and ref.source_id in sid_to_final_num:
            covered_sids.add(ref.source_id)
            final_refs.append(
                ref.model_copy(update={"citation_number": sid_to_final_num[ref.source_id]})
            )
        elif ref.source_id and not used_sids and ref.source_id in source_map:
            # Preserve structured claim attribution even when prose omitted [n] markers.
            num = _register_sid(ref.source_id)
            if num is not None:
                covered_sids.add(ref.source_id)
                final_refs.append(ref.model_copy(update={"citation_number": num}))
        elif ref.source_id is None:
            final_refs.append(ref)

    for sid in used_sids:
        if sid not in covered_sids:
            src = source_map[sid]
            final_refs.append(
                EvidenceRef(
                    claim_type=EvidenceClaimType.RECOMMENDATION,
                    claim_key="assistant_response",
                    claim_text=src.title[:300],
                    source_id=sid,
                    status=_status_from_source(src),
                    trust_level=src.trust_level,
                    retrieved_at=src.retrieved_at,
                    published_at=src.published_at,
                    citation_number=sid_to_final_num[sid],
                )
            )

    ordered_sources = [
        source_map[sid].model_copy(update={"citation_number": sid_to_final_num[sid]})
        for sid in used_sids
    ]
    return cleaned, final_refs, ordered_sources


def utc_iso(dt: datetime | None) -> str | None:
    """Serialize datetimes cleanly when building JSON-safe snapshots or evidence metadata."""
    return dt.isoformat() if isinstance(dt, datetime) else None


def build_booking_evidence_refs(
    *,
    title: str,
    price_amount: float | None,
    currency: str | None,
    price_status_value: str,
    is_manual: bool,
    safe_primary_url: str | None,
    primary_link_type: str,
    safe_price_url: str | None,
    price_source_name: str | None,
    price_retrieved_at: datetime | None,
    price_assumptions: str | None,
    external_provider_name: str | None,
    conv_status: str | None,
    source_map: dict[str, EvidenceSource],
    url_map: dict[str, str],
) -> list[EvidenceRef]:
    """Build validated claim-level EvidenceRefs for one booking item without fabricating sources."""
    refs: list[EvidenceRef] = []
    norm_price = normalize_evidence_url(safe_price_url)
    price_sid = url_map.get(norm_price) if norm_price else None
    if not price_sid and norm_price:
        coerced = coerce_evidence_source(
            {
                "title": price_source_name or title,
                "url": norm_price,
                "retrieved_at": price_retrieved_at,
            }
        )
        if coerced is not None:
            source_map.setdefault(coerced.id, coerced)
            url_map.setdefault(coerced.url, coerced.id)
            price_sid = coerced.id

    if price_status_value == "unavailable" or price_amount is None:
        refs.append(
            EvidenceRef(
                claim_type=EvidenceClaimType.PRICE,
                claim_key="price",
                claim_text=f"{title}: price unavailable",
                source_id=price_sid,
                status=EvidenceCoverageStatus.UNAVAILABLE,
                note="Exact price could not be verified from retrieved sources.",
            )
        )
    else:
        is_verified = (
            price_status_value == "verified"
            and price_sid is not None
            and conv_status not in ("converted", "stale")
        )
        refs.append(
            EvidenceRef(
                claim_type=EvidenceClaimType.PRICE,
                claim_key="price",
                claim_text=f"{currency or ''} {price_amount}".strip(),
                source_id=price_sid,
                status=(
                    EvidenceCoverageStatus.VERIFIED
                    if is_verified
                    else (
                        EvidenceCoverageStatus.ESTIMATED
                        if price_sid is not None or not is_manual
                        else EvidenceCoverageStatus.UNVERIFIED
                    )
                ),
                note=price_assumptions,
            )
        )

    if safe_primary_url:
        norm_prov = normalize_evidence_url(safe_primary_url)
        prov_sid = url_map.get(norm_prov) if norm_prov else None
        is_direct = primary_link_type in ("direct_booking", "official_provider")
        refs.append(
            EvidenceRef(
                claim_type=EvidenceClaimType.BOOKING_PROVIDER,
                claim_key="booking_provider",
                claim_text=external_provider_name or title,
                source_id=prov_sid,
                status=(
                    EvidenceCoverageStatus.VERIFIED
                    if is_direct and prov_sid is not None
                    else EvidenceCoverageStatus.ESTIMATED
                ),
                note=(
                    None
                    if is_direct
                    else (
                        "External provider search link; "
                        "confirm live pricing & availability on provider site."
                    )
                ),
            )
        )
    return validate_evidence_refs(refs, source_map=source_map)
