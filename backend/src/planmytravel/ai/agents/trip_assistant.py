from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from planmytravel.ai.llm.base import LLMProvider
from planmytravel.core.exceptions import AIProviderNotConfiguredError, AIResponseValidationError
from planmytravel.schemas.requirements import AssistantTurn, TripRequirements

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"
PROMPT_FILES: dict[str, str] = {
    "required": "trip_requirements.md",
    "optional": "trip_preferences.md",
}
MAX_HISTORY_MESSAGES = 20

InterpretPhase = Literal["required", "optional"]


@lru_cache
def load_prompt_template(phase: InterpretPhase = "required") -> str:
    return (PROMPT_DIR / PROMPT_FILES[phase]).read_text(encoding="utf-8")


class TripAssistantAgent:
    """Extracts trip requirements and composes the assistant's next reply."""

    def __init__(self, provider: LLMProvider | None) -> None:
        self.provider = provider

    async def interpret(
        self,
        *,
        requirements: TripRequirements,
        missing_fields: list[str],
        history: list[dict[str, str]],
        phase: InterpretPhase = "required",
    ) -> AssistantTurn:
        if self.provider is None:
            raise AIProviderNotConfiguredError()
        system_prompt = (
            load_prompt_template(phase)
            .replace("__CURRENT_DATE__", date.today().isoformat())
            .replace(
                "__CURRENT_REQUIREMENTS__",
                json.dumps(requirements.model_dump(mode="json"), ensure_ascii=False, indent=2),
            )
            .replace("__MISSING_FIELDS__", json.dumps(missing_fields))
        )
        trimmed_history = history[-MAX_HISTORY_MESSAGES:]
        completion = await self.provider.complete_json(
            system_prompt=system_prompt,
            messages=trimmed_history,
            schema=AssistantTurn.model_json_schema(),
            schema_name=(
                "trip_preferences_turn" if phase == "optional" else "trip_requirements_turn"
            ),
        )
        try:
            return AssistantTurn.model_validate(completion.data)
        except ValidationError as exc:
            raise AIResponseValidationError(
                "The AI provider returned an invalid requirements response"
            ) from exc
