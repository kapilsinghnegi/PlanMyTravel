from __future__ import annotations

import hashlib
import ipaddress
from collections.abc import Iterable
from datetime import datetime
from typing import Protocol
from urllib.parse import urlsplit, urlunsplit

from planmytravel.planning.evidence import (
    _derive_publisher,
    classify_source_type,
    classify_trust_level,
)
from planmytravel.schemas.research import ResearchSource, SourceCategory, VerificationStatus

_TRACKING_PREFIXES = ("utm_", "gclid", "fbclid", "mc_cid", "mc_eid")


def _category(value: object) -> SourceCategory:
    try:
        return SourceCategory(str(value))
    except ValueError:
        return SourceCategory.OTHER


def _verification(value: object) -> VerificationStatus:
    try:
        return VerificationStatus(str(value))
    except ValueError:
        return VerificationStatus.UNVERIFIED


class SourceLike(Protocol):
    title: str
    url: str


def _is_public_host(host: str) -> bool:
    normalized = host.strip().lower().strip("[]")
    if not normalized or normalized in {"localhost", "127.0.0.1", "::1"}:
        return False
    if normalized.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        address = ipaddress.ip_address(normalized)
    except ValueError:
        return "." in normalized
    return address.is_global


def normalize_url(raw_url: str) -> str | None:
    """Return a safe, canonical http(s) URL or None when it is unusable."""
    candidate = raw_url.strip()
    if not candidate:
        return None
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"}:
        return None
    if not parts.hostname or not _is_public_host(parts.hostname):
        return None
    if parts.username or parts.password:
        return None

    scheme = parts.scheme.lower()
    host = parts.hostname.lower()
    try:
        port = parts.port
    except ValueError:
        return None
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"

    query_parts = []
    for chunk in parts.query.split("&"):
        if not chunk:
            continue
        key = chunk.split("=", 1)[0].lower()
        if key.startswith(_TRACKING_PREFIXES):
            continue
        query_parts.append(chunk)
    query_parts.sort()
    query = "&".join(query_parts)

    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return urlunsplit((scheme, netloc, path, query, ""))


def source_id_for_url(url: str) -> str:
    return "s" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]


def normalize_sources(
    raw_sources: Iterable[SourceLike],
    *,
    max_sources: int,
    retrieved_at: datetime,
) -> list[ResearchSource]:
    """Keep only unique, public, actually retrieved sources."""
    seen: set[str] = set()
    sources: list[ResearchSource] = []
    for raw in raw_sources:
        url = normalize_url(raw.url)
        if url is None or url in seen:
            continue
        seen.add(url)
        host = urlsplit(url).hostname or ""
        domain = host.removeprefix("www.")
        if not domain:
            continue
        title = " ".join(raw.title.split()) or domain
        src_type = classify_source_type(url, category=SourceCategory.OTHER.value)
        trust = classify_trust_level(
            source_type=src_type,
            verification=VerificationStatus.UNVERIFIED.value,
            confidence=0.5,
            domain=domain,
        )
        sources.append(
            ResearchSource(
                id=source_id_for_url(url),
                title=title[:300],
                url=url,
                publisher=_derive_publisher(domain, title),
                domain=domain[:200],
                category=SourceCategory.OTHER,
                source_type=src_type,
                trust_level=trust,
                retrieved_at=retrieved_at,
                section="general",
            )
        )
        if len(sources) >= max_sources:
            break
    return sources


def sources_from_evidence(
    evidence: Iterable[object],
    *,
    max_sources: int,
    default_retrieved_at: datetime,
) -> list[ResearchSource]:
    """Build research sources from persisted evidence, preserving retrieval time."""
    seen: set[str] = set()
    sources: list[ResearchSource] = []
    for item in evidence:
        raw_url = str(getattr(item, "url", "") or "")
        url = normalize_url(raw_url)
        if url is None or url in seen:
            continue
        seen.add(url)
        host = urlsplit(url).hostname or ""
        domain = host.removeprefix("www.")
        if not domain:
            continue
        title = " ".join(str(getattr(item, "title", "") or "").split()) or domain
        retrieved_at = getattr(item, "retrieved_at", None) or default_retrieved_at
        section = str(getattr(item, "section", "general") or "general")[:60]
        confidence = getattr(item, "confidence", None)
        conf_val = float(confidence) if isinstance(confidence, (int, float)) else 0.5
        category_val = _category(getattr(item, "source_type", None))
        verification_val = _verification(getattr(item, "verification", None))
        src_type = classify_source_type(url, category=category_val.value)
        trust = classify_trust_level(
            source_type=src_type,
            verification=verification_val.value,
            confidence=conf_val,
            domain=domain,
        )
        raw_content = getattr(item, "content", None)
        content_hash = (
            hashlib.sha256(raw_content.encode("utf-8")).hexdigest()[:64]
            if isinstance(raw_content, str) and raw_content.strip()
            else None
        )
        raw_published = getattr(item, "published_at", None)
        sources.append(
            ResearchSource(
                id=source_id_for_url(url),
                title=title[:300],
                url=url,
                publisher=_derive_publisher(domain, title),
                domain=domain[:200],
                category=category_val,
                source_type=src_type,
                trust_level=trust,
                confidence=conf_val,
                verification=verification_val,
                retrieved_at=retrieved_at,
                published_at=str(raw_published)[:40] if raw_published else None,
                section=section,
                content_hash=content_hash,
            )
        )
        if len(sources) >= max_sources:
            break
    return sources


__all__ = [
    "SourceLike",
    "normalize_sources",
    "normalize_url",
    "source_id_for_url",
    "sources_from_evidence",
]
