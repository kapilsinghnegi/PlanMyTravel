"""Unit tests for Checkpoint B: Planning, Booking, and Assistant Evidence Propagation."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from types import SimpleNamespace

from planmytravel.ai.graph.nodes import _compose_assistant_evidence
from planmytravel.ai.research.sources import source_id_for_url
from planmytravel.models.booking import (
    BookingCategory,
    BookingPriceFreshness,
    BookingStatus,
    TripBooking,
)
from planmytravel.models.itinerary import (
    ActivityType,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    ItineraryStatus,
)
from planmytravel.models.message import Message, MessageRole
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.editor import (
    apply_operations_to_snapshot,
    snapshot_from_itinerary,
)
from planmytravel.planning.interfaces import AttractionCandidate, PlanningConstraints
from planmytravel.planning.scheduler import BalancedScheduleBuilder
from planmytravel.schemas.evidence import EvidenceClaimType, EvidenceCoverageStatus
from planmytravel.schemas.itinerary import EditOperationSchema, EditOperationType
from planmytravel.services.booking_service import BookingService
from planmytravel.services.itinerary_service import ItineraryService
from planmytravel.services.trip_service import TripService


def _ts() -> datetime:
    return datetime(2026, 6, 1, 10, 0, tzinfo=UTC)


def test_scheduler_and_editor_preserve_and_mark_custom_evidence() -> None:
    sid = source_id_for_url("https://www.senso-ji.jp/")
    sid_hotel = source_id_for_url("https://www.booking.com/hotel/jp/asakusa-view.html")
    cand = AttractionCandidate(
        id="att-1",
        name="Senso-ji Temple",
        category="Temple",
        description="Historic Buddhist temple.",
        latitude=35.7148,
        longitude=139.7967,
        estimated_duration_minutes=90,
        source_ids=[sid],
        evidence_refs=[
            {
                "claim_type": "opening_hours",
                "claim_key": "opening_hours",
                "claim_text": "06:00-17:00",
                "source_id": sid,
                "status": "verified",
            }
        ],
    )
    constraints = PlanningConstraints(
        days_count=2,
        destination="Tokyo",
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 2),
        departure_location="Delhi",
        selected_accommodation={
            "id": "hotel-1",
            "name": "Asakusa View Hotel",
            "neighborhood": "Asakusa",
            "latitude": 35.712,
            "longitude": 139.791,
            "is_selected": True,
            "source_ids": [sid_hotel],
            "evidence_refs": [
                {
                    "claim_type": "accommodation",
                    "claim_key": "overview",
                    "claim_text": "Asakusa View Hotel",
                    "source_id": sid_hotel,
                    "status": "estimated",
                }
            ],
        },
    )
    builder = BalancedScheduleBuilder()
    plan = builder.build_full_plan([cand], constraints)
    day1_acts = plan.days[0].activities
    temple = next(a for a in day1_acts if a.title == "Senso-ji Temple")
    assert temple.source_evidence_ids == [sid]
    assert temple.evidence_refs[0]["source_id"] == sid

    checkin = next(a for a in day1_acts if "Arrival & Check-in" in a.title)
    assert checkin.source_evidence_ids == [sid_hotel]
    assert checkin.evidence_refs[0]["source_id"] == sid_hotel

    # Test itinerary response degrades stale source_id & keeps custom activity unverified
    now = _ts()
    itin_id = uuid.uuid4()
    day_id = uuid.uuid4()
    itinerary = Itinerary(
        id=itin_id,
        trip_id=uuid.uuid4(),
        version_number=1,
        is_active=True,
        status=ItineraryStatus.DRAFT,
        title="Tokyo Plan",
        currency="USD",
        generation_metadata={
            "evidence_sources": [
                {
                    "id": sid,
                    "title": "Senso-ji Official Site",
                    "url": "https://www.senso-ji.jp/",
                    "domain": "senso-ji.jp",
                    "source_type": "official_provider",
                    "trust_level": "high",
                    "verification": "verified",
                    "confidence": 0.92,
                    "retrieved_at": now.isoformat(),
                }
            ]
        },
        created_at=now,
        updated_at=now,
        days=[
            ItineraryDay(
                id=day_id,
                itinerary_id=itin_id,
                day_number=1,
                title="Day 1",
                created_at=now,
                updated_at=now,
                activities=[
                    ItineraryActivity(
                        id=uuid.uuid4(),
                        day_id=day_id,
                        order_index=0,
                        title="Senso-ji Temple",
                        activity_type=ActivityType.ATTRACTION,
                        source_evidence_ids=[sid],
                        is_custom=False,
                        metadata_={"evidence_refs": temple.evidence_refs},
                        created_at=now,
                        updated_at=now,
                    ),
                    ItineraryActivity(
                        id=uuid.uuid4(),
                        day_id=day_id,
                        order_index=1,
                        title="Secret Cafe Walk",
                        activity_type=ActivityType.ACTIVITY,
                        source_evidence_ids=[],
                        is_custom=True,
                        metadata_={},
                        created_at=now,
                        updated_at=now,
                    ),
                    ItineraryActivity(
                        id=uuid.uuid4(),
                        day_id=day_id,
                        order_index=2,
                        title="Orphaned Sourced Activity",
                        activity_type=ActivityType.ACTIVITY,
                        source_evidence_ids=["s0000000000"],
                        is_custom=False,
                        metadata_={},
                        created_at=now,
                        updated_at=now,
                    ),
                ],
            )
        ],
    )
    svc = ItineraryService.__new__(ItineraryService)
    resp = svc._itinerary_to_response(itinerary)
    assert len(resp.sources) == 1
    assert resp.days[0].activities[0].evidence_refs[0].status == EvidenceCoverageStatus.VERIFIED
    assert resp.days[0].activities[1].evidence_refs[0].status == EvidenceCoverageStatus.UNVERIFIED
    assert resp.days[0].activities[1].evidence_refs[0].source_id is None
    assert resp.days[0].activities[2].evidence_refs[0].status == EvidenceCoverageStatus.UNVERIFIED
    assert resp.days[0].activities[2].evidence_refs[0].source_id is None

    # Manual activity update marks evidence_stale_after_edit on draft working copy
    snap = snapshot_from_itinerary(itinerary)
    outcome = apply_operations_to_snapshot(
        snap,
        [
            EditOperationSchema(
                operation_type=EditOperationType.UPDATE_ACTIVITY,
                activity_id=itinerary.days[0].activities[0].id,
                title="Senso-ji Temple Modified",
            )
        ],
        respect_manual_edits=False,
        constraints=constraints,
    )
    edited_act = outcome.after.days[0].activities[0]
    assert edited_act.metadata.get("evidence_stale_after_edit") is True


def test_booking_response_builds_honest_evidence_refs() -> None:
    svc = BookingService.__new__(BookingService)
    svc.settings = SimpleNamespace(
        booking_verified_price_max_age_days=7,
        research_evidence_max_age_days=30,
        app_base_url="http://localhost:3000",
    )
    svc._disallowed_hosts = set()
    now = _ts()
    booking = TripBooking(
        id=uuid.uuid4(),
        trip_id=uuid.uuid4(),
        category=BookingCategory.ACCOMMODATION.value,
        title="Stay: Asakusa View Hotel",
        booking_status=BookingStatus.PENDING.value,
        is_manual=False,
        needs_review=False,
        external_provider_name="Booking.com",
        external_booking_url="https://www.booking.com/hotel/jp/asakusa-view.html",
        alternative_links=[],
        price_amount=18000.0,
        currency="JPY",
        price_status=BookingPriceFreshness.ESTIMATED.value,
        price_source_name="Booking.com",
        price_source_url="https://www.booking.com/hotel/jp/asakusa-view.html",
        price_retrieved_at=now,
        created_at=now,
        updated_at=now,
    )
    smap: dict = {}
    umap: dict = {}
    resp = svc._to_response(booking, now=now, source_map=smap, url_map=umap)
    assert len(resp.evidence_refs) == 2
    assert any(r.claim_type == EvidenceClaimType.PRICE and r.source_id for r in resp.evidence_refs)
    assert any(
        r.claim_type == EvidenceClaimType.BOOKING_PROVIDER and r.source_id
        for r in resp.evidence_refs
    )


def test_assistant_evidence_and_message_deserialization_backcompat() -> None:
    sid = source_id_for_url("https://www.japan-guide.com/e/e2164.html")
    now = _ts()
    trip = Trip(
        id=uuid.uuid4(),
        status=TripStatus.READY_FOR_RESEARCH,
        requirements={"destination": "Tokyo"},
        created_at=now,
        updated_at=now,
    )
    research_record = SimpleNamespace(
        sources=[
            {
                "id": sid,
                "title": "Japan Guide Tokyo",
                "url": "https://www.japan-guide.com/e/e2164.html",
                "domain": "japan-guide.com",
                "category": "guide",
                "verification": "verified",
                "confidence": 0.9,
                "retrieved_at": now.isoformat(),
            }
        ],
        result={
            "budget": {
                "breakdown": [
                    {
                        "category": "Accommodation",
                        "amount": 600.0,
                        "source_ids": [sid],
                        "evidence_refs": [
                            {
                                "claim_type": "budget_estimate",
                                "claim_key": "Accommodation",
                                "source_id": sid,
                                "status": "estimated",
                            }
                        ],
                    }
                ]
            },
            "attractions": [
                {
                    "name": "Senso-ji Temple",
                    "source_ids": [sid],
                    "evidence_refs": [
                        {
                            "claim_type": "fact",
                            "claim_key": "overview",
                            "source_id": sid,
                            "status": "verified",
                        }
                    ],
                }
            ],
        },
    )
    runtime = SimpleNamespace(
        trip=trip,
        active_research=research_record,
        active_itinerary=None,
    )

    # Factual research mention attaches inline [1] and drops hallucinated [99]
    cleaned, sources, refs = _compose_assistant_evidence(
        runtime=runtime,  # type: ignore[arg-type]
        action_kind="answered",
        user_text="Tell me about Senso-ji Temple",
        final_text="Senso-ji Temple is in Asakusa [99].",
        op={},
    )
    assert "[1]" in cleaned
    assert "[99]" not in cleaned
    assert len(sources) == 1 and sources[0]["citation_number"] == 1
    assert refs[0]["source_id"] == sid

    # Collection question / greeting attaches zero citations
    greet_text, greet_sources, greet_refs = _compose_assistant_evidence(
        runtime=runtime,  # type: ignore[arg-type]
        action_kind="collection_question",
        user_text="Hi there!",
        final_text="When would you like to travel?",
        op={},
    )
    assert greet_sources == [] and greet_refs == []
    assert greet_text == "When would you like to travel?"

    # Legacy Message row with evidence_metadata=None deserializes cleanly
    tsvc = TripService.__new__(TripService)
    legacy_msg = Message(
        id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        role=MessageRole.ASSISTANT,
        content="Legacy message",
        ordinal=1,
        evidence_metadata=None,
        created_at=now,
    )
    legacy_resp = tsvc._message_response(legacy_msg)
    assert legacy_resp.sources == []
    assert legacy_resp.evidence_refs == []
