"""Compiled LangGraph conversational workflow for PlanMyTravel."""

from __future__ import annotations

from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from planmytravel.ai.graph.checkpointer import (
    SQLAlchemyCheckpointSaver,
    build_owner_scope,
    build_trip_thread_id,
)
from planmytravel.ai.graph.nodes import (
    answer_or_clarify_node,
    apply_preferences_node,
    classify_intent_node,
    compose_response_node,
    execute_attraction_node,
    execute_itinerary_node,
    execute_research_node,
    load_context_node,
    route_after_classification,
)
from planmytravel.ai.graph.state import (
    GraphRuntimeContext,
    GraphTurnResult,
    TripGraphState,
)
from planmytravel.models.message import Message
from planmytravel.planning.evidence import validate_evidence_refs
from planmytravel.schemas.evidence import EvidenceSource
from planmytravel.schemas.trip import AINotice, NextQuestion


def build_conversational_graph(*, checkpointer: SQLAlchemyCheckpointSaver):
    """Assemble and compile the bounded conversational travel planning graph."""
    graph = StateGraph(TripGraphState)

    graph.add_node("load_context", load_context_node)
    graph.add_node("classify_intent", classify_intent_node)
    graph.add_node("apply_preferences", apply_preferences_node)
    graph.add_node("execute_research", execute_research_node)
    graph.add_node("execute_attraction", execute_attraction_node)
    graph.add_node("execute_itinerary", execute_itinerary_node)
    graph.add_node("answer_or_clarify", answer_or_clarify_node)
    graph.add_node("compose_response", compose_response_node)

    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "classify_intent")
    graph.add_conditional_edges(
        "classify_intent",
        route_after_classification,
        {
            "apply_preferences": "apply_preferences",
            "execute_research": "execute_research",
            "execute_attraction": "execute_attraction",
            "execute_itinerary": "execute_itinerary",
            "answer_or_clarify": "answer_or_clarify",
        },
    )
    graph.add_edge("apply_preferences", "compose_response")
    graph.add_edge("execute_research", "compose_response")
    graph.add_edge("execute_attraction", "compose_response")
    graph.add_edge("execute_itinerary", "compose_response")
    graph.add_edge("answer_or_clarify", "compose_response")
    graph.add_edge("compose_response", END)

    return graph.compile(checkpointer=checkpointer)


async def run_conversational_turn(
    *,
    runtime: GraphRuntimeContext,
    history: list[Message],
    user_text: str,
) -> GraphTurnResult:
    """Execute one persisted conversational turn through LangGraph."""
    checkpointer = SQLAlchemyCheckpointSaver(runtime.session)
    app = build_conversational_graph(checkpointer=checkpointer)

    owner_scope = build_owner_scope(runtime.identity)
    thread_id = build_trip_thread_id(runtime.trip.id, runtime.identity)
    config: RunnableConfig = {
        "configurable": {
            "thread_id": thread_id,
            "checkpoint_ns": "",
            "trip_id": str(runtime.trip.id),
            "owner_scope": owner_scope,
            "runtime": runtime,
        }
    }

    history_payload = [{"role": msg.role.value, "content": msg.content} for msg in history]
    initial_input: TripGraphState = {
        "trip_id": str(runtime.trip.id),
        "owner_scope": owner_scope,
        "thread_id": thread_id,
        "user_message": user_text,
        "history": history_payload,
    }

    final_state: dict[str, Any] = await app.ainvoke(
        initial_input,
        config=config,
        durability="sync",
    )

    next_q_raw = final_state.get("next_question")
    next_question = (
        NextQuestion.model_validate(next_q_raw) if isinstance(next_q_raw, dict) else None
    )
    notice_raw = final_state.get("ai_notice")
    ai_notice = AINotice.model_validate(notice_raw) if isinstance(notice_raw, dict) else None
    suggestions = [
        str(item)
        for item in (final_state.get("suggested_replies") or [])
        if isinstance(item, str) and item.strip()
    ]

    raw_sources = list(final_state.get("sources") or [])
    validated_sources = [
        EvidenceSource.model_validate(s) for s in raw_sources if isinstance(s, dict)
    ]
    source_map = {s.id: s for s in validated_sources}
    validated_refs = validate_evidence_refs(
        final_state.get("evidence_refs") or [], source_map=source_map
    )

    return GraphTurnResult(
        assistant_text=str(final_state.get("final_response") or ""),
        next_question=next_question,
        ai_notice=ai_notice,
        active_proposal=runtime.active_proposal,
        suggested_replies=suggestions,
        operation_result=dict(final_state.get("operation_result") or {}),
        sources=validated_sources,
        evidence_refs=validated_refs,
    )
