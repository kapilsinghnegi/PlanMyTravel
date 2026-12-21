"""LangGraph node implementations coordinating existing domain services."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from langchain_core.runnables import RunnableConfig

from planmytravel.ai.graph.classifier import (
    classify_and_extract_turn,
    deterministic_classify_and_extract,
)
from planmytravel.ai.graph.state import (
    AssistantIntent,
    GraphRuntimeContext,
    TripGraphState,
)
from planmytravel.core.exceptions import (
    AIProviderNotConfiguredError,
    AIResponseValidationError,
    AppError,
    InvalidStateTransitionError,
    LLMProviderError,
)
from planmytravel.models.trip import TripStatus
from planmytravel.planning.evidence import (
    assign_citation_numbers,
    deduplicate_canonical_sources,
    sanitize_message_citations,
    validate_evidence_refs,
)
from planmytravel.schemas.evidence import (
    EvidenceClaimType,
    EvidenceCoverageStatus,
    EvidenceRef,
    EvidenceSource,
)
from planmytravel.schemas.requirements import RequirementUpdate, TripRequirements
from planmytravel.schemas.research import (
    AttractionSelectionUpdateRequest,
    AttractionUserState,
    ResearchContent,
)
from planmytravel.services import requirements as req_service
from planmytravel.services.itinerary_service import ItineraryService
from planmytravel.services.research_freshness import compute_outdated_categories
from planmytravel.services.research_service import ResearchService

logger = logging.getLogger(__name__)

_CATEGORY_LABELS: dict[str, str] = {
    "insights": "destination insights",
    "attractions": "attractions",
    "accommodation": "accommodation",
    "transportation": "transportation",
    "flights": "flights",
    "trains": "trains",
    "transfers": "transfers",
    "practical_info": "practical info",
    "pricing": "budget estimate",
    "images": "destination photos",
}

_FIELD_HUMAN_NAMES: dict[str, str] = {
    "destination": "destination",
    "duration_days": "duration",
    "duration_nights": "nights",
    "travel_dates": "travel dates",
    "departure_location": "departure location",
    "travellers": "travellers",
    "rooms": "rooms",
    "budget": "trip budget",
    "interests": "interests",
    "travel_style": "travel pace/style",
    "accommodation_preference": "accommodation preference",
    "special_requirements": "special requirements",
}


def _runtime(config: RunnableConfig) -> GraphRuntimeContext:
    runtime = (config.get("configurable") or {}).get("runtime")
    if not isinstance(runtime, GraphRuntimeContext):
        raise RuntimeError("GraphRuntimeContext missing from configurable['runtime']")
    return runtime


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _has_real_provider(runtime: GraphRuntimeContext) -> bool:
    return getattr(runtime.agent, "provider", None) is not None


async def load_context_node(
    state: TripGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    runtime = _runtime(config)
    trip = runtime.trip
    current = TripRequirements.model_validate(trip.requirements or {})
    missing = req_service.missing_required_fields(current)
    return {
        "trip_id": str(trip.id),
        "trip_status": trip.status.value,
        "requirements": current.model_dump(mode="json"),
        "missing_required_fields": missing,
        "has_active_research": runtime.active_research is not None,
        "has_active_itinerary": runtime.active_itinerary is not None,
        "previous_assistant_message": runtime.previous_assistant,
        "extracted_patch": {},
        "target_research_category": None,
        "attraction_name": None,
        "attraction_state": None,
        "clarification_question": None,
        "draft_reply": "",
        "action_kind": "pending",
        "operation_result": {},
        "next_question": None,
        "suggested_replies": [],
        "final_response": "",
        "ai_notice": None,
        "error": None,
    }


async def classify_intent_node(
    state: TripGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    runtime = _runtime(config)
    trip = runtime.trip
    current = TripRequirements.model_validate(state.get("requirements") or {})
    missing = list(state.get("missing_required_fields") or [])
    user_text = state.get("user_message", "")
    history = list(state.get("history") or [])
    has_research = bool(state.get("has_active_research"))
    has_itinerary = bool(state.get("has_active_itinerary"))
    pending_conf = state.get("pending_confirmation")

    # Resolve pending confirmation from a prior checkpointed turn
    if pending_conf and pending_conf.get("kind") == "confirm_research":
        if req_service.is_explicit_confirmation(user_text) or req_service.is_start_research(
            user_text
        ):
            return {
                "intent": AssistantIntent.RESEARCH_REQUEST.value,
                "target_research_category": pending_conf.get("category") or "full",
                "pending_confirmation": None,
                "draft_reply": "Confirmed — starting research now.",
            }
        if req_service.is_rejection(user_text):
            return {
                "intent": AssistantIntent.GENERAL_CONVERSATION.value,
                "pending_confirmation": None,
                "draft_reply": (
                    "No problem — I haven't started research yet. "
                    "Let me know what you'd like to adjust first."
                ),
            }

    # Preserve exact deterministic confirmation / collection semantics
    if trip.status == TripStatus.AWAITING_CONFIRMATION:
        if req_service.is_start_research(user_text):
            return {
                "intent": AssistantIntent.RESEARCH_REQUEST.value,
                "target_research_category": "full",
                "draft_reply": req_service.build_research_ready_message(),
            }
        if req_service.is_explicit_confirmation(user_text):
            return {
                "intent": AssistantIntent.GENERAL_CONVERSATION.value,
                "operation_result": {"lifecycle_transition": "confirm_to_optional"},
                "draft_reply": req_service.build_optional_invitation_message(),
            }
        if req_service.is_rejection(user_text):
            return {
                "intent": AssistantIntent.CLARIFICATION_NEEDED.value,
                "draft_reply": req_service.build_change_prompt(),
            }
        if req_service.is_acknowledgement(user_text):
            return {
                "intent": AssistantIntent.GENERAL_CONVERSATION.value,
                "operation_result": {"ack_phase": "awaiting_confirmation"},
                "draft_reply": req_service.build_awaiting_ack_message(),
            }

    if trip.status == TripStatus.COLLECTING_OPTIONAL:
        if req_service.is_start_research(user_text):
            return {
                "intent": AssistantIntent.RESEARCH_REQUEST.value,
                "target_research_category": "full",
                "draft_reply": req_service.build_research_ready_message(),
            }
        if req_service.is_skip_preferences(user_text):
            return {
                "intent": AssistantIntent.GENERAL_CONVERSATION.value,
                "operation_result": {"lifecycle_transition": "skip_optional"},
                "draft_reply": req_service.build_skipped_preferences_message(),
            }
        if req_service.is_acknowledgement(user_text):
            return {
                "intent": AssistantIntent.GENERAL_CONVERSATION.value,
                "operation_result": {"ack_phase": "collecting_optional"},
                "draft_reply": req_service.build_optional_ack_message(),
            }
        if req_service.is_no_special_requirements(user_text):
            if current.special_requirements == []:
                return {
                    "intent": AssistantIntent.GENERAL_CONVERSATION.value,
                    "operation_result": {"ack_phase": "collecting_optional"},
                    "draft_reply": req_service.build_optional_ack_message(),
                }
            return {
                "intent": AssistantIntent.PREFERENCE_UPDATE.value,
                "extracted_patch": {"special_requirements": []},
                "draft_reply": "Noted — no special requirements.",
            }

    if trip.status in {TripStatus.CONFIRMED, TripStatus.READY_FOR_RESEARCH}:
        if req_service.is_start_research(user_text):
            if has_research:
                return {
                    "intent": AssistantIntent.RESEARCH_REQUEST.value,
                    "target_research_category": "full",
                    "draft_reply": "Starting a full research refresh.",
                }
            return {
                "intent": AssistantIntent.GENERAL_CONVERSATION.value,
                "operation_result": {"ack_phase": "ready"},
                "draft_reply": req_service.build_ready_state_message(),
            }
        if req_service.is_skip_preferences(user_text):
            return {
                "intent": AssistantIntent.GENERAL_CONVERSATION.value,
                "operation_result": {"ack_phase": "ready"},
                "draft_reply": req_service.build_ready_state_message(),
            }
        if req_service.is_acknowledgement(user_text):
            return {
                "intent": AssistantIntent.GENERAL_CONVERSATION.value,
                "operation_result": {"ack_phase": "ready_ack"},
                "draft_reply": req_service.build_ready_ack_message(),
            }
        if req_service.is_no_special_requirements(user_text):
            if current.special_requirements == []:
                return {
                    "intent": AssistantIntent.GENERAL_CONVERSATION.value,
                    "operation_result": {"ack_phase": "ready_ack"},
                    "draft_reply": req_service.build_ready_ack_message(),
                }
            return {
                "intent": AssistantIntent.PREFERENCE_UPDATE.value,
                "extracted_patch": {"special_requirements": []},
                "draft_reply": "Noted — no special requirements.",
            }

    # Use TripAssistantAgent for FakeAgent compatibility & structured initial collection
    if trip.status == TripStatus.COLLECTING or not _has_real_provider(runtime):
        phase = (
            "optional"
            if trip.status
            in {
                TripStatus.COLLECTING_OPTIONAL,
                TripStatus.CONFIRMED,
                TripStatus.READY_FOR_RESEARCH,
            }
            else "required"
        )
        det = deterministic_classify_and_extract(
            user_text,
            current=current,
            has_active_research=has_research,
            has_active_itinerary=has_itinerary,
        )
        # Direct operational actions (without needing collection/FakeAgent interpret)
        if not _has_real_provider(runtime) and det.intent in {
            AssistantIntent.RESEARCH_REQUEST,
            AssistantIntent.ATTRACTION_SELECTION,
            AssistantIntent.ITINERARY_MODIFICATION,
            AssistantIntent.BUDGET_QUESTION,
            AssistantIntent.UNSUPPORTED,
            AssistantIntent.CLARIFICATION_NEEDED,
        }:
            return {
                "intent": det.intent.value,
                "extracted_patch": det.requirements_patch.model_dump(
                    mode="json", exclude_none=True
                ),
                "target_research_category": det.target_research_category,
                "attraction_name": det.attraction_name,
                "attraction_state": det.attraction_state,
                "clarification_question": det.clarification_question,
                "draft_reply": det.reply,
            }

        notice: dict[str, str] | None = None
        turn = None
        try:
            turn = await runtime.agent.interpret(
                requirements=current,
                missing_fields=missing,
                history=history,
                phase=phase,
            )
        except AIProviderNotConfiguredError as exc:
            notice = {"code": exc.code, "message": exc.message}
        except LLMProviderError as exc:
            notice = {
                "code": getattr(exc, "public_code", "ai_provider_unavailable"),
                "message": getattr(
                    exc,
                    "public_message",
                    "The AI assistant is temporarily unavailable. Please try again shortly.",
                ),
            }
        except AIResponseValidationError:
            notice = {
                "code": "ai_response_failed",
                "message": "The AI assistant returned an unexpected response. Please try again.",
            }

        turn_patch = (
            turn.requirements.model_dump(mode="json", exclude_none=True) if turn is not None else {}
        )
        if not turn_patch and det.requirements_patch:
            turn_patch = det.requirements_patch.model_dump(mode="json", exclude_none=True)

        if turn_patch:
            intent_val = (
                AssistantIntent.BUDGET_OR_STAY_UPDATE.value
                if ("budget" in turn_patch or "accommodation_preference" in turn_patch)
                else AssistantIntent.PREFERENCE_UPDATE.value
            )
        elif det.intent != AssistantIntent.GENERAL_CONVERSATION:
            intent_val = det.intent.value
        else:
            intent_val = AssistantIntent.GENERAL_CONVERSATION.value

        return {
            "intent": intent_val,
            "extracted_patch": turn_patch,
            "target_research_category": det.target_research_category,
            "attraction_name": det.attraction_name,
            "attraction_state": det.attraction_state,
            "clarification_question": det.clarification_question,
            "draft_reply": (turn.reply if turn is not None else det.reply),
            "operation_result": {
                "question_field": turn.question_field if turn is not None else None,
                "had_llm_turn": turn is not None,
            },
            "ai_notice": notice,
        }

    # Full LangGraph LLM classification + preference extraction
    provider = getattr(runtime.agent, "provider", None)
    analysis, notice = await classify_and_extract_turn(
        provider=provider,
        user_text=user_text,
        requirements=current,
        missing_fields=missing,
        trip_status=trip.status.value,
        history=history,
        has_active_research=has_research,
        has_active_itinerary=has_itinerary,
    )
    patch_dict = analysis.requirements_patch.model_dump(mode="json", exclude_none=True)
    return {
        "intent": analysis.intent.value,
        "extracted_patch": patch_dict,
        "target_research_category": analysis.target_research_category,
        "attraction_name": analysis.attraction_name,
        "attraction_state": analysis.attraction_state,
        "clarification_question": analysis.clarification_question,
        "draft_reply": analysis.reply,
        "ai_notice": notice,
    }


def route_after_classification(state: TripGraphState) -> str:
    intent = state.get("intent") or AssistantIntent.GENERAL_CONVERSATION.value
    patch = state.get("extracted_patch") or {}
    if intent in {
        AssistantIntent.PREFERENCE_UPDATE.value,
        AssistantIntent.BUDGET_OR_STAY_UPDATE.value,
    } or (patch and intent == AssistantIntent.GENERAL_CONVERSATION.value):
        return "apply_preferences"
    if intent == AssistantIntent.RESEARCH_REQUEST.value:
        return "execute_research"
    if intent == AssistantIntent.ATTRACTION_SELECTION.value:
        return "execute_attraction"
    if intent in {
        AssistantIntent.ITINERARY_GENERATION.value,
        AssistantIntent.ITINERARY_MODIFICATION.value,
    }:
        return "execute_itinerary"
    return "answer_or_clarify"


async def apply_preferences_node(
    state: TripGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    runtime = _runtime(config)
    trip = runtime.trip
    user_text = state.get("user_message", "")
    current = TripRequirements.model_validate(trip.requirements or {})
    raw_patch = state.get("extracted_patch") or {}

    try:
        req_update = RequirementUpdate.model_validate(raw_patch)
        updates = req_service.normalize_update(req_update)
    except Exception as exc:
        logger.warning("Failed to validate extracted preference patch: %s", exc)
        return {
            "action_kind": "error",
            "error": (
                "Could not validate those preference details. "
                "Please rephrase what you'd like to update."
            ),
            "operation_result": {"persisted": False},
        }

    updates = req_service.apply_explicit_none_intents(user_text, updates)
    merged = req_service.merge_requirements(current, updates) if updates else current
    changed = req_service.diff_requirements(current, merged)

    if not changed:
        if trip.status == TripStatus.COLLECTING:
            remaining = req_service.missing_required_fields(current)
            if remaining:
                expected = remaining[0]
                return {
                    "action_kind": "collection_question",
                    "next_question": req_service.next_question_for(expected).model_dump(
                        mode="json"
                    ),
                    "operation_result": {"persisted": False, "changed_fields": []},
                }
        return {
            "action_kind": "clarification",
            "operation_result": {"persisted": False, "changed_fields": []},
        }

    trip.requirements = merged.model_dump(mode="json")
    essential_changed = req_service.essential_fields_changed(current, merged)
    remaining = req_service.missing_required_fields(merged)

    next_question_dict: dict[str, Any] | None = None
    if remaining:
        trip.status = TripStatus.COLLECTING
        if essential_changed:
            trip.confirmed_at = None
        next_question_dict = req_service.next_question_for(remaining[0]).model_dump(mode="json")
    elif essential_changed:
        trip.confirmed_at = None
        trip.status = TripStatus.AWAITING_CONFIRMATION
    elif trip.status == TripStatus.AWAITING_CONFIRMATION:
        trip.confirmed_at = None
    elif trip.status in {TripStatus.CONFIRMED, TripStatus.READY_FOR_RESEARCH}:
        trip.status = TripStatus.READY_FOR_RESEARCH
        if trip.confirmed_at is None:
            trip.confirmed_at = _utcnow()

    outdated: dict[str, str] = {}
    if runtime.active_research is not None:
        raw_content = getattr(runtime.active_research, "result", None) or {}
        outdated = compute_outdated_categories(
            merged,
            result_snapshot=runtime.active_research.requirements_snapshot or None,
            category_snapshots=raw_content.get("category_snapshots")
            if isinstance(raw_content, dict)
            else None,
        )

    await runtime.session.flush()
    prev_op = dict(state.get("operation_result") or {})

    return {
        "trip_status": trip.status.value,
        "requirements": merged.model_dump(mode="json"),
        "missing_required_fields": remaining,
        "next_question": next_question_dict,
        "action_kind": "preference_saved",
        "operation_result": {
            "persisted": True,
            "changed_fields": sorted(changed.keys()),
            "changed_values": changed,
            "essential_changed": essential_changed,
            "outdated_categories": outdated,
            "had_llm_turn": bool(prev_op.get("had_llm_turn")),
            "question_field": prev_op.get("question_field"),
        },
    }


async def execute_research_node(
    state: TripGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    runtime = _runtime(config)
    trip = runtime.trip
    current = TripRequirements.model_validate(trip.requirements or {})
    missing = req_service.missing_required_fields(current)

    if missing:
        first_missing = missing[0]
        trip.status = TripStatus.COLLECTING
        return {
            "trip_status": trip.status.value,
            "action_kind": "collection_question",
            "next_question": req_service.next_question_for(first_missing).model_dump(mode="json"),
            "operation_result": {
                "started": False,
                "reason": "missing_required_fields",
                "first_missing": first_missing,
            },
        }

    # Require explicit confirmation before first research when awaiting confirmation
    user_text = state.get("user_message", "")
    if (
        trip.status == TripStatus.AWAITING_CONFIRMATION
        and not req_service.is_start_research(user_text)
        and not req_service.is_explicit_confirmation(user_text)
    ):
        cat = state.get("target_research_category") or "full"
        return {
            "action_kind": "confirmation_required",
            "pending_confirmation": {"kind": "confirm_research", "category": cat},
            "operation_result": {"started": False, "requires_confirmation": True, "category": cat},
        }

    if trip.status != TripStatus.READY_FOR_RESEARCH:
        trip.status = TripStatus.READY_FOR_RESEARCH
    if trip.confirmed_at is None:
        trip.confirmed_at = _utcnow()
    await runtime.session.flush()

    target_cat = (state.get("target_research_category") or "full").strip().lower()
    research_service = ResearchService(runtime.session, runtime.settings)
    try:
        if runtime.active_research is not None and target_cat != "full":
            job = await research_service.retry_category(
                trip.id,
                runtime.identity,
                category=target_cat,
            )
            kind = "research_category_retried"
        else:
            job = await research_service.start(trip.id, runtime.identity)
            kind = "research_started"
        return {
            "trip_status": TripStatus.READY_FOR_RESEARCH.value,
            "action_kind": kind,
            "pending_confirmation": None,
            "operation_result": {
                "started": True,
                "job_id": str(job.id),
                "job_status": job.status.value if hasattr(job.status, "value") else str(job.status),
                "category": target_cat,
            },
        }
    except AppError as exc:
        return {
            "action_kind": "error",
            "error": exc.message,
            "operation_result": {"started": False, "category": target_cat},
        }


async def execute_attraction_node(
    state: TripGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    runtime = _runtime(config)
    if runtime.active_research is None:
        return {
            "action_kind": "clarification",
            "operation_result": {"updated": False, "reason": "no_research"},
        }

    try:
        content = ResearchContent.model_validate(runtime.active_research.result)
    except Exception:
        content = None

    if content is None or not content.attractions:
        return {
            "action_kind": "clarification",
            "operation_result": {"updated": False, "reason": "no_attractions"},
        }

    query_text = (state.get("attraction_name") or state.get("user_message") or "").lower()
    matches = [
        item
        for item in content.attractions
        if item.name.lower() in query_text
        or any(
            len(word) >= 4 and word in query_text
            for word in re.findall(r"[a-z0-9]+", item.name.lower())
        )
    ]

    if len(matches) != 1:
        sample_names = [a.name for a in content.attractions[:4]]
        return {
            "action_kind": "clarification",
            "operation_result": {
                "updated": False,
                "reason": "ambiguous_attraction",
                "candidates": sample_names,
            },
        }

    target = matches[0]
    raw_state = state.get("attraction_state") or "selected"
    try:
        next_state = AttractionUserState(raw_state)
    except ValueError:
        next_state = AttractionUserState.SELECTED

    research_service = ResearchService(runtime.session, runtime.settings)
    try:
        await research_service.update_attraction_selection(
            runtime.trip.id,
            runtime.identity,
            AttractionSelectionUpdateRequest(
                attraction_id=target.id or target.name,
                name=target.name,
                category=target.category,
                state=next_state,
            ),
        )
        return {
            "action_kind": "attraction_updated",
            "operation_result": {
                "updated": True,
                "attraction_name": target.name,
                "state": next_state.value,
            },
        }
    except AppError as exc:
        return {
            "action_kind": "error",
            "error": exc.message,
            "operation_result": {"updated": False},
        }


async def execute_itinerary_node(
    state: TripGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    runtime = _runtime(config)
    itinerary_service = ItineraryService(
        runtime.session,
        runtime.settings,
        editor_agent=runtime.editor_agent,
    )
    if state.get("intent") == AssistantIntent.ITINERARY_GENERATION.value:
        try:
            job = await itinerary_service.start_generation_job(runtime.trip.id, runtime.identity)
            job_status = job.status.value if hasattr(job.status, "value") else str(job.status)
            return {
                "action_kind": "itinerary_generation_started",
                "operation_result": {
                    "job_started": True,
                    "job_id": str(job.id),
                    "job_status": job_status,
                },
            }
        except AppError as exc:
            return {
                "action_kind": "clarification",
                "clarification_question": exc.message,
                "operation_result": {"job_started": False, "reason": exc.code},
            }

    if runtime.active_itinerary is None:
        return {
            "action_kind": "clarification",
            "operation_result": {"proposal_created": False, "reason": "no_itinerary"},
        }

    history_payload = list(state.get("history") or [])[-8:]
    try:
        proposal = await itinerary_service.create_ai_proposal(
            runtime.trip.id,
            runtime.identity,
            prompt=state.get("user_message", ""),
            history=history_payload,
        )
        runtime.active_proposal = proposal
        return {
            "action_kind": "itinerary_proposal_created",
            "operation_result": {
                "proposal_created": True,
                "proposal_id": str(proposal.id),
                "explanation": proposal.explanation,
                "affected_days": proposal.affected_days,
                "manual_conflicts": len(proposal.manual_conflicts),
            },
        }
    except InvalidStateTransitionError as exc:
        return {
            "action_kind": "error",
            "error": exc.message,
            "operation_result": {"proposal_created": False},
        }
    except AIProviderNotConfiguredError as exc:
        return {
            "action_kind": "error",
            "ai_notice": {"code": exc.code, "message": exc.message},
            "error": "I couldn't prepare itinerary edits because no AI provider key is configured.",
            "operation_result": {"proposal_created": False},
        }
    except (LLMProviderError, AIResponseValidationError) as exc:
        default_code = (
            exc.code
            if isinstance(exc, LLMProviderError) and exc.code.startswith("user_")
            else "ai_provider_unavailable"
        )
        default_msg = (
            exc.message
            if isinstance(exc, LLMProviderError) and exc.code.startswith("user_")
            else "The AI assistant had trouble preparing that itinerary edit. Please try again."
        )
        return {
            "action_kind": "error",
            "ai_notice": {
                "code": getattr(exc, "public_code", default_code),
                "message": getattr(exc, "public_message", default_msg),
            },
            "error": (
                default_msg
                if default_code.startswith("user_")
                else "I couldn't prepare a valid schedule change for that request — "
                "try specifying which day or activity you'd like adjusted."
            ),
            "operation_result": {"proposal_created": False},
        }
    except AppError as exc:
        return {
            "action_kind": "error",
            "error": f"Could not prepare itinerary changes: {exc.message}",
            "operation_result": {"proposal_created": False},
        }


async def answer_or_clarify_node(
    state: TripGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    runtime = _runtime(config)
    trip = runtime.trip
    current = TripRequirements.model_validate(trip.requirements or {})
    missing = req_service.missing_required_fields(current)
    intent = state.get("intent") or AssistantIntent.GENERAL_CONVERSATION.value
    op = dict(state.get("operation_result") or {})

    # Handle explicit lifecycle transitions resolved in classify_intent
    transition = op.get("lifecycle_transition")
    if transition == "confirm_to_optional":
        if req_service.is_complete(current):
            trip.status = TripStatus.COLLECTING_OPTIONAL
            trip.confirmed_at = _utcnow()
            await runtime.session.flush()
            return {
                "trip_status": trip.status.value,
                "action_kind": "answered",
                "operation_result": {"confirmed": True},
            }
        expected = missing[0]
        trip.status = TripStatus.COLLECTING
        return {
            "trip_status": trip.status.value,
            "action_kind": "collection_question",
            "next_question": req_service.next_question_for(expected).model_dump(mode="json"),
            "operation_result": {"first_missing": expected},
        }

    if transition == "skip_optional":
        trip.status = TripStatus.READY_FOR_RESEARCH
        trip.confirmed_at = trip.confirmed_at or _utcnow()
        await runtime.session.flush()
        return {
            "trip_status": trip.status.value,
            "action_kind": "answered",
            "operation_result": {"ready": True},
        }

    if intent == AssistantIntent.BUDGET_QUESTION.value:
        budget_info: dict[str, Any] = {}
        if current.budget and current.budget.amount is not None:
            budget_info["stated_amount"] = current.budget.amount
            budget_info["currency"] = current.budget.currency or "USD"
            budget_info["basis"] = current.budget.basis.value if current.budget.basis else "total"
        elif current.budget and current.budget.preference is not None:
            budget_info["preference"] = current.budget.preference.value
            if current.budget.currency:
                budget_info["currency"] = current.budget.currency
            if current.budget.basis:
                budget_info["basis"] = current.budget.basis.value
        raw_research_result = getattr(runtime.active_research, "result", None)
        if isinstance(raw_research_result, dict):
            res_budget = raw_research_result.get("budget")
            if isinstance(res_budget, dict):
                budget_info["research_total"] = res_budget.get("total_estimate")
                budget_info["research_per_person"] = res_budget.get("per_person_estimate")
                budget_info["research_currency"] = res_budget.get("currency")
                budget_info["accommodation_estimate"] = res_budget.get("accommodation_estimate")
                budget_info["remaining_budget"] = res_budget.get("remaining_budget")
                budget_info["shortfall_amount"] = res_budget.get("shortfall_amount")
                budget_info["budget_fit"] = res_budget.get("budget_fit")
                budget_info["budget_fit_explanation"] = res_budget.get("budget_fit_explanation")
            res_acc = raw_research_result.get("accommodation")
            if isinstance(res_acc, dict):
                budget_info["recommended_tier"] = res_acc.get("recommended_tier")
                budget_info["tier_reason"] = res_acc.get("tier_recommendation_reason")
                hotels = res_acc.get("hotels")
                if isinstance(hotels, list):
                    selected = next(
                        (h for h in hotels if isinstance(h, dict) and h.get("is_selected")),
                        None,
                    )
                    if selected and selected.get("name"):
                        budget_info["selected_hotel"] = str(selected["name"])
        return {
            "action_kind": "answered",
            "operation_result": {"budget_summary": budget_info},
        }

    if intent == AssistantIntent.UNSUPPORTED.value:
        return {"action_kind": "unsupported"}

    if intent == AssistantIntent.CLARIFICATION_NEEDED.value:
        return {"action_kind": "clarification"}

    if trip.status == TripStatus.COLLECTING and missing:
        expected = missing[0]
        return {
            "action_kind": "collection_question",
            "next_question": req_service.next_question_for(expected).model_dump(mode="json"),
            "operation_result": op,
        }

    return {"action_kind": "answered", "operation_result": op}


def _load_runtime_source_lookup(
    runtime: GraphRuntimeContext,
) -> tuple[dict[str, EvidenceSource], dict[str, str]]:
    raw_sources = list(getattr(runtime.active_research, "sources", None) or [])
    if not raw_sources and runtime.active_itinerary is not None:
        raw_sources = list(
            (getattr(runtime.active_itinerary, "generation_metadata", None) or {}).get(
                "evidence_sources"
            )
            or []
        )
    canon_sources, aliases = deduplicate_canonical_sources(raw_sources)
    source_map: dict[str, EvidenceSource] = {s.id: s for s in canon_sources}
    for raw in raw_sources:
        if isinstance(raw, dict) and raw.get("id"):
            orig_id = str(raw["id"])
            mapped = aliases.get(orig_id)
            if mapped and mapped in source_map:
                source_map.setdefault(orig_id, source_map[mapped])
    return source_map, aliases


def _collect_entity_refs(
    entity: dict[str, Any],
    *,
    claim_type: EvidenceClaimType,
    source_map: dict[str, EvidenceSource],
    aliases: dict[str, str],
) -> list[EvidenceRef]:
    raw_refs = list(entity.get("evidence_refs") or [])
    if raw_refs:
        return validate_evidence_refs(raw_refs, source_map=source_map, aliases=aliases)
    sids = list(entity.get("source_ids") or [])
    title = str(entity.get("name") or entity.get("title") or entity.get("category") or "")[:300]
    return validate_evidence_refs(
        [
            EvidenceRef(
                claim_type=claim_type,
                claim_key="overview",
                claim_text=title or None,
                source_id=sid,
                status=EvidenceCoverageStatus.VERIFIED,
            )
            for sid in sids
        ],
        source_map=source_map,
        aliases=aliases,
    )


def _compose_assistant_evidence(
    *,
    runtime: GraphRuntimeContext,
    action_kind: str,
    user_text: str,
    final_text: str,
    op: dict[str, Any],
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Attach validated claim-level citations only for factual research/budget/itinerary replies."""
    source_map, aliases = _load_runtime_source_lookup(runtime)
    if action_kind != "answered" or op.get("confirmed") or op.get("ready") or not source_map:
        cleaned, _, _ = sanitize_message_citations(final_text, source_map={}, scoped_sources=[])
        return cleaned, [], []

    raw_research = getattr(runtime.active_research, "result", None)
    if not isinstance(raw_research, dict):
        cleaned, refs, ordered = sanitize_message_citations(
            final_text,
            source_map=source_map,
            scoped_sources=list(source_map.values()),
            aliases=aliases,
        )
        return (
            cleaned,
            [s.model_dump(mode="json") for s in ordered],
            [r.model_dump(mode="json") for r in refs],
        )

    candidate_refs: list[EvidenceRef] = []
    combined_lower = f"{user_text}\n{final_text}".lower()

    if isinstance(op.get("budget_summary"), dict):
        res_budget = raw_research.get("budget") or {}
        for item in res_budget.get("breakdown") or []:
            if isinstance(item, dict):
                candidate_refs.extend(
                    _collect_entity_refs(
                        item,
                        claim_type=EvidenceClaimType.BUDGET_ESTIMATE,
                        source_map=source_map,
                        aliases=aliases,
                    )
                )
        for hotel in (raw_research.get("accommodation") or {}).get("hotels") or []:
            if isinstance(hotel, dict) and hotel.get("is_selected"):
                candidate_refs.extend(
                    _collect_entity_refs(
                        hotel,
                        claim_type=EvidenceClaimType.ACCOMMODATION,
                        source_map=source_map,
                        aliases=aliases,
                    )
                )
    else:
        entity_buckets: list[tuple[str, EvidenceClaimType]] = [
            ("attractions", EvidenceClaimType.FACT),
            ("local_experiences", EvidenceClaimType.FACT),
            ("restaurants", EvidenceClaimType.RECOMMENDATION),
            ("day_trips", EvidenceClaimType.FACT),
        ]
        for bucket_key, ctype in entity_buckets:
            for item in raw_research.get(bucket_key) or []:
                if isinstance(item, dict):
                    name = str(item.get("name") or "").strip().lower()
                    if len(name) >= 4 and name in combined_lower:
                        candidate_refs.extend(
                            _collect_entity_refs(
                                item, claim_type=ctype, source_map=source_map, aliases=aliases
                            )
                        )
        for hotel in (raw_research.get("accommodation") or {}).get("hotels") or []:
            if isinstance(hotel, dict):
                name = str(hotel.get("name") or "").strip().lower()
                if (len(name) >= 4 and name in combined_lower) or (
                    hotel.get("is_selected") and "hotel" in combined_lower
                ):
                    candidate_refs.extend(
                        _collect_entity_refs(
                            hotel,
                            claim_type=EvidenceClaimType.ACCOMMODATION,
                            source_map=source_map,
                            aliases=aliases,
                        )
                    )
        for route in (raw_research.get("transportation") or {}).get("routes") or []:
            if isinstance(route, dict) and any(
                tok in combined_lower for tok in ("flight", "train", "rail", "route", "travel")
            ):
                candidate_refs.extend(
                    _collect_entity_refs(
                        route,
                        claim_type=EvidenceClaimType.TRANSPORT_ROUTE,
                        source_map=source_map,
                        aliases=aliases,
                    )
                )
        if any(
            tok in combined_lower for tok in ("visa", "safety", "health", "packing", "currency")
        ):
            pinfo = raw_research.get("practical_info")
            if isinstance(pinfo, dict):
                candidate_refs.extend(
                    _collect_entity_refs(
                        pinfo,
                        claim_type=EvidenceClaimType.PRACTICAL_INFO,
                        source_map=source_map,
                        aliases=aliases,
                    )
                )

    sourced_refs = [r for r in candidate_refs if r.source_id and r.source_id in source_map]
    _numbered_refs, scoped_sources = assign_citation_numbers(sourced_refs, source_map)

    cleaned, final_refs, ordered_sources = sanitize_message_citations(
        final_text,
        source_map=source_map,
        scoped_sources=scoped_sources or list(source_map.values()),
        candidate_refs=candidate_refs,
        aliases=aliases,
    )
    if scoped_sources and not re.search(r"\[\d+\]", cleaned):
        markers = "".join(
            f"[{src.citation_number}]" for src in scoped_sources[:3] if src.citation_number
        )
        if markers:
            if cleaned.endswith((".", "!", "?")):
                text_with_markers = f"{cleaned[:-1]} {markers}{cleaned[-1]}"
            else:
                text_with_markers = f"{cleaned} {markers}".strip()
            cleaned, final_refs, ordered_sources = sanitize_message_citations(
                text_with_markers,
                source_map=source_map,
                scoped_sources=scoped_sources,
                candidate_refs=candidate_refs,
                aliases=aliases,
            )
    return (
        cleaned,
        [s.model_dump(mode="json") for s in ordered_sources],
        [r.model_dump(mode="json") for r in final_refs],
    )


def _contextual_suggestions(state: TripGraphState) -> list[str]:
    current = TripRequirements.model_validate(state.get("requirements") or {})
    status = state.get("trip_status") or ""
    has_research = bool(state.get("has_active_research"))
    has_itinerary = bool(state.get("has_active_itinerary"))
    next_q = state.get("next_question")

    if next_q and isinstance(next_q, dict) and next_q.get("quick_replies"):
        return list(next_q["quick_replies"])[:4]

    if status == TripStatus.AWAITING_CONFIRMATION.value:
        return []

    suggestions: list[str] = []
    style_lower = (current.travel_style or "").lower()
    special_joined = " ".join(current.special_requirements or []).lower()
    interests_joined = " ".join(current.interests or []).lower()

    if "relax" not in style_lower:
        suggestions.append("Keep the itinerary relaxed")
    if "crowd" not in special_joined and "quiet" not in special_joined:
        suggestions.append("Prefer quieter attractions")
    if (
        not current.accommodation_preference
        or "budget" not in current.accommodation_preference.lower()
    ):
        suggestions.append(
            "Find cheaper accommodation" if has_research else "I prefer budget-friendly hotels"
        )
    if "food" not in interests_joined:
        suggestions.append("Focus on local food")
    if "distance" not in special_joined:
        suggestions.append("Reduce travel between attractions")

    if not has_research and status == TripStatus.COLLECTING_OPTIONAL.value:
        suggestions = ["Start researching", "Skip preferences", *suggestions[:2]]
    elif has_research and not has_itinerary:
        outdated = (state.get("operation_result") or {}).get("outdated_categories") or {}
        if outdated:
            suggestions.insert(0, "Refresh outdated research now")
        else:
            suggestions.insert(0, "Generate my itinerary")
    elif has_itinerary:
        suggestions.insert(0, "What is my estimated budget?")

    return list(dict.fromkeys(suggestions))[:4]


async def compose_response_node(
    state: TripGraphState,
    config: RunnableConfig,
) -> dict[str, Any]:
    runtime = _runtime(config)
    trip = runtime.trip
    current = TripRequirements.model_validate(trip.requirements or {})
    prev_assistant = state.get("previous_assistant_message")
    action_kind = state.get("action_kind") or "answered"
    op = state.get("operation_result") or {}
    error_text = state.get("error")
    draft_reply = (state.get("draft_reply") or "").strip()

    final_text = draft_reply

    if action_kind == "error" and error_text:
        final_text = error_text
    elif action_kind == "preference_saved":
        changed_fields: list[str] = list(op.get("changed_fields") or [])
        labels = [_FIELD_HUMAN_NAMES.get(f, f.replace("_", " ")) for f in changed_fields]
        outdated: dict[str, str] = dict(op.get("outdated_categories") or {})
        remaining = list(state.get("missing_required_fields") or [])

        if remaining and trip.status == TripStatus.COLLECTING:
            expected = remaining[0]
            question_field = op.get("question_field")
            if not (
                op.get("had_llm_turn")
                and draft_reply
                and question_field == expected
                and not req_service.is_repetitive(draft_reply, prev_assistant)
            ):
                final_text = req_service.build_collection_reply(
                    expected, op.get("changed_values") or {}
                )
        elif op.get("essential_changed") and trip.status == TripStatus.AWAITING_CONFIRMATION:
            final_text = req_service.build_review_message(
                current,
                intro=(
                    "Thanks — I've updated those details and reopened them for review. "
                    "Here's your revised trip summary:"
                ),
            )
        else:
            joined = ", ".join(labels) if labels else "trip preferences"
            final_text = f"Got it — I've updated your preferences ({joined})."
            if outdated:
                cat_names = ", ".join(
                    _CATEGORY_LABELS.get(c, c.replace("_", " ")) for c in outdated
                )
                final_text += (
                    f" Note that your existing research for {cat_names} is now outdated — "
                    "say the word (or refresh in Research view) whenever you'd like it updated."
                )
            elif trip.status == TripStatus.READY_FOR_RESEARCH and not runtime.active_research:
                final_text += (
                    " Say 'start research' whenever you're ready for me to look up options."
                )
    elif action_kind in {"research_started", "research_category_retried"}:
        cat = str(op.get("category") or "full")
        label = _CATEGORY_LABELS.get(cat, cat.replace("_", " "))
        if action_kind == "research_category_retried":
            final_text = (
                f"I've started refreshing your {label} research in the background. "
                "Open Research view in a moment to review the updated results."
            )
        else:
            final_text = (
                "Your trip is ready for the research step — I've started researching your "
                "destination in the background. You can track live progress and results in "
                "the Research view."
            )
    elif action_kind == "confirmation_required":
        final_text = req_service.build_review_message(
            current,
            intro="Before I start researching, please confirm these trip details:",
        )
    elif action_kind == "attraction_updated":
        name = op.get("attraction_name") or "that attraction"
        state_label = str(op.get("state") or "selected").replace("_", " ")
        final_text = f"Updated **{name}** to **{state_label}** in your attractions list."
    elif action_kind == "itinerary_generation_started":
        final_text = (
            "I've started generating your itinerary from your current trip requirements "
            "and research. Open the Itinerary view to review your shortlisted attractions "
            "and finalize the schedule."
        )
    elif action_kind == "itinerary_proposal_created":
        explanation = op.get("explanation") or "I prepared an updated itinerary draft."
        days = op.get("affected_days") or []
        days_note = f"Affected: Day {', '.join(str(d) for d in days)}. " if days else ""
        conflicts = int(op.get("manual_conflicts") or 0)
        conflict_note = (
            f"Note: {conflicts} manual edit protection(s) kept intact. " if conflicts else ""
        )
        final_text = (
            f"{explanation}\n\n"
            f"{days_note}{conflict_note}Review the preview below and approve to apply "
            "as a new itinerary version, or reject / ask me to revise it."
        ).strip()
    elif action_kind == "collection_question":
        missing = req_service.missing_required_fields(current)
        expected = missing[0] if missing else None
        question_field = op.get("question_field")
        if expected and (
            not final_text
            or not op.get("had_llm_turn")
            or question_field != expected
            or req_service.is_repetitive(final_text, prev_assistant)
        ):
            final_text = req_service.build_collection_reply(expected, {})
    elif action_kind == "clarification":
        reason = op.get("reason")
        if reason == "no_research":
            final_text = (
                "No research results are available yet to select attractions from. "
                "Confirm your trip details and start research first."
            )
        elif reason == "no_itinerary":
            final_text = (
                "You don't have a generated itinerary yet — would you like me to update "
                "your trip preferences instead, or generate an itinerary once research is ready?"
            )
        elif reason == "ambiguous_attraction":
            candidates = op.get("candidates") or []
            sample = ", ".join(candidates[:3])
            final_text = (
                f"Which attraction would you like me to update? For example: {sample}."
                if sample
                else "Which specific attraction would you like me to update?"
            )
        elif state.get("clarification_question"):
            final_text = str(state["clarification_question"])
        elif not final_text or req_service.is_repetitive(final_text, prev_assistant):
            final_text = (
                "Could you clarify which part of your trip you'd like to adjust — "
                "for example travel pace, accommodation budget, interests, or a specific day?"
            )
    elif action_kind == "answered":
        budget_summary = op.get("budget_summary")
        if isinstance(budget_summary, dict):
            currency = (
                budget_summary.get("currency") or budget_summary.get("research_currency") or "INR"
            )
            stated = budget_summary.get("stated_amount")
            res_total = budget_summary.get("research_total")
            parts: list[str] = []
            if stated is not None:
                parts.append(f"Your total trip budget is {currency} {stated:,.0f}.")
            if res_total is not None:
                per_person = budget_summary.get("research_per_person")
                pp_note = (
                    f" ({currency} {per_person:,.0f} per-person equivalent)"
                    if per_person is not None
                    else ""
                )
                parts.append(
                    "Current research estimates the total trip cost around "
                    f"{currency} {res_total:,.0f}{pp_note}."
                )
            acc_est = budget_summary.get("accommodation_estimate")
            selected_hotel = budget_summary.get("selected_hotel")
            if acc_est is not None:
                hotel_note = f" (using {selected_hotel})" if selected_hotel else ""
                parts.append(f"Estimated accommodation is {currency} {acc_est:,.0f}{hotel_note}.")
            rec_tier = budget_summary.get("recommended_tier")
            if rec_tier:
                parts.append(f"Recommended hotel tier: {str(rec_tier).title()}.")
            shortfall = budget_summary.get("shortfall_amount")
            remaining = budget_summary.get("remaining_budget")
            if shortfall is not None and shortfall > 0:
                parts.append(
                    f"Projected shortfall is {currency} {shortfall:,.0f} above your total budget."
                )
            elif remaining is not None:
                parts.append(f"Estimated remaining budget: {currency} {remaining:,.0f}.")
            fit_explanation = budget_summary.get("budget_fit_explanation")
            if fit_explanation:
                parts.append(str(fit_explanation))
            if parts:
                parts.append(
                    "Let me know if you'd like to adjust your overall budget or hotel preference."
                )
                final_text = " ".join(parts)
            else:
                final_text = (
                    "No budget estimate is saved yet. Tell me your target budget or open "
                    "the Budget view once research is complete."
                )
        elif not final_text or req_service.is_repetitive(final_text, prev_assistant):
            if trip.status == TripStatus.AWAITING_CONFIRMATION:
                final_text = req_service.build_awaiting_ack_followup()
            elif trip.status == TripStatus.COLLECTING_OPTIONAL:
                final_text = req_service.build_optional_prompt()
            else:
                final_text = req_service.build_ready_state_message()

    action_kind = state.get("action_kind") or "answered"
    op = state.get("operation_result") or {}
    final_text, msg_sources, msg_refs = _compose_assistant_evidence(
        runtime=runtime,
        action_kind=action_kind,
        user_text=state.get("user_message") or "",
        final_text=final_text,
        op=op,
    )
    suggestions = _contextual_suggestions(state)
    return {
        "final_response": final_text,
        "sources": msg_sources,
        "evidence_refs": msg_refs,
        "suggested_replies": suggestions,
    }
