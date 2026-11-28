"""Structured AI itinerary editing agent returning validated change proposals."""

from __future__ import annotations

import json
import uuid
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from planmytravel.ai.llm.base import LLMProvider
from planmytravel.core.exceptions import AIProviderNotConfiguredError, AIResponseValidationError
from planmytravel.models.itinerary import ActivityType, EditOperationType
from planmytravel.planning.editor import WorkingItinerary
from planmytravel.schemas.itinerary import EditOperationSchema

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "itinerary_edit.md"


class _AIOperationDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    operation_type: EditOperationType
    day_number: int | None = None
    target_day_number: int | None = None
    activity_id: uuid.UUID | None = None
    ordered_activity_ids: list[uuid.UUID] | None = None
    target_order_index: int | None = None
    title: str | None = None
    description: str | None = None
    activity_type: ActivityType | None = None
    start_time: str | None = None
    end_time: str | None = None
    duration_minutes: int | None = None
    location_name: str | None = None
    location_address: str | None = None
    cost_amount: float | None = None
    currency: str | None = None
    source_evidence_ids: list[str] | None = None
    is_must_visit: bool | None = None
    day_title: str | None = None
    day_description: str | None = None
    day_notes: str | None = None
    itinerary_title: str | None = None
    itinerary_description: str | None = None
    reason: str | None = None


class _AIProposalDraft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    explanation: str = Field(min_length=1, max_length=1200)
    operations: list[_AIOperationDraft] = Field(min_length=1, max_length=15)


@lru_cache
def _load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def _compact_dict(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if v is not None and v != [] and v is not False}


def _serialize_itinerary_context(snap: WorkingItinerary) -> dict[str, Any]:
    return {
        "version": snap.version_number,
        "title": snap.title,
        "currency": snap.currency,
        "total_cost": snap.total_cost,
        "days": [
            {
                "day_number": d.day_number,
                "date": d.date.isoformat() if d.date else None,
                "title": d.title,
                "activities": [
                    _compact_dict(
                        {
                            "activity_id": str(a.id),
                            "order_index": a.order_index,
                            "title": a.title,
                            "activity_type": a.activity_type.value,
                            "start_time": a.start_time,
                            "end_time": a.end_time,
                            "duration_minutes": a.duration_minutes,
                            "location_name": a.location_name,
                            "cost_amount": a.cost_amount,
                            "currency": a.currency if a.currency != snap.currency else None,
                            "is_custom": a.is_custom,
                            "is_must_visit": a.is_must_visit,
                            "manually_edited_fields": a.manually_edited_fields,
                        }
                    )
                    for a in d.activities
                ],
            }
            for d in snap.days
        ],
    }


def _summarize_research(research_data: dict[str, Any] | None) -> dict[str, Any]:
    if not research_data:
        return {}
    return _compact_dict(
        {
            "attractions": [
                _compact_dict(
                    {
                        "name": item.get("name"),
                        "category": item.get("category"),
                        "location": item.get("location"),
                        "price": item.get("price_amount"),
                        "source_ids": (item.get("source_ids") or [])[:1],
                    }
                )
                for item in (research_data.get("attractions") or [])[:6]
            ],
            "restaurants": [
                _compact_dict(
                    {
                        "name": item.get("name"),
                        "cuisine": item.get("cuisine"),
                        "area": item.get("area"),
                        "price_note": item.get("price_note"),
                        "source_ids": (item.get("source_ids") or [])[:1],
                    }
                )
                for item in (research_data.get("restaurants") or [])[:5]
            ],
            "day_trips": [
                _compact_dict(
                    {
                        "name": item.get("name"),
                        "region": item.get("region"),
                        "source_ids": (item.get("source_ids") or [])[:1],
                    }
                )
                for item in (research_data.get("day_trips") or [])[:3]
            ],
            "hotels": [
                _compact_dict(
                    {
                        "name": item.get("name"),
                        "area": item.get("area"),
                        "price_per_night": item.get("price_per_night"),
                    }
                )
                for item in ((research_data.get("accommodation") or {}).get("hotels") or [])[:3]
            ],
        }
    )


def _summarize_requirements(requirements: dict[str, Any] | None) -> dict[str, Any]:
    if not requirements:
        return {}
    keys = (
        "destination",
        "duration_days",
        "travellers",
        "budget",
        "travel_style",
        "interests",
        "accommodation_preference",
        "special_requirements",
    )
    return _compact_dict({k: requirements.get(k) for k in keys})


class ItineraryEditorAgent:
    """Translates conversational itinerary change requests into structured EditOperationSchemas."""

    def __init__(self, provider: LLMProvider | None) -> None:
        self.provider = provider

    async def propose(
        self,
        *,
        snapshot: WorkingItinerary,
        requirements: dict[str, Any],
        research_data: dict[str, Any] | None,
        user_request: str,
        history: list[dict[str, str]] | None = None,
        revision_feedback: str | None = None,
        previous_explanation: str | None = None,
    ) -> tuple[str, list[EditOperationSchema]]:
        if self.provider is None:
            raise AIProviderNotConfiguredError()

        system_prompt = (
            _load_prompt()
            .replace("__CURRENT_DATE__", date.today().isoformat())
            .replace("__CURRENCY__", snapshot.currency or "USD")
            .replace(
                "__TRIP_REQUIREMENTS__",
                json.dumps(
                    _summarize_requirements(requirements),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            )
            .replace(
                "__RESEARCH_OPTIONS__",
                json.dumps(
                    _summarize_research(research_data),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            )
            .replace(
                "__CURRENT_ITINERARY__",
                json.dumps(
                    _serialize_itinerary_context(snapshot),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            )
        )

        messages: list[dict[str, str]] = []
        if history:
            for msg in history[-4:]:
                messages.append(
                    {
                        "role": msg.get("role", "user"),
                        "content": str(msg.get("content", ""))[:300],
                    }
                )

        prompt_content = user_request.strip()
        if revision_feedback:
            prompt_content = (
                f"Original request: {prompt_content}\n"
                f"Previous proposal summary: {previous_explanation or ''}\n"
                f"Traveler feedback to revise the proposal: {revision_feedback.strip()}"
            )
        if not messages or messages[-1].get("content") != prompt_content:
            messages.append({"role": "user", "content": prompt_content})

        completion = await self.provider.complete_json(
            system_prompt=system_prompt,
            messages=messages,
            schema=_AIProposalDraft.model_json_schema(),
            schema_name="itinerary_edit_proposal",
            max_completion_tokens=1200,
        )
        try:
            draft = _AIProposalDraft.model_validate(completion.data)
        except ValidationError as exc:
            raise AIResponseValidationError(
                "The AI assistant returned an invalid itinerary edit proposal"
            ) from exc

        ops = [EditOperationSchema(**op.model_dump(exclude_none=True)) for op in draft.operations]
        return draft.explanation.strip(), ops


__all__ = ["ItineraryEditorAgent"]
