from __future__ import annotations

from functools import lru_cache
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"


@lru_cache
def load_research_prompt(name: str) -> str:
    return (PROMPT_DIR / name).read_text(encoding="utf-8")


__all__ = ["PROMPT_DIR", "load_research_prompt"]
