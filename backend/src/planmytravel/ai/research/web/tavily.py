from __future__ import annotations

import asyncio
import logging
import random
from datetime import UTC, datetime
from typing import Any

import httpx

from planmytravel.ai.llm.errors import parse_duration, retry_after_from_message
from planmytravel.ai.research.web.types import (
    WebErrorCategory,
    WebResearchFailure,
    WebResult,
    WebSearchResponse,
)
from planmytravel.core.config import Settings

logger = logging.getLogger(__name__)

_TAVILY_SEARCH_URL = "https://api.tavily.com/search"
_MAX_INLINE_WAIT = 10.0
_DEPTHS = {"basic", "advanced"}


def _backoff(attempt: int, *, base: float = 1.0, cap: float = 8.0) -> float:
    delay = min(cap, base * (2**attempt))
    return delay + random.uniform(0, min(1.0, delay / 2))


def _classify(status_code: int, message: str) -> WebErrorCategory:
    text = message.lower()
    if status_code in {401, 403}:
        return WebErrorCategory.AUTH
    if status_code == 429:
        if any(marker in text for marker in ("quota", "credit", "plan limit", "usage limit")):
            return WebErrorCategory.QUOTA
        return WebErrorCategory.RATE_LIMIT
    if status_code in {408, 504}:
        return WebErrorCategory.TIMEOUT
    if status_code >= 500:
        return WebErrorCategory.SERVER
    if 400 <= status_code < 500:
        return WebErrorCategory.BAD_REQUEST
    return WebErrorCategory.UNKNOWN


class TavilyProvider:
    """Tavily Search API client behind the shared web-research interface."""

    name = "tavily"

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
        api_key: str | None = None,
    ) -> None:
        self.settings = settings
        self._api_key = api_key or settings.tavily_api_key.get_secret_value()
        self._client = client or httpx.AsyncClient(timeout=settings.tavily_timeout)
        self._owns_client = client is None

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def health_check(self) -> bool:
        return bool(self._api_key)

    def validate_configuration(self) -> list[str]:
        return [] if self._api_key else ["TAVILY_API_KEY is missing"]

    async def search(
        self,
        *,
        query: str,
        max_results: int | None = None,
        search_depth: str | None = None,
    ) -> WebSearchResponse:
        if not self._api_key:
            raise WebResearchFailure(
                "The web research provider is not configured",
                provider=self.name,
                category=WebErrorCategory.AUTH,
            )

        depth = (search_depth or self.settings.tavily_search_depth or "basic").lower()
        if depth not in _DEPTHS:
            depth = "basic"
        limit = max_results or self.settings.tavily_max_results
        payload = {
            "api_key": self._api_key,
            "query": query,
            "search_depth": depth,
            "max_results": limit,
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
        }

        last_error: Exception | None = None
        for attempt in range(self.settings.tavily_max_retries + 1):
            try:
                response = await self._client.post(_TAVILY_SEARCH_URL, json=payload)
                if response.status_code >= 400:
                    self._raise_for_status(response)
                data = response.json()
                results = self._parse_results(data)
                return WebSearchResponse(
                    query=query,
                    provider=self.name,
                    results=results,
                    retrieved_at=datetime.now(UTC),
                )
            except WebResearchFailure as exc:
                last_error = exc
                if (
                    attempt < self.settings.tavily_max_retries
                    and exc.category in {WebErrorCategory.RATE_LIMIT, WebErrorCategory.SERVER}
                    and (exc.retry_after or 0) <= _MAX_INLINE_WAIT
                ):
                    await asyncio.sleep(exc.retry_after or _backoff(attempt))
                    continue
                raise
            except (TimeoutError, httpx.TimeoutException) as exc:
                last_error = exc
                if attempt < self.settings.tavily_max_retries:
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise WebResearchFailure(
                    "The web research provider timed out",
                    provider=self.name,
                    category=WebErrorCategory.TIMEOUT,
                ) from exc
            except (httpx.HTTPError, ValueError) as exc:
                last_error = exc
                if attempt < self.settings.tavily_max_retries:
                    await asyncio.sleep(_backoff(attempt))
                    continue
                raise WebResearchFailure(
                    "The web research provider returned an invalid response",
                    provider=self.name,
                    category=WebErrorCategory.NETWORK,
                ) from exc

        logger.warning("Tavily search exhausted retries: %s", type(last_error).__name__)
        raise WebResearchFailure(
            "The web research provider is unavailable",
            provider=self.name,
            category=WebErrorCategory.UNKNOWN,
        )

    def _raise_for_status(self, response: httpx.Response) -> None:
        message = self._error_message(response)
        headers = {str(key).lower(): value for key, value in response.headers.items()}
        retry_after = parse_duration(headers.get("retry-after"))
        if retry_after is None:
            retry_after = retry_after_from_message(message)
        raise WebResearchFailure(
            message,
            provider=self.name,
            category=_classify(response.status_code, message),
            retry_after=retry_after,
            status_code=response.status_code,
        )

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        try:
            body: Any = response.json()
        except ValueError:
            return response.text[:500] or f"HTTP {response.status_code}"
        if isinstance(body, dict):
            detail = body.get("detail") or body.get("error") or body.get("message")
            if isinstance(detail, dict):
                return str(detail.get("message") or detail)
            if detail:
                return str(detail)
        return str(body)[:500]

    @staticmethod
    def _parse_results(data: Any) -> list[WebResult]:
        raw_results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(raw_results, list):
            return []
        results: list[WebResult] = []
        seen: set[str] = set()
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url or url in seen:
                continue
            seen.add(url)
            title = str(item.get("title") or "").strip()
            content = item.get("content")
            score = item.get("score")
            results.append(
                WebResult(
                    title=title or url,
                    url=url,
                    content=str(content).strip() if content else None,
                    score=float(score) if isinstance(score, (int, float)) else None,
                    published_date=(
                        str(item.get("published_date")) if item.get("published_date") else None
                    ),
                )
            )
        return results


__all__ = ["TavilyProvider"]
