from __future__ import annotations

from typing import Protocol, runtime_checkable

from planmytravel.ai.research.web.types import WebSearchResponse


@runtime_checkable
class WebResearchProvider(Protocol):
    """Independent web search provider (Tavily today, Exa-compatible later)."""

    name: str

    async def search(
        self,
        *,
        query: str,
        max_results: int | None = None,
        search_depth: str | None = None,
    ) -> WebSearchResponse: ...

    async def health_check(self) -> bool: ...

    def validate_configuration(self) -> list[str]: ...

    async def aclose(self) -> None: ...


__all__ = ["WebResearchProvider"]
