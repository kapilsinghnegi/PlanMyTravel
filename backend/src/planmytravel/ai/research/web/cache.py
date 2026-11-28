"""Bounded in-process cache for repeated web searches."""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass

from planmytravel.ai.research.web.types import WebSearchResponse


def cache_key(
    *,
    provider: str,
    query: str,
    max_results: int,
    search_depth: str,
    cache_scope: str = "admin",
) -> str:
    normalized = " ".join(query.lower().split())
    return f"{cache_scope}|{provider}|{search_depth}|{max_results}|{normalized}"


@dataclass
class _Entry:
    response: WebSearchResponse
    expires_at: float


class SearchCache:
    """TTL cache with a hard entry cap and simple LRU eviction."""

    def __init__(self, *, ttl_seconds: int, max_entries: int) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._entries: OrderedDict[str, _Entry] = OrderedDict()

    def get(self, key: str) -> WebSearchResponse | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry.expires_at <= time.monotonic():
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return entry.response

    def set(self, key: str, response: WebSearchResponse) -> None:
        if self.ttl_seconds <= 0:
            return
        self._entries[key] = _Entry(
            response=response,
            expires_at=time.monotonic() + self.ttl_seconds,
        )
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)


__all__ = ["SearchCache", "cache_key"]
