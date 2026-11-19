from __future__ import annotations

from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from planmytravel.ai.research.web.cache import SearchCache, cache_key
from planmytravel.ai.research.web.cached import CachedWebResearchProvider
from planmytravel.ai.research.web.factory import build_web_research_provider
from planmytravel.ai.research.web.tavily import TavilyProvider
from planmytravel.ai.research.web.types import (
    WebErrorCategory,
    WebResearchFailure,
    WebResult,
    WebSearchResponse,
)
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import ConfigurationError


def make_settings(**overrides: Any) -> Settings:
    values = {
        "_env_file": None,
        "database_url": "sqlite+aiosqlite://",
        "direct_database_url": "sqlite+aiosqlite://",
        "tavily_api_key": SecretStr("tvly-test"),
        "tavily_max_retries": 0,
        "tavily_timeout": 5,
        "tavily_max_results": 3,
        "tavily_search_depth": "basic",
        "tavily_cache_ttl_seconds": 60,
    }
    values.update(overrides)
    return Settings(**values)


def make_client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_tavily_parses_results_and_sends_expected_request() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = request.read()
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Official tourism",
                        "url": "https://example.com/japan",
                        "content": "Travel information",
                        "score": 0.91,
                        "published_date": "2026-01-01",
                    },
                    {
                        "title": "Duplicate",
                        "url": "https://example.com/japan",
                        "content": "Duplicate result",
                    },
                ]
            },
        )

    client = make_client(handler)
    provider = TavilyProvider(make_settings(), client=client)

    response = await provider.search(query="Japan travel", max_results=3)

    assert response.provider == "tavily"
    assert response.query == "Japan travel"
    assert len(response.results) == 1
    assert response.results[0].title == "Official tourism"
    assert response.results[0].score == pytest.approx(0.91)
    assert b"Japan travel" in captured["json"]
    await client.aclose()


async def test_tavily_classifies_auth_failure() -> None:
    client = make_client(lambda request: httpx.Response(401, json={"detail": "invalid key"}))
    provider = TavilyProvider(make_settings(), client=client)

    with pytest.raises(WebResearchFailure) as info:
        await provider.search(query="Japan")

    assert info.value.category is WebErrorCategory.AUTH
    await client.aclose()


async def test_tavily_classifies_quota_and_retry_after() -> None:
    client = make_client(
        lambda request: httpx.Response(
            429,
            headers={"retry-after": "120"},
            json={"detail": "monthly quota exceeded"},
        )
    )
    provider = TavilyProvider(make_settings(), client=client)

    with pytest.raises(WebResearchFailure) as info:
        await provider.search(query="Japan")

    assert info.value.category is WebErrorCategory.QUOTA
    assert info.value.retry_after == 120
    await client.aclose()


async def test_tavily_retries_server_errors_then_succeeds() -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(503, json={"detail": "temporarily unavailable"})
        return httpx.Response(
            200,
            json={"results": [{"title": "Guide", "url": "https://example.com"}]},
        )

    client = make_client(handler)
    provider = TavilyProvider(make_settings(tavily_max_retries=1), client=client)

    response = await provider.search(query="Japan")

    assert calls["count"] == 2
    assert response.results[0].url == "https://example.com"
    await client.aclose()


async def test_tavily_requires_api_key() -> None:
    provider = TavilyProvider(make_settings(tavily_api_key=SecretStr("")))

    with pytest.raises(WebResearchFailure) as info:
        await provider.search(query="Japan")

    assert info.value.category is WebErrorCategory.AUTH
    await provider.aclose()


class CountingProvider:
    name = "counting"

    def __init__(self) -> None:
        self.calls = 0

    async def search(
        self,
        *,
        query: str,
        max_results: int | None = None,
        search_depth: str | None = None,
    ) -> WebSearchResponse:
        self.calls += 1
        return WebSearchResponse(
            query=query,
            provider=self.name,
            results=[WebResult(title="Guide", url=f"https://example.com/{self.calls}")],
        )

    async def health_check(self) -> bool:
        return True

    def validate_configuration(self) -> list[str]:
        return []

    async def aclose(self) -> None:
        return None


async def test_cache_avoids_repeated_provider_calls() -> None:
    inner = CountingProvider()
    cached = CachedWebResearchProvider(inner, SearchCache(ttl_seconds=60, max_entries=8))

    first = await cached.search(query="Japan travel")
    second = await cached.search(query="  japan   TRAVEL ")

    assert inner.calls == 1
    assert cached.hits == 1
    assert first.results[0].url == second.results[0].url


def test_cache_evicts_oldest_entry_when_full() -> None:
    cache = SearchCache(ttl_seconds=60, max_entries=2)
    response = WebSearchResponse(query="q", provider="tavily")

    cache.set("a", response)
    cache.set("b", response)
    cache.set("c", response)

    assert cache.get("a") is None
    assert cache.get("b") is response
    assert cache.get("c") is response


def test_cache_key_normalizes_whitespace_and_case() -> None:
    left = cache_key(
        provider="tavily", query=" Japan  Travel ", max_results=5, search_depth="basic"
    )
    right = cache_key(provider="tavily", query="japan travel", max_results=5, search_depth="basic")
    assert left == right


def test_factory_builds_the_configured_provider() -> None:
    provider = build_web_research_provider(make_settings())
    assert isinstance(provider, TavilyProvider)
    assert provider.name == "tavily"


def test_factory_rejects_unsupported_providers_with_a_clear_error() -> None:
    with pytest.raises(ConfigurationError, match="Unsupported research search provider"):
        build_web_research_provider(make_settings(research_search_provider="exa"))
