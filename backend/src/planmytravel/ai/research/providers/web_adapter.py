"""Adapter wrapping any WebResearchProvider (e.g. Tavily) as a TravelDataProvider."""

from __future__ import annotations

from datetime import UTC, datetime

from planmytravel.ai.research.providers.contracts import (
    ProviderCategory,
    ProviderErrorCategory,
    ProviderFailure,
    ProviderItem,
    ProviderRequest,
    ProviderResult,
)
from planmytravel.ai.research.providers.reliability import (
    FreshnessState,
    ReliabilityState,
    evaluate_freshness,
)
from planmytravel.ai.research.web.provider import WebResearchProvider
from planmytravel.ai.research.web.types import WebErrorCategory, WebResearchFailure

_WEB_ERROR_MAP: dict[WebErrorCategory, ProviderErrorCategory] = {
    WebErrorCategory.AUTH: ProviderErrorCategory.AUTH,
    WebErrorCategory.QUOTA: ProviderErrorCategory.QUOTA,
    WebErrorCategory.RATE_LIMIT: ProviderErrorCategory.RATE_LIMIT,
    WebErrorCategory.TIMEOUT: ProviderErrorCategory.TIMEOUT,
    WebErrorCategory.NETWORK: ProviderErrorCategory.UNAVAILABLE,
    WebErrorCategory.SERVER: ProviderErrorCategory.UNAVAILABLE,
    WebErrorCategory.BAD_REQUEST: ProviderErrorCategory.INVALID_RESPONSE,
    WebErrorCategory.UNKNOWN: ProviderErrorCategory.UNKNOWN,
}


class WebSearchTravelProviderAdapter:
    """Exposes a ``WebResearchProvider`` (such as Tavily) via ``TravelDataProvider``."""

    supported_categories: frozenset[ProviderCategory] = frozenset(ProviderCategory)

    def __init__(
        self,
        web_provider: WebResearchProvider,
        *,
        search_depth: str | None = None,
        max_age_days: int = 30,
    ) -> None:
        self._web = web_provider
        self.provider_id = getattr(web_provider, "name", None) or "web"
        self._search_depth = search_depth
        self._max_age_days = max_age_days

    def is_configured(self) -> bool:
        return not self._web.validate_configuration()

    def validate_configuration(self) -> list[str]:
        return self._web.validate_configuration()

    async def fetch(self, request: ProviderRequest) -> ProviderResult:
        if request.category not in self.supported_categories:
            raise ProviderFailure(
                f"Unsupported category '{request.category.value}'",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.UNSUPPORTED_CATEGORY,
            )
        if not self.is_configured():
            issues = self.validate_configuration()
            raise ProviderFailure(
                "; ".join(issues) or f"{self.provider_id} is not configured",
                provider_id=self.provider_id,
                category=ProviderErrorCategory.NOT_CONFIGURED,
            )

        query = (request.query or "").strip() or f"{request.destination} {request.category.value}"
        try:
            response = await self._web.search(
                query=query,
                max_results=request.max_results,
                search_depth=self._search_depth,
            )
        except WebResearchFailure as exc:
            mapped = _WEB_ERROR_MAP.get(exc.category, ProviderErrorCategory.UNKNOWN)
            raise ProviderFailure(
                str(exc),
                provider_id=self.provider_id,
                category=mapped,
                retry_after=exc.retry_after,
                status_code=exc.status_code,
            ) from exc

        retrieved_at = response.retrieved_at or datetime.now(UTC)
        freshness = evaluate_freshness(
            retrieved_at,
            expires_at=None,
            max_age_days=self._max_age_days,
        )

        if response.is_empty:
            return ProviderResult(
                provider_id=self.provider_id,
                category=request.category,
                status="empty",
                items=[],
                retrieved_at=retrieved_at,
                expires_at=None,
                freshness=freshness,
                reliability=ReliabilityState.UNAVAILABLE,
                limitations=["No web search results matched the query."],
            )

        items = [
            ProviderItem(
                title=res.title,
                summary=res.content,
                data={
                    "snippet": res.content,
                    "score": res.score,
                    "published_date": res.published_date,
                },
                source_url=res.url,
                source_title=res.title,
                # Web search snippets are unverified/indicative until corroborated.
                reliability=ReliabilityState.ESTIMATED,
                freshness=(
                    freshness if res.published_date or retrieved_at else FreshnessState.UNKNOWN
                ),
                retrieved_at=retrieved_at,
                expires_at=None,
                score=res.score,
            )
            for res in response.results
        ]
        return ProviderResult(
            provider_id=self.provider_id,
            category=request.category,
            status="ok",
            items=items,
            source_url=items[0].source_url if items else None,
            source_title=items[0].source_title if items else None,
            retrieved_at=retrieved_at,
            expires_at=None,
            freshness=freshness,
            reliability=ReliabilityState.ESTIMATED,
            limitations=["Web search snippets require verification against primary sources."],
        )

    async def aclose(self) -> None:
        await self._web.aclose()


__all__ = ["WebSearchTravelProviderAdapter"]
