from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class WebErrorCategory(StrEnum):
    AUTH = "auth"
    QUOTA = "quota"
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    NETWORK = "network"
    SERVER = "server"
    BAD_REQUEST = "bad_request"
    UNKNOWN = "unknown"


class WebResearchFailure(Exception):
    """A classified web-research failure."""

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        category: WebErrorCategory,
        retry_after: float | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.category = category
        self.retry_after = retry_after
        self.status_code = status_code

    @property
    def is_rate_limit(self) -> bool:
        return self.category in {WebErrorCategory.RATE_LIMIT, WebErrorCategory.QUOTA}

    @property
    def is_quota(self) -> bool:
        return self.category is WebErrorCategory.QUOTA

    def __str__(self) -> str:
        return f"{self.provider}: {self.category.value}: {self.args[0] if self.args else ''}"


@dataclass(frozen=True, slots=True)
class WebResult:
    title: str
    url: str
    content: str | None = None
    score: float | None = None
    published_date: str | None = None


@dataclass(frozen=True, slots=True)
class WebSearchResponse:
    query: str
    provider: str
    results: list[WebResult] = field(default_factory=list)
    retrieved_at: datetime | None = None

    @property
    def is_empty(self) -> bool:
        return not self.results


__all__ = [
    "WebErrorCategory",
    "WebResearchFailure",
    "WebResult",
    "WebSearchResponse",
]
