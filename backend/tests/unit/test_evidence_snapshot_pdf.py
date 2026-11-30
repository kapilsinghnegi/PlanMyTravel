"""Unit tests for Checkpoint D: Unified Trip Snapshot, Public Share, and PDF Citations."""

from __future__ import annotations

import datetime as dt
import re
import uuid
import zlib

import pytest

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
from planmytravel.models.research import ResearchResult
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.evidence import canonical_source_id, normalize_evidence_url
from planmytravel.schemas.evidence import EvidenceCoverageStatus
from planmytravel.schemas.requirements import TravelDates
from planmytravel.schemas.research import VerificationStatus
from planmytravel.schemas.sharing import (
    SharedSource,
    SharedTripOverview,
    SharedTripResponse,
)
from planmytravel.services.pdf_export_service import (
    _FontBundle,
    render_trip_pdf_bytes,
)
from planmytravel.services.trip_snapshot import assemble_trip_snapshot


def _extract_pdf_text_and_uris(pdf_bytes: bytes) -> tuple[str, list[str]]:
    """Decompress PDF page content streams and extract ASCII text + embedded URI annotations."""
    chunks: list[str] = []
    for match in re.finditer(rb"stream[\r\n]+(.*?)[\r\n]+endstream", pdf_bytes, re.DOTALL):
        raw = match.group(1)
        try:
            decompressed = zlib.decompress(raw)
        except Exception:
            decompressed = raw
        # Decode readable ASCII/latin fragments inside content streams
        chunks.append(decompressed.decode("latin-1", errors="ignore"))
    joined = "\n".join(chunks)
    uris = [
        m.decode("latin-1", errors="ignore") for m in re.findall(rb"/URI\s*\(([^)]+)\)", pdf_bytes)
    ]
    # Also collapse fpdf2 Tj/TJ literal strings for substring assertions
    literal_texts = "".join(re.findall(r"\(([^()\\]*(?:\\.[^()\\]*)*)\)", joined))
    return literal_texts + "\n" + joined, uris


class _StubResearchRepo:
    def __init__(self, record: ResearchResult | None) -> None:
        self._record = record

    async def get_active_for_trip(self, trip_id: uuid.UUID) -> ResearchResult | None:
        return self._record


class _StubItineraryRepo:
    session = None

    def __init__(self, itinerary: Itinerary | None) -> None:
        self._itinerary = itinerary

    async def get_active_for_trip(self, trip_id: uuid.UUID) -> Itinerary | None:
        return self._itinerary

    async def get_by_id(
        self, itinerary_id: uuid.UUID, *, trip_id: uuid.UUID | None = None
    ) -> Itinerary | None:
        return self._itinerary


class _StubBookingRepo:
    def __init__(self, bookings: list[TripBooking]) -> None:
        self._bookings = bookings

    async def list_for_trip(self, trip_id: uuid.UUID) -> list[TripBooking]:
        return self._bookings


@pytest.mark.asyncio
async def test_snapshot_unified_citations_and_privacy_hygiene(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.UTC)
    trip_id = uuid.uuid4()
    owner_id = uuid.uuid4()
    guest_sid = uuid.uuid4()

    url_temple = "https://www.japan.travel/en/spot/1129/"
    url_hotel = "https://www.booking.com/hotel/jp/asakusa-inn.html"
    url_rail = "https://www.jreast.co.jp/e/pass/"
    sid_temple = source_id_for_url(url_temple)
    sid_hotel = source_id_for_url(url_hotel)
    sid_rail = source_id_for_url(url_rail)
    norm_temple = normalize_evidence_url(url_temple) or url_temple
    norm_hotel = normalize_evidence_url(url_hotel) or url_hotel
    norm_rail = normalize_evidence_url(url_rail) or url_rail
    canon_temple = canonical_source_id(norm_temple)
    canon_hotel = canonical_source_id(norm_hotel)
    canon_rail = canonical_source_id(norm_rail)

    trip = Trip(
        id=trip_id,
        owner_user_id=owner_id,
        guest_session_id=guest_sid,
        status=TripStatus.CONFIRMED,
        requirements={
            "destination": "Tokyo",
            "duration_days": 2,
            "travellers": 2,
            "rooms": 1,
            "budget": {"amount": 2000, "currency": "USD", "scope": "total"},
        },
        created_at=now,
        updated_at=now,
    )

    research_record = ResearchResult(
        id=uuid.uuid4(),
        trip_id=trip_id,
        schema_version="5.11.5",
        sources=[
            {
                "id": sid_temple,
                "title": "JNTO Senso-ji Official Guide",
                "url": url_temple,
                "domain": "japan.travel",
                "category": "tourism",
                "verification": "verified",
                "confidence": 0.95,
                "retrieved_at": now.isoformat(),
                "section": "attractions",
            },
            {
                "id": sid_hotel,
                "title": "Asakusa Inn Booking Page",
                "url": url_hotel,
                "domain": "booking.com",
                "category": "accommodation",
                "verification": "verified",
                "confidence": 0.88,
                "retrieved_at": now.isoformat(),
                "section": "accommodation",
            },
            {
                "id": sid_rail,
                "title": "JR East Rail Pass",
                "url": url_rail,
                "domain": "jreast.co.jp",
                "category": "transport",
                "verification": "verified",
                "confidence": 0.94,
                "retrieved_at": now.isoformat(),
                "section": "transportation",
            },
        ],
        result={
            "destination": "Tokyo",
            "overview": "Historic and modern districts of Tokyo.",
            "highlights": ["Asakusa"],
            "transportation": {"overview": "Rail and metro across Tokyo."},
            "practical_info": {"safety": "Generally safe."},
            "accommodation": {
                "overview": "Stay in Asakusa.",
                "hotels": [
                    {
                        "id": "hotel-1",
                        "name": "Asakusa Boutique Inn",
                        "area": "Asakusa",
                        "accommodation_type": "Hotel",
                        "price_per_night": 180.0,
                        "currency": "USD",
                        "total_stay_price": 360.0,
                        "nights": 2,
                        "price_status": "sourced_indicative",
                        "tier": "midrange",
                        "is_selected": True,
                        "source_ids": [sid_hotel, "s9999999999"],  # includes dangling ID
                    }
                ],
            },
            "budget": {
                "currency": "USD",
                "total_estimate": 950.0,
                "per_person_estimate": 475.0,
                "completeness_status": "partial",
                "breakdown": [
                    {
                        "category": "Accommodation",
                        "amount": 360.0,
                        "currency": "USD",
                        "source_ids": [sid_hotel],
                    },
                    {
                        "category": "Intercity Rail",
                        "amount": 120.0,
                        "currency": "USD",
                        "source_ids": [sid_rail],
                    },
                ],
            },
        },
        created_at=now,
        updated_at=now,
    )

    act_grounded = ItineraryActivity(
        id=uuid.uuid4(),
        day_id=uuid.uuid4(),
        order_index=0,
        title="Senso-ji Temple",
        description="Explore Kaminarimon gate and Nakamise-dori.",
        activity_type=ActivityType.ATTRACTION,
        start_time="09:00",
        end_time="11:00",
        duration_minutes=120,
        location_name="Asakusa",
        cost_amount=0.0,
        currency="USD",
        source_evidence_ids=[sid_temple],
        is_custom=False,
        metadata_={
            "evidence_refs": [
                {
                    "claim_type": "opening_hours",
                    "claim_key": "opening_hours",
                    "claim_text": "Open 06:00-17:00",
                    "source_id": sid_temple,
                    "status": "verified",
                },
                {
                    "claim_type": "fact",
                    "claim_key": "bad_dangling",
                    "source_id": "s0000000000",
                    "status": "verified",
                },
            ]
        },
    )
    act_custom = ItineraryActivity(
        id=uuid.uuid4(),
        day_id=uuid.uuid4(),
        order_index=1,
        title="Secret Ramen Meetup",
        description="Meet old friends for dinner.",
        activity_type=ActivityType.MEAL,
        start_time="19:00",
        end_time="20:30",
        duration_minutes=90,
        location_name="Shibuya",
        cost_amount=30.0,
        currency="USD",
        source_evidence_ids=[],
        is_custom=True,
        metadata_={},
    )
    day_one = ItineraryDay(
        id=uuid.uuid4(),
        itinerary_id=uuid.uuid4(),
        day_number=1,
        date=dt.date(2026, 12, 10),
        title="Asakusa Heritage",
        activities=[act_grounded, act_custom],
    )
    itinerary = Itinerary(
        id=uuid.uuid4(),
        trip_id=trip_id,
        version_number=1,
        status=ItineraryStatus.FINALIZED,
        title="Tokyo Cultural 2-Day Plan",
        total_cost=950.0,
        currency="USD",
        finalized_at=now,
        days=[day_one],
        generation_metadata={},
    )

    booking_grounded = TripBooking(
        id=uuid.uuid4(),
        trip_id=trip_id,
        category=BookingCategory.ACCOMMODATION.value,
        title="Stay: Asakusa Boutique Inn",
        booking_status=BookingStatus.BOOKED.value,
        is_manual=False,
        external_provider_name="Booking.com",
        external_booking_url=url_hotel,
        alternative_links=[],
        price_amount=360.0,
        currency="USD",
        price_unit="per stay",
        price_status=BookingPriceFreshness.VERIFIED.value,
        price_source_name="Booking.com",
        price_source_url=url_hotel,
        price_retrieved_at=now,
        booking_reference="PRIVATE-CONF-4242",
        user_notes="Ask for quiet courtyard room",
        created_at=now,
        updated_at=now,
    )
    booking_manual = TripBooking(
        id=uuid.uuid4(),
        trip_id=trip_id,
        category=BookingCategory.EXPERIENCES.value,
        title="Private Tea Ceremony",
        booking_status=BookingStatus.PENDING.value,
        is_manual=True,
        external_provider_name=None,
        external_booking_url=None,
        alternative_links=[],
        price_status=BookingPriceFreshness.UNAVAILABLE.value,
        booking_reference="MANUAL-SECRET-99",
        user_notes="Bring cash envelope",
        created_at=now,
        updated_at=now,
    )

    snapshot = await assemble_trip_snapshot(
        trip=trip,
        itinerary_repo=_StubItineraryRepo(itinerary),
        research_repo=_StubResearchRepo(research_record),
        booking_repo=_StubBookingRepo([booking_grounded, booking_manual]),
    )

    # Canonical ledger numbers align cleanly across sections & sources bibliography
    assert len(snapshot.sources) == 3
    nums_by_id = {s.id: s.citation_number for s in snapshot.sources}
    assert set(nums_by_id.keys()) == {canon_temple, canon_hotel, canon_rail}
    assert sorted(nums_by_id.values()) == [1, 2, 3]

    assert snapshot.budget is not None
    acc_row, rail_row = snapshot.budget.breakdown
    assert acc_row.citation_numbers == [nums_by_id[canon_hotel]]
    assert rail_row.citation_numbers == [nums_by_id[canon_rail]]

    assert snapshot.accommodation is not None
    hotel = snapshot.accommodation.hotels[0]
    assert hotel.citation_numbers == [nums_by_id[canon_hotel]]
    assert all(ref.source_id != "s9999999999" for ref in hotel.evidence_refs)

    assert snapshot.itinerary is not None
    shared_grounded, shared_custom = snapshot.itinerary.days[0].activities
    assert shared_grounded.citation_numbers == [nums_by_id[canon_temple]]
    assert all(ref.source_id != "s0000000000" for ref in shared_grounded.evidence_refs)
    # Custom activity must stay uncited with explicit UNVERIFIED claim
    assert shared_custom.citation_numbers == []
    assert any(r.status == EvidenceCoverageStatus.UNVERIFIED for r in shared_custom.evidence_refs)

    shared_hotel_bk, shared_manual_bk = snapshot.bookings
    assert shared_hotel_bk.citation_numbers == [nums_by_id[canon_hotel]]
    assert shared_manual_bk.citation_numbers == []

    # Privacy check on public share JSON
    dumped_json = snapshot.model_dump_json()
    for secret in (
        str(trip_id),
        str(owner_id),
        str(guest_sid),
        "PRIVATE-CONF-4242",
        "Ask for quiet courtyard room",
        "MANUAL-SECRET-99",
        "Bring cash envelope",
    ):
        assert secret not in dumped_json

    # Default TTF PDF preserves clickable links and zero secrets.
    pdf_bytes = render_trip_pdf_bytes(snapshot)
    assert pdf_bytes.startswith(b"%PDF")
    _, pdf_uris = _extract_pdf_text_and_uris(pdf_bytes)
    assert norm_temple in pdf_uris
    assert norm_hotel in pdf_uris
    assert norm_rail in pdf_uris
    assert b"PRIVATE-CONF-4242" not in pdf_bytes
    assert b"MANUAL-SECRET-99" not in pdf_bytes
    assert str(guest_sid).encode("utf-8") not in pdf_bytes

    # Helvetica core font produces plain ASCII streams to verify inline [n] text.
    monkeypatch.setattr(
        "planmytravel.services.pdf_export_service._discover_fonts",
        lambda: _FontBundle(family="helvetica", regular=None, bold=None, italic=None),
    )
    ascii_pdf_bytes = render_trip_pdf_bytes(snapshot)
    pdf_text, ascii_uris = _extract_pdf_text_and_uris(ascii_pdf_bytes)
    assert f"[{nums_by_id[canon_temple]}]" in pdf_text
    assert f"[{nums_by_id[canon_hotel]}]" in pdf_text
    assert f"[{nums_by_id[canon_rail]}]" in pdf_text
    assert "[Unverified]" in pdf_text
    assert "JNTO Senso-ji Official Guide" in pdf_text
    assert norm_temple in ascii_uris
    assert norm_hotel in ascii_uris
    assert norm_rail in ascii_uris


@pytest.mark.asyncio
async def test_legacy_snapshot_and_pdf_backward_compatibility() -> None:
    """Legacy research lacking evidence_refs still produces valid snapshots and PDFs."""
    now = dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.UTC)
    trip = Trip(
        id=uuid.uuid4(),
        owner_user_id=uuid.uuid4(),
        status=TripStatus.CONFIRMED,
        requirements={"destination": "Jaipur", "duration_days": 1, "travellers": 1},
        created_at=now,
        updated_at=now,
    )
    legacy_research = ResearchResult(
        id=uuid.uuid4(),
        trip_id=trip.id,
        schema_version="5.11.4",
        sources=[
            {
                "title": "Rajasthan Tourism",
                "url": "https://www.tourism.rajasthan.gov.in/",
                "domain": "tourism.rajasthan.gov.in",
                "verification": "verified",
                "confidence": 0.9,
                "retrieved_at": now.isoformat(),
                "section": "general",
            }
        ],
        result={
            "destination": "Jaipur",
            "overview": "Historic forts and palaces.",
            "highlights": ["Amber Fort"],
            "transportation": {"overview": "Buses and trains."},
            "accommodation": {"overview": "Heritage stays."},
            "practical_info": {"safety": "Standard precautions."},
            "budget": {"currency": "INR", "total_estimate": 5000.0, "breakdown": []},
        },
        created_at=now,
        updated_at=now,
    )

    snapshot = await assemble_trip_snapshot(
        trip=trip,
        itinerary_repo=_StubItineraryRepo(None),
        research_repo=_StubResearchRepo(legacy_research),
        booking_repo=_StubBookingRepo([]),
    )
    assert len(snapshot.sources) == 1
    assert snapshot.sources[0].citation_number == 1
    assert snapshot.sources[0].id and snapshot.sources[0].id.startswith("s")

    # Manual legacy SharedTripResponse without ids/citation_number still renders cleanly
    manual_legacy = SharedTripResponse(
        is_read_only=True,
        shared_at=now,
        overview=SharedTripOverview(
            display_name="Jaipur Day Trip",
            destination="Jaipur",
            duration_days=1,
            travellers=1,
            travel_dates=TravelDates(
                start_date=dt.date(2026, 12, 10), end_date=dt.date(2026, 12, 10)
            ),
        ),
        sources=[
            SharedSource(
                title="Unsafe JS Link",
                url="javascript:alert(1)",
                domain="bad.example",
                verification=VerificationStatus.UNVERIFIED,
            ),
            SharedSource(
                title="Rajasthan Official Portal",
                url="https://www.tourism.rajasthan.gov.in/",
                domain="tourism.rajasthan.gov.in",
                verification=VerificationStatus.VERIFIED,
            ),
        ],
    )
    pdf_bytes = render_trip_pdf_bytes(manual_legacy)
    assert pdf_bytes.startswith(b"%PDF")
    _, uris = _extract_pdf_text_and_uris(pdf_bytes)
    assert "https://www.tourism.rajasthan.gov.in/" in uris
    assert all("javascript:" not in u.lower() for u in uris)
