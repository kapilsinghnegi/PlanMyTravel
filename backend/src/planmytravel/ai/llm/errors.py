"""LLM failure classification.

Rate limits are not interchangeable: a temporary per-minute throttle can be waited
out, while a daily token quota will not recover within a normal retry window. The
worker uses these categories to decide between an inline retry, a rate-limit
reschedule and switching to an independent fallback provider.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from enum import StrEnum

from planmytravel.core.exceptions import LLMProviderError


class LLMErrorCategory(StrEnum):
    RATE_LIMIT_RPM = "rate_limit_rpm"
    RATE_LIMIT_RPD = "rate_limit_rpd"
    RATE_LIMIT_TPM = "rate_limit_tpm"
    RATE_LIMIT_TPD = "rate_limit_tpd"
    RATE_LIMIT_GENERIC = "rate_limit"
    AUTH = "auth"
    BAD_REQUEST = "bad_request"
    SERVER = "server"
    TIMEOUT = "timeout"
    NETWORK = "network"
    INVALID_RESPONSE = "invalid_response"
    CONFIGURATION = "configuration"
    UNKNOWN = "unknown"


_RATE_LIMIT_CATEGORIES = frozenset(
    {
        LLMErrorCategory.RATE_LIMIT_RPM,
        LLMErrorCategory.RATE_LIMIT_RPD,
        LLMErrorCategory.RATE_LIMIT_TPM,
        LLMErrorCategory.RATE_LIMIT_TPD,
        LLMErrorCategory.RATE_LIMIT_GENERIC,
    }
)
_DAILY_CATEGORIES = frozenset({LLMErrorCategory.RATE_LIMIT_RPD, LLMErrorCategory.RATE_LIMIT_TPD})

_DURATION_RE = re.compile(r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>ms|s|m|h|d)", re.IGNORECASE)
_RETRY_HINT_RE = re.compile(
    r"(?:try again|retry|reset)[^0-9]{0,24}((?:\d+(?:\.\d+)?\s*(?:ms|s|m|h|d)\s*)+)",
    re.IGNORECASE,
)
_UNIT_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86_400.0}


def is_rate_limit(category: LLMErrorCategory) -> bool:
    return category in _RATE_LIMIT_CATEGORIES


def is_daily_quota(category: LLMErrorCategory) -> bool:
    return category in _DAILY_CATEGORIES


def parse_duration(value: str | None) -> float | None:
    """Parse values like ``120``, ``6m0s`` or ``2m59.56s`` into seconds."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    matches = list(_DURATION_RE.finditer(text))
    if not matches:
        return None
    total = sum(
        float(match.group("value")) * _UNIT_SECONDS[match.group("unit").lower()]
        for match in matches
    )
    return max(0.0, round(total, 3))


def retry_after_seconds(headers: Mapping[str, str] | None) -> float | None:
    if not headers:
        return None
    normalized = {str(key).lower(): value for key, value in headers.items()}
    for key in ("retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        parsed = parse_duration(normalized.get(key))
        if parsed is not None:
            return parsed
    return None


def retry_after_from_message(message: str | None) -> float | None:
    """Extract a provider's "try again in 28m9s" hint from an error body."""
    if not message:
        return None
    match = _RETRY_HINT_RE.search(message)
    if match is None:
        return None
    return parse_duration(match.group(1))


def classify_rate_limit_message(message: str) -> LLMErrorCategory:
    text = message.lower()
    if any(marker in text for marker in ("tokens per day", "tpd", "daily token")):
        return LLMErrorCategory.RATE_LIMIT_TPD
    if any(marker in text for marker in ("tokens per minute", "tpm", "limit 8000")):
        return LLMErrorCategory.RATE_LIMIT_TPM
    if any(marker in text for marker in ("requests per day", "rpd", "daily request")):
        return LLMErrorCategory.RATE_LIMIT_RPD
    if any(marker in text for marker in ("requests per minute", "rpm")):
        return LLMErrorCategory.RATE_LIMIT_RPM
    if "per day" in text or "daily" in text or "24 hour" in text:
        return LLMErrorCategory.RATE_LIMIT_RPD
    return LLMErrorCategory.RATE_LIMIT_GENERIC


def classify_status_code(
    status_code: int | None,
    *,
    message: str = "",
    headers: Mapping[str, str] | None = None,
) -> LLMErrorCategory:
    if status_code in {401, 403}:
        return LLMErrorCategory.AUTH
    if status_code in {413, 429}:
        rate_cat = classify_rate_limit_message(message)
        if rate_cat is not LLMErrorCategory.RATE_LIMIT_GENERIC:
            return rate_cat
        if status_code == 429:
            return LLMErrorCategory.RATE_LIMIT_GENERIC
        if any(marker in message.lower() for marker in ("rate_limit", "rate limit")):
            return LLMErrorCategory.RATE_LIMIT_TPM
        return LLMErrorCategory.BAD_REQUEST
    if status_code in {408, 504}:
        return LLMErrorCategory.TIMEOUT
    if status_code is not None and status_code >= 500:
        return LLMErrorCategory.SERVER
    if status_code is not None and 400 <= status_code < 500:
        markers = ("rate_limit", "rate limit", "tpm", "tpd", "tokens per minute", "tokens per day")
        if any(marker in message.lower() for marker in markers):
            return classify_rate_limit_message(message)
        return LLMErrorCategory.BAD_REQUEST
    return LLMErrorCategory.UNKNOWN


class LLMProviderFailure(LLMProviderError):
    """A classified provider failure with retry guidance."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        model: str,
        category: LLMErrorCategory,
        retry_after: float | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.model = model
        self.category = category
        self.retry_after = retry_after
        self.status_code = status_code

    @property
    def is_rate_limit(self) -> bool:
        return is_rate_limit(self.category)

    @property
    def daily_quota(self) -> bool:
        return is_daily_quota(self.category)

    @property
    def public_status_code(self) -> int:
        """HTTP status safe to return to a browser."""
        if self.category in _RATE_LIMIT_CATEGORIES and not self.daily_quota:
            return 429
        if self.category in {LLMErrorCategory.BAD_REQUEST, LLMErrorCategory.INVALID_RESPONSE}:
            return 502
        return 503

    @property
    def public_code(self) -> str:
        """Stable machine code for the frontend, with no provider detail."""
        if self.category in {LLMErrorCategory.CONFIGURATION, LLMErrorCategory.AUTH}:
            return "ai_provider_not_configured"
        if self.daily_quota:
            return "ai_quota_exhausted"
        if is_rate_limit(self.category):
            return "ai_rate_limited"
        if self.category is LLMErrorCategory.INVALID_RESPONSE:
            return "ai_response_failed"
        return "ai_provider_unavailable"

    @property
    def public_message(self) -> str:
        """User-safe explanation. Never includes raw provider text."""
        if self.category is LLMErrorCategory.CONFIGURATION:
            return (
                "The AI assistant is not configured yet. "
                "Add an AI provider API key in AI Provider Settings to enable it."
            )
        if self.category is LLMErrorCategory.AUTH:
            return (
                "The AI provider rejected its credentials. "
                "Update the provider key in AI Provider Settings."
            )
        if self.daily_quota:
            return (
                "The AI assistant has reached its usage limit for now. "
                "Please try again later, or add your own provider key in AI Provider Settings."
            )
        if is_rate_limit(self.category):
            return "The AI assistant is busy right now. Please try again in a moment."
        if self.category is LLMErrorCategory.INVALID_RESPONSE:
            return "The AI assistant returned an unexpected response. Please try again."
        return "The AI assistant is temporarily unavailable. Please try again shortly."

    def __str__(self) -> str:
        return f"{self.provider}/{self.model}: {self.category.value}: {self.message}"


def failure_from_headers(
    message: str,
    *,
    provider: str,
    model: str,
    status_code: int | None,
    headers: Mapping[str, str] | None,
) -> LLMProviderFailure:
    category = classify_status_code(status_code, message=message, headers=headers)
    return LLMProviderFailure(
        message,
        provider=provider,
        model=model,
        category=category,
        retry_after=retry_after_seconds(headers),
        status_code=status_code,
    )
