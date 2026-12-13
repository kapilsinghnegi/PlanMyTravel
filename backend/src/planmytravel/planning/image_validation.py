"""SSRF-safe image URL validation, redirect checking, content-type enforcement, and TTL caching."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlparse

import httpx

_BLOCKED_THUMBNAIL_HOSTS = (
    "gstatic.com",
    "googleusercontent.com",
    "ggpht.com",
    "images.unsplash.com",
    "images.pexels.com",
)
_BLOCKED_HOSTNAMES = frozenset({"localhost", "localhost.localdomain"})
_ALLOWED_IMAGE_MIME_PREFIXES = (
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/avif",
    "image/gif",
)


@dataclass(frozen=True, slots=True)
class ImageValidationOutcome:
    url: str
    is_valid: bool
    image_status: str  # "verified" | "expired" | "unavailable"
    content_type: str | None = None
    content_length: int | None = None
    validated_at: datetime | None = None
    reason: str | None = None


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def validate_remote_image_url(raw_url: str | None) -> str | None:
    """Validate syntax, scheme, non-thumbnail origin, and non-private literal host."""
    if not raw_url:
        return None
    candidate = raw_url.strip()
    if not candidate or len(candidate) > 2000 or any(ch.isspace() for ch in candidate):
        return None
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return None
    if parsed.scheme.lower() != "https":
        return None
    host = (parsed.hostname or "").lower().rstrip(".")
    if (
        not host
        or host in _BLOCKED_HOSTNAMES
        or host.endswith((".local", ".internal", ".localhost"))
    ):
        return None
    if any(blocked in host for blocked in _BLOCKED_THUMBNAIL_HOSTS):
        return None
    if host == "www.google.com" or host == "google.com":
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if "." not in host:
            return None
        return candidate
    if not _is_public_ip(host):
        return None
    return candidate


def resolve_public_host(hostname: str) -> bool:
    """Resolve DNS and confirm every address is publicly routable (blocks SSRF)."""
    host = hostname.lower().rstrip(".")
    if not host or host in _BLOCKED_HOSTNAMES or host.endswith((".local", ".internal")):
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError:
            return False
        if not infos:
            return False
        return all(_is_public_ip(str(info[4][0])) for info in infos)
    return _is_public_ip(host)


class _ValidationCache:
    """Bounded in-memory TTL cache for remote image validation outcomes."""

    def __init__(
        self, *, valid_ttl_seconds: float = 3600.0, failed_ttl_seconds: float = 300.0
    ) -> None:
        self.valid_ttl_seconds = valid_ttl_seconds
        self.failed_ttl_seconds = failed_ttl_seconds
        self._entries: dict[str, tuple[float, ImageValidationOutcome]] = {}

    def get(self, url: str) -> ImageValidationOutcome | None:
        hit = self._entries.get(url)
        if not hit:
            return None
        expires_at, outcome = hit
        if time.monotonic() > expires_at:
            self._entries.pop(url, None)
            return None
        return outcome

    def set(self, url: str, outcome: ImageValidationOutcome) -> None:
        if len(self._entries) > 512:
            oldest_key = next(iter(self._entries))
            self._entries.pop(oldest_key, None)
        ttl = self.valid_ttl_seconds if outcome.is_valid else self.failed_ttl_seconds
        self._entries[url] = (time.monotonic() + ttl, outcome)

    def clear(self) -> None:
        self._entries.clear()


_VALIDATION_CACHE = _ValidationCache()


def _is_valid_image_content_type(content_type: str | None) -> bool:
    if not content_type:
        return False
    mime = content_type.split(";", 1)[0].strip().lower()
    return mime in _ALLOWED_IMAGE_MIME_PREFIXES


async def verify_remote_image(
    raw_url: str | None,
    *,
    client: httpx.AsyncClient | None = None,
    timeout_seconds: float = 4.0,
    max_bytes: int = 5_000_000,
    max_redirects: int = 3,
    check_dns: bool = True,
    use_cache: bool = True,
) -> ImageValidationOutcome:
    """Verify remote image availability, redirect safety, content-type, and size limit."""
    now = datetime.now(UTC)
    safe_url = validate_remote_image_url(raw_url)
    if not safe_url:
        return ImageValidationOutcome(
            url=raw_url or "",
            is_valid=False,
            image_status="unavailable",
            validated_at=now,
            reason="Unsafe or invalid image URL",
        )

    if use_cache:
        cached = _VALIDATION_CACHE.get(safe_url)
        if cached is not None:
            return cached

    current_url = safe_url
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=False)

    try:
        for _ in range(max_redirects + 1):
            parsed = urlparse(current_url)
            host = parsed.hostname or ""
            if check_dns and not await asyncio.to_thread(resolve_public_host, host):
                outcome = ImageValidationOutcome(
                    url=safe_url,
                    is_valid=False,
                    image_status="unavailable",
                    validated_at=now,
                    reason="Target host is private or unresolvable",
                )
                if use_cache:
                    _VALIDATION_CACHE.set(safe_url, outcome)
                return outcome

            headers = {"User-Agent": "PlanMyTravel/1.0 (visual-research-validator)"}
            resp = await http.head(current_url, headers=headers, timeout=timeout_seconds)
            if resp.status_code in {405, 501}:
                async with http.stream(
                    "GET",
                    current_url,
                    headers={**headers, "Range": "bytes=0-1023"},
                    timeout=timeout_seconds,
                ) as get_resp:
                    resp = get_resp

            if resp.status_code in {301, 302, 303, 307, 308}:
                location = resp.headers.get("location")
                if not location:
                    break
                next_url = validate_remote_image_url(urljoin(current_url, location))
                if not next_url:
                    outcome = ImageValidationOutcome(
                        url=safe_url,
                        is_valid=False,
                        image_status="unavailable",
                        validated_at=now,
                        reason="Unsafe redirect target",
                    )
                    if use_cache:
                        _VALIDATION_CACHE.set(safe_url, outcome)
                    return outcome
                current_url = next_url
                continue

            if resp.status_code in {404, 410}:
                outcome = ImageValidationOutcome(
                    url=safe_url,
                    is_valid=False,
                    image_status="expired",
                    validated_at=now,
                    reason=f"HTTP {resp.status_code}",
                )
                if use_cache:
                    _VALIDATION_CACHE.set(safe_url, outcome)
                return outcome

            if not (200 <= resp.status_code < 300):
                outcome = ImageValidationOutcome(
                    url=safe_url,
                    is_valid=False,
                    image_status="unavailable",
                    validated_at=now,
                    reason=f"HTTP {resp.status_code}",
                )
                if use_cache:
                    _VALIDATION_CACHE.set(safe_url, outcome)
                return outcome

            ctype = resp.headers.get("content-type")
            raw_len = resp.headers.get("content-length")
            content_len = int(raw_len) if raw_len and raw_len.isdigit() else None
            if content_len is not None and content_len > max_bytes:
                outcome = ImageValidationOutcome(
                    url=safe_url,
                    is_valid=False,
                    image_status="unavailable",
                    content_type=ctype,
                    content_length=content_len,
                    validated_at=now,
                    reason="Image exceeds maximum allowed size",
                )
                if use_cache:
                    _VALIDATION_CACHE.set(safe_url, outcome)
                return outcome

            if not _is_valid_image_content_type(ctype):
                outcome = ImageValidationOutcome(
                    url=safe_url,
                    is_valid=False,
                    image_status="unavailable",
                    content_type=ctype,
                    content_length=content_len,
                    validated_at=now,
                    reason="Response is not a supported raster image MIME type",
                )
                if use_cache:
                    _VALIDATION_CACHE.set(safe_url, outcome)
                return outcome

            outcome = ImageValidationOutcome(
                url=safe_url,
                is_valid=True,
                image_status="verified",
                content_type=ctype,
                content_length=content_len,
                validated_at=now,
            )
            if use_cache:
                _VALIDATION_CACHE.set(safe_url, outcome)
            return outcome

        outcome = ImageValidationOutcome(
            url=safe_url,
            is_valid=False,
            image_status="unavailable",
            validated_at=now,
            reason="Too many redirects",
        )
        if use_cache:
            _VALIDATION_CACHE.set(safe_url, outcome)
        return outcome
    except (httpx.HTTPError, ValueError, OSError) as exc:
        outcome = ImageValidationOutcome(
            url=safe_url,
            is_valid=False,
            image_status="unavailable",
            validated_at=now,
            reason=type(exc).__name__,
        )
        if use_cache:
            _VALIDATION_CACHE.set(safe_url, outcome)
        return outcome
    finally:
        if owns_client:
            await http.aclose()


__all__ = [
    "_VALIDATION_CACHE",
    "ImageValidationOutcome",
    "resolve_public_host",
    "validate_remote_image_url",
    "verify_remote_image",
]
