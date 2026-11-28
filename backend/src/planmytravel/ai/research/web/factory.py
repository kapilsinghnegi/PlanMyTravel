"""Builds the configured web-search provider.

Provider selection is deliberately independent of the LLM router. Adding Exa
later means implementing :class:`WebResearchProvider` and registering it here;
the research executor only depends on the protocol.
"""

from __future__ import annotations

from collections.abc import Callable

from planmytravel.ai.research.web.provider import WebResearchProvider
from planmytravel.ai.research.web.tavily import TavilyProvider
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import ConfigurationError

SUPPORTED_WEB_PROVIDERS: tuple[str, ...] = ("tavily",)

_PROVIDERS: dict[str, Callable[..., WebResearchProvider]] = {
    "tavily": TavilyProvider,
}


def build_web_research_provider(
    settings: Settings,
    *,
    api_key: str | None = None,
) -> WebResearchProvider:
    name = settings.research_search_provider.strip().lower() or "tavily"
    builder = _PROVIDERS.get(name)
    if builder is None:
        supported = ", ".join(SUPPORTED_WEB_PROVIDERS)
        raise ConfigurationError(
            f"Unsupported research search provider '{name}'. Supported providers: {supported}."
        )
    if name == "tavily" and api_key is not None:
        return TavilyProvider(settings, api_key=api_key)
    return builder(settings)


__all__ = ["SUPPORTED_WEB_PROVIDERS", "build_web_research_provider"]
