from __future__ import annotations

from planmytravel.ai.research.web.cache import SearchCache, cache_key
from planmytravel.ai.research.web.provider import WebResearchProvider
from planmytravel.ai.research.web.types import WebSearchResponse


class CachedWebResearchProvider:
    """Transparent cache around any web-research provider."""

    def __init__(
        self,
        provider: WebResearchProvider,
        cache: SearchCache,
        *,
        cache_scope: str = "admin",
    ) -> None:
        self.provider = provider
        self.cache = cache
        self.cache_scope = cache_scope
        self.hits = 0
        self.misses = 0

    @property
    def name(self) -> str:
        return self.provider.name

    async def search(
        self,
        *,
        query: str,
        max_results: int | None = None,
        search_depth: str | None = None,
    ) -> WebSearchResponse:
        key = cache_key(
            provider=self.provider.name,
            query=query,
            max_results=max_results or 0,
            search_depth=search_depth or "",
            cache_scope=self.cache_scope,
        )
        cached = self.cache.get(key)
        if cached is not None:
            self.hits += 1
            return cached
        self.misses += 1
        response = await self.provider.search(
            query=query,
            max_results=max_results,
            search_depth=search_depth,
        )
        self.cache.set(key, response)
        return response

    async def health_check(self) -> bool:
        return await self.provider.health_check()

    def validate_configuration(self) -> list[str]:
        return self.provider.validate_configuration()

    async def aclose(self) -> None:
        await self.provider.aclose()


__all__ = ["CachedWebResearchProvider"]
