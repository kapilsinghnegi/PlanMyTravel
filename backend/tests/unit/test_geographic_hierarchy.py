from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.ai.research.booking.accommodation import rank_and_enrich_hotels
from planmytravel.ai.research.engine import assemble_research
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import InvalidStateTransitionError
from planmytravel.db.base import utcnow
from planmytravel.models.itinerary import ActivityType, EditOperationType
from planmytravel.models.research import ResearchJob, ResearchJobStatus, ResearchResult
from planmytravel.models.trip import Trip, TripStatus
from planmytravel.planning.editor import (
    WorkingActivity,
    WorkingDay,
    WorkingItinerary,
    _recompute_day_travel,
    apply_operations_to_snapshot,
    parse_trip_constraints,
)
from planmytravel.planning.generator import DefaultItineraryGenerator
from planmytravel.planning.geo.distance import DistanceCalculator
from planmytravel.planning.geo.hierarchy import (
    lookup_country,
    normalize_entity_location,
    parse_destination_location,
    resolve_destination_scope,
    sanitize_coordinates,
    split_multi_destinations,
)
from planmytravel.planning.images import ImageEnricher
from planmytravel.planning.interfaces import AttractionCandidate, PlanningConstraints
from planmytravel.planning.zones import classify_geographic_zone, extract_zone_label
from planmytravel.repositories.bookings import TripBookingRepository
from planmytravel.repositories.itinerary import ItineraryRepository
from planmytravel.repositories.research import ResearchResultRepository
from planmytravel.schemas.itinerary import (
    ActivityCreateRequest,
    EditOperationSchema,
)
from planmytravel.schemas.requirements import RequirementsPatch, TripRequirements
from planmytravel.schemas.research import (
    Accommodation,
    Attraction,
    BudgetBreakdownItem,
    BudgetDraft,
    DayTripOption,
    DestinationInsight,
    HotelOption,
    LocalExperience,
    PracticalInfo,
    ResearchDraft,
    ResearchSource,
    RestaurantRecommendation,
    SourceCategory,
    SourceUsage,
    Transportation,
    TransportOption,
)
from planmytravel.services.itinerary_execution import ItineraryExecutor
from planmytravel.services.itinerary_service import ItineraryService
from planmytravel.services.pdf_export_service import render_trip_pdf_bytes
from planmytravel.services.requirements import apply_patch, merge_requirements
from planmytravel.services.trip_service import TripService
from planmytravel.services.trip_snapshot import assemble_trip_snapshot
from tests.conftest import FakeAgent


def _make_source(source_id: str = "s1") -> ResearchSource:
    return ResearchSource(
        id=source_id,
        title="Official Japan Tourism",
        url=f"https://example.org/{source_id}",
        domain="example.org",
        category=SourceCategory.TOURISM,
        retrieved_at=utcnow(),
        section="general",
    )


class TestGeographicHierarchyAndNormalization:
    def test_distinguishes_country_region_city_and_venue(self) -> None:
        country = parse_destination_location("Japan")
        assert country is not None
        assert country.location_type == "country"
        assert country.country_code == "JP"
        assert country.country_name == "Japan"
        assert country.city is None

        region = parse_destination_location("Hokkaido, Japan")
        assert region is not None
        assert region.location_type == "region"
        assert region.admin_region == "Hokkaido"
        assert region.country_code == "JP"

        city = parse_destination_location("Tokyo, Japan")
        assert city is not None
        assert city.location_type == "city"
        assert city.city == "Tokyo"
        assert city.country_code == "JP"

        venue = normalize_entity_location(
            name="Senso-ji Temple",
            location_text="Asakusa",
            geographic_zone="Asakusa",
            address="2-3-1 Asakusa, Taito-ku, Tokyo, Japan",
            parent_destination="Tokyo, Japan",
            latitude=35.7148,
            longitude=139.7967,
            coordinate_source="research_evidence",
            coordinate_confidence="high",
        )
        assert venue.location_type == "venue"
        assert venue.city == "Tokyo"
        assert venue.country_code == "JP"
        assert venue.latitude == pytest.approx(35.7148)
        assert venue.longitude == pytest.approx(139.7967)

    def test_preserves_distinct_ambiguous_same_named_places(self) -> None:
        paris_fr = parse_destination_location("Paris, France")
        paris_tx = parse_destination_location("Paris, Texas")
        assert paris_fr is not None
        assert paris_tx is not None
        assert paris_fr.normalized_name != paris_tx.normalized_name
        assert paris_fr.country_code == "FR"
        assert paris_tx.admin_region == "Texas"
        assert lookup_country("Japan") == ("JP", "Japan")

    def test_preserves_multi_city_order_without_merging(self) -> None:
        parts = split_multi_destinations("Tokyo, Kyoto & Osaka")
        assert [loc.name for loc in parts] == ["Tokyo", "Kyoto", "Osaka"]
        scope = resolve_destination_scope("Tokyo, Kyoto & Osaka")
        assert not scope.requires_specificity

    def test_country_never_promoted_to_central_country_zone(self) -> None:
        assert extract_zone_label(location=None, explicit_zone=None, destination="Japan") == "Japan"
        zone = classify_geographic_zone(
            name="Cultural Highlights",
            description="Explore regional heritage across Japan.",
            location=None,
            explicit_zone=None,
            destination="Japan",
        )
        assert "Central Japan" not in zone.zone_name
        assert "Surroundings" not in zone.zone_name

        # Fallback accommodation area must also avoid "Central Japan"
        _, areas, _ = rank_and_enrich_hotels(
            [],
            areas=[],
            requirements=TripRequirements(destination="Japan"),
            source_map={},
            evidence=None,
            now=utcnow(),
            enricher=ImageEnricher(allow_category_fallback=False),
        )
        assert areas
        assert all("Central Japan" not in area.name for area in areas)

        # Fallback attraction candidates must also avoid "Central Japan"
        executor = ItineraryExecutor.__new__(ItineraryExecutor)
        fallbacks = executor._build_fallback_candidates(
            PlanningConstraints(days_count=3, destination="Japan")
        )
        assert all("Central Japan" not in (c.geographic_zone or "") for c in fallbacks)


class TestCoordinateValidationAndSanitization:
    def test_rejects_null_island_bool_nan_inf_and_out_of_bounds(self) -> None:
        assert DistanceCalculator.is_valid_coordinate(True, 10.0) is False  # type: ignore[arg-type]
        assert DistanceCalculator.is_valid_coordinate(0.0, 0.0) is True
        assert sanitize_coordinates(0.0, 0.0, reject_null_island=True) == (
            None,
            None,
            "unknown",
            "unknown",
        )
        assert sanitize_coordinates(float("nan"), 139.7) == (None, None, "unknown", "unknown")
        assert sanitize_coordinates(35.6, float("inf")) == (None, None, "unknown", "unknown")
        assert sanitize_coordinates(95.0, 139.7) == (None, None, "unknown", "unknown")
        assert sanitize_coordinates(35.6, None) == (None, None, "unknown", "unknown")
        assert sanitize_coordinates(35.6762, 139.6503) == (
            35.6762,
            139.6503,
            "provider",
            "medium",
        )

    def test_schema_validators_preserve_valid_and_drop_null_island(self) -> None:
        att = Attraction(
            name="Meiji Jingu",
            category="Culture",
            description="Shrine",
            latitude=0.0,
            longitude=0.0,
        )
        assert att.latitude is None and att.longitude is None

        with pytest.raises(ValidationError):
            ActivityCreateRequest(
                title="Partial Coords",
                activity_type=ActivityType.ATTRACTION,
                latitude=35.6762,
            )

        with pytest.raises(ValidationError):
            ActivityCreateRequest(
                title="Bool Coords",
                activity_type=ActivityType.ATTRACTION,
                latitude=True,  # type: ignore[arg-type]
                longitude=139.6503,
            )


class TestRequirementsAndResearchPreservation:
    def test_changing_destination_resets_stale_confirmed_cities(self) -> None:
        req = TripRequirements(
            destination="Japan",
            confirmed_destinations=["Tokyo", "Kyoto"],
            destination_scope_mode="multi_region",
        )
        patched = apply_patch(req, RequirementsPatch(destination="Italy"))
        assert patched.destination == "Italy"
        assert patched.confirmed_destinations is None
        assert patched.destination_scope_mode is None

        merged = merge_requirements(
            req, {"destination": "France", "confirmed_destinations": ["Paris", "Lyon"]}
        )
        assert merged.confirmed_destinations == ["Paris", "Lyon"]

    def test_country_research_surfaces_suggestions_without_auto_persisting_and_keeps_coords(
        self,
    ) -> None:
        src = _make_source("s1")
        draft = ResearchDraft(
            destination="Japan",
            overview="Country-wide research across major Japanese cities.",
            highlights=["Tokyo", "Kyoto"],
            insights=[DestinationInsight(title="Rail", detail="JR Pass covers major lines.")],
            attractions=[
                Attraction(
                    name="Senso-ji Temple",
                    category="Culture",
                    description="Historic temple in Asakusa, Tokyo.",
                    location="Asakusa, Tokyo",
                    latitude=35.7148,
                    longitude=139.7967,
                    source_ids=["s1"],
                ),
                Attraction(
                    name="Fushimi Inari Taisha",
                    category="Culture",
                    description="Famous shrine in Kyoto.",
                    location="Fushimi, Kyoto",
                    latitude=0.0,
                    longitude=0.0,
                    source_ids=["s1"],
                ),
            ],
            local_experiences=[
                LocalExperience(
                    name="Nishiki Market Walk",
                    category="Food",
                    description="Kyoto market.",
                    location="Nakagyo, Kyoto",
                    latitude=35.0050,
                    longitude=135.7649,
                    source_ids=["s1"],
                )
            ],
            restaurants=[
                RestaurantRecommendation(
                    name="Kikunoi",
                    area="Higashiyama, Kyoto",
                    description="Kaiseki dining.",
                    latitude=35.0005,
                    longitude=135.7810,
                    source_ids=["s1"],
                )
            ],
            day_trips=[
                DayTripOption(
                    name="Nikko National Park",
                    region="Tochigi",
                    description="Shrines and nature day trip.",
                    latitude=36.7580,
                    longitude=139.5987,
                    source_ids=["s1"],
                )
            ],
            transportation=Transportation(
                overview="Shinkansen links Tokyo and Kyoto.",
                options=[
                    TransportOption(
                        mode="Shinkansen",
                        description="High-speed rail",
                        source_ids=["s1"],
                    )
                ],
            ),
            accommodation=Accommodation(
                overview="Stay near transit hubs.",
                hotels=[
                    HotelOption(
                        name="Park Hotel Tokyo",
                        area="Shiodome, Tokyo",
                        latitude=35.6626,
                        longitude=139.7596,
                        price_per_night=220.0,
                        currency="USD",
                        source_ids=["s1"],
                    )
                ],
            ),
            practical_info=PracticalInfo(),
            budget=BudgetDraft(
                currency="USD",
                breakdown=[BudgetBreakdownItem(category="Food", amount=300.0, currency="USD")],
            ),
            source_usage=[SourceUsage(source_id="s1", section="attractions")],
        )
        req = TripRequirements(destination="Japan", duration_days=5)
        content = assemble_research(draft, [src], req)

        assert content.destination == "Japan"
        assert content.destination_hierarchy is not None
        assert content.destination_hierarchy.location_type == "country"
        assert content.requires_destination_specificity is True
        assert content.confirmed_destinations == []
        suggested_names = {loc.name for loc in content.suggested_destinations}
        assert "Tokyo" in suggested_names
        assert "Kyoto" in suggested_names
        # Requirements remained untouched
        assert req.confirmed_destinations is None

        # Valid coordinates preserved, null island sanitized out
        assert content.attractions[0].latitude == pytest.approx(35.7148)
        assert content.attractions[0].coordinate_source == "research_evidence"
        assert content.attractions[1].latitude is None
        assert content.local_experiences[0].latitude == pytest.approx(35.0050)
        assert content.restaurants[0].latitude == pytest.approx(35.0005)
        assert content.day_trips[0].latitude == pytest.approx(36.7580)
        assert content.accommodation.hotels[0].latitude == pytest.approx(35.6626)


class TestEditorTravelEstimationRegression:
    def test_recompute_day_travel_succeeds_and_clears_stale_distance(self) -> None:
        a1 = WorkingActivity(
            id=uuid.uuid4(),
            order_index=0,
            title="Senso-ji Temple",
            description="Historic temple",
            activity_type=ActivityType.ATTRACTION,
            start_time="09:00",
            end_time="11:00",
            duration_minutes=120,
            location_name="Asakusa",
            location_address=None,
            latitude=35.7148,
            longitude=139.7967,
            cost_amount=0.0,
            currency="USD",
        )
        a2_id = uuid.uuid4()
        a2 = WorkingActivity(
            id=a2_id,
            order_index=1,
            title="Tokyo Skytree",
            description="Observation tower",
            activity_type=ActivityType.ATTRACTION,
            start_time="11:30",
            end_time="13:00",
            duration_minutes=90,
            location_name="Sumida",
            location_address=None,
            latitude=35.7101,
            longitude=139.8107,
            cost_amount=20.0,
            currency="USD",
        )
        day = WorkingDay(
            id=uuid.uuid4(),
            day_number=1,
            date=None,
            title="East Tokyo",
            description=None,
            notes=None,
            activities=[a1, a2],
        )

        # Should not raise TypeError on TravelTimeEstimator.estimate signature
        _recompute_day_travel(day, default_zone="Tokyo, Japan")

        assert a2.metadata.get("travel_from_prev_duration_minutes") is not None
        assert a2.metadata.get("travel_distance_basis") == "estimated_route_from_straight_line"
        est_km = float(a2.metadata["travel_from_prev_distance_km"])
        straight_km = float(a2.metadata["travel_from_prev_straight_line_km"])
        assert straight_km > 0
        assert est_km >= straight_km

        # Clearing coordinates via UPDATE_ACTIVITY clears stale distance metadata
        snap = WorkingItinerary(
            id=uuid.uuid4(),
            trip_id=uuid.uuid4(),
            version_number=1,
            title="Tokyo Plan",
            description=None,
            total_cost=20.0,
            currency="USD",
            days=[day],
        )
        outcome = apply_operations_to_snapshot(
            snap,
            [
                EditOperationSchema(
                    operation_type=EditOperationType.UPDATE_ACTIVITY,
                    activity_id=a2_id,
                    latitude=None,
                    longitude=None,
                )
            ],
            respect_manual_edits=False,
            constraints=PlanningConstraints(days_count=1, destination="Tokyo, Japan"),
        )
        updated_a2 = outcome.after.days[0].activities[1]
        assert updated_a2.latitude is None
        assert updated_a2.longitude is None
        assert "travel_from_prev_distance_km" not in updated_a2.metadata
        assert "travel_from_prev_straight_line_km" not in updated_a2.metadata
        assert updated_a2.metadata.get("travel_distance_basis") == "zone_estimate"


@pytest.mark.asyncio
async def test_itinerary_specificity_gate_and_snapshot_pdf_preservation(
    db_session: AsyncSession, settings: Settings
) -> None:
    trip_service = TripService(
        session=db_session, agent=FakeAgent(turns=[]), settings=settings
    )
    created = await trip_service.create_trip(None)
    trip = await db_session.get(Trip, created.trip.id)
    assert trip is not None
    trip.status = TripStatus.READY_FOR_RESEARCH
    trip.requirements = {
        "destination": "Japan",
        "duration_days": 3,
        "travel_dates": {"precision": "flexible", "description": "Autumn"},
        "departure_location": "Delhi, India",
        "travellers": 2,
        "budget": {"amount": 2000, "currency": "USD", "basis": "total"},
    }
    r_job = ResearchJob(
        trip_id=trip.id,
        status=ResearchJobStatus.COMPLETED,
    )
    db_session.add(r_job)
    await db_session.flush()
    db_session.add(
        ResearchResult(
            trip_id=trip.id,
            job_id=r_job.id,
            schema_version="2.0",
            is_active=True,
            result={
                "destination": "Japan",
                "overview": "Japan guide",
                "highlights": ["Tokyo"],
                "insights": [],
                "attractions": [
                    {
                        "id": "sensoji",
                        "name": "Senso-ji Temple",
                        "category": "Culture",
                        "description": "In Asakusa, Tokyo.",
                        "location": "Asakusa, Tokyo",
                        "latitude": 35.7148,
                        "longitude": 139.7967,
                    },
                    {
                        "id": "skytree",
                        "name": "Tokyo Skytree",
                        "category": "Landmark",
                        "description": "In Sumida, Tokyo.",
                        "location": "Sumida, Tokyo",
                        "latitude": 35.7101,
                        "longitude": 139.8107,
                    },
                ],
                "local_experiences": [],
                "restaurants": [
                    {
                        "name": "Sushi Bar",
                        "area": "Asakusa, Tokyo",
                        "description": "Fresh sushi.",
                        "latitude": 35.7120,
                        "longitude": 139.7950,
                    }
                ],
                "day_trips": [],
                "transportation": {"overview": "Trains", "options": []},
                "accommodation": {
                    "overview": "Central hotels",
                    "hotels": [
                        {
                            "name": "Asakusa Hotel",
                            "area": "Asakusa, Tokyo",
                            "latitude": 35.7130,
                            "longitude": 139.7940,
                            "is_selected": True,
                        }
                    ],
                },
                "practical_info": {},
                "budget": {"currency": "USD", "breakdown": [], "notes": []},
                "sources": [],
                "suggested_destinations": [
                    {
                        "name": "Tokyo",
                        "normalized_name": "Tokyo, Japan",
                        "location_type": "city",
                        "country_code": "JP",
                        "country_name": "Japan",
                        "city": "Tokyo",
                    }
                ],
                "requires_destination_specificity": True,
            },
        )
    )
    await db_session.flush()

    itin_service = ItineraryService(session=db_session, settings=settings)
    with pytest.raises(InvalidStateTransitionError) as exc_info:
        await itin_service.start_generation_job(trip.id, trip.guest_session_id)
    assert exc_info.value.code == "destination_specificity_required"

    # Explicit confirmation unblocks generation cleanly without faking city promotion
    job = await itin_service.start_generation_job(
        trip.id,
        trip.guest_session_id,
        confirmed_destinations=["Tokyo"],
    )
    assert job.trip_id == trip.id
    await db_session.refresh(trip)
    assert (trip.requirements or {}).get("confirmed_destinations") == ["Tokyo"]

    # End-to-end generator + snapshot + PDF preserves coordinates & hierarchy
    constraints = parse_trip_constraints(
        trip.requirements or {},
        research_data={
            "restaurants": [
                {
                    "name": "Sushi Bar",
                    "area": "Asakusa",
                    "latitude": 35.712,
                    "longitude": 139.795,
                }
            ]
        },
    )
    assert constraints.confirmed_destinations == ["Tokyo"]
    candidates = [
        AttractionCandidate(
            id="sensoji",
            name="Senso-ji Temple",
            category="Culture",
            description="Historic temple",
            latitude=35.7148,
            longitude=139.7967,
            geographic_zone="Asakusa",
        ),
        AttractionCandidate(
            id="skytree",
            name="Tokyo Skytree",
            category="Landmark",
            description="Tower",
            latitude=35.7101,
            longitude=139.8107,
            geographic_zone="Sumida",
        ),
    ]
    gen = DefaultItineraryGenerator()
    plan = await gen.generate_itinerary(candidates, constraints)
    assert plan.metadata["destination_hierarchy"]["location_type"] == "country"
    assert plan.metadata["confirmed_destinations"] == ["Tokyo"]

    req_payload = gen.plan_to_create_request(plan)
    created_itin = await itin_service.create_itinerary(
        trip.id, trip.guest_session_id, req_payload
    )
    all_acts = [a for d in created_itin.days for a in d.activities]
    assert any(a.latitude == pytest.approx(35.7148) for a in all_acts)
    assert any(
        a.latitude == pytest.approx(35.712)
        for a in all_acts
        if a.activity_type == ActivityType.MEAL
    )

    snapshot = await assemble_trip_snapshot(
        trip=trip,
        research_repo=ResearchResultRepository(db_session),
        itinerary_repo=ItineraryRepository(db_session),
        booking_repo=TripBookingRepository(db_session),
    )
    assert snapshot.overview.destination_hierarchy is not None
    assert snapshot.overview.destination_hierarchy.location_type == "country"
    assert snapshot.overview.confirmed_destinations == ["Tokyo"]
    assert snapshot.accommodation is not None
    assert snapshot.accommodation.hotels[0].latitude == pytest.approx(35.7130)
    assert snapshot.itinerary is not None
    shared_acts = [a for d in snapshot.itinerary.days for a in d.activities]
    assert any(a.latitude == pytest.approx(35.7148) for a in shared_acts)

    pdf_bytes = render_trip_pdf_bytes(snapshot)
    assert pdf_bytes.startswith(b"%PDF")
