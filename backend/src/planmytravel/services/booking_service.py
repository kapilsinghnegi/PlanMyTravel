"""Booking requirement derivation, idempotent sync, and manual booking management."""

from __future__ import annotations

import datetime as dt
import hashlib
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.auth import RequestIdentity
from planmytravel.core.config import Settings
from planmytravel.core.exceptions import (
    AppError,
    InvalidStateTransitionError,
    NotFoundError,
    TripNotFoundError,
)
from planmytravel.models.booking import (
    BookingCategory,
    BookingPriceFreshness,
    BookingStatus,
    TripBooking,
)
from planmytravel.models.itinerary import ActivityType, Itinerary, ItineraryActivity
from planmytravel.models.trip import Trip
from planmytravel.planning.booking import (
    BookingLink,
    BookingLinkBuilder,
    app_disallowed_hosts,
    classify_external_link_url,
    classify_transport_booking,
    sanitize_external_url,
    validate_external_booking_url,
)
from planmytravel.planning.budget import resolve_stay_parameters
from planmytravel.planning.evidence import (
    build_booking_evidence_refs,
    deduplicate_canonical_sources,
)
from planmytravel.planning.geo.hierarchy import ordered_destination_names
from planmytravel.planning.money import FX_INDICATIVE_DISCLAIMER, FXRateTable
from planmytravel.planning.zones import normalize_place_identity
from planmytravel.repositories.bookings import TripBookingRepository
from planmytravel.repositories.itinerary import ItineraryRepository
from planmytravel.repositories.research import ResearchResultRepository
from planmytravel.repositories.trips import TripRepository
from planmytravel.schemas.booking import (
    BookingAlternativeLink,
    BookingReadinessResponse,
    BookingSyncResponse,
    CreateBookingRequest,
    DeleteBookingResponse,
    TripBookingResponse,
    TripBookingsListResponse,
    UpdateBookingRequest,
)
from planmytravel.schemas.evidence import (
    EvidenceRef,
    EvidenceSource,
)
from planmytravel.schemas.requirements import TripRequirements
from planmytravel.schemas.research import (
    Attraction,
    BookingPriceStatus,
    DataConfidence,
    DayTripOption,
    ExternalLinkSchema,
    FeasibilityStatus,
    HotelOption,
    LocalExperience,
    ResearchContent,
    ResearchSource,
    RouteSupportStatus,
    TransportRouteOption,
)
from planmytravel.services.access import ensure_guest_session_active
from planmytravel.services.booking_readiness import BookingReadinessService
from planmytravel.services.fx_service import build_trip_fx_table
from planmytravel.services.price_freshness import (
    classify_price_freshness,
    effective_booking_price_status,
)

_TICKET_KEYWORDS_RE = re.compile(
    r"\b(?:ticket|tickets|reservation|reserve|book|booking|pass|entry|admission|"
    r"museum|palace|castle|fort|zoo|aquarium|theme\s+park|gallery|show|concert|"
    r"opera|cable\s+car|gondola|observatory|tower|cruise|ferry|safari)\b",
    re.IGNORECASE,
)
_EXPERIENCE_KEYWORDS_RE = re.compile(
    r"\b(?:tour|workshop|class|tasting|cruise|excursion|kayak|snorkel|diving|"
    r"guided|trek|safari|balloon|food\s+walk|boat\s+ride|day\s+trip)\b",
    re.IGNORECASE,
)
_FLIGHT_HINT_RE = re.compile(
    r"\b(?:flight|flights|fly\s+to|airfare|airline)\b",
    re.IGNORECASE,
)
_AIRPORT_TRANSFER_RE = re.compile(
    r"\b(?:airport\s*(?:transfer|shuttle|express|taxi|bus|train|limousine|rail)|"
    r"narita\s+express|n'ex|haruka\s+express|skyliner|limousine\s+bus)\b",
    re.IGNORECASE,
)
_INTERCITY_HINT_RE = re.compile(
    r"\b(?:train|rail|shinkansen|eurostar|amtrak|irctc|tgv|bus|coach|ferry|intercity)\b",
    re.IGNORECASE,
)


def _slug_key(text: str) -> str:
    norm = normalize_place_identity(text) or re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if len(norm) <= 64:
        return norm or "item"
    digest = hashlib.sha256(norm.encode()).hexdigest()[:12]
    return f"{norm[:48]}-{digest}"


def _format_dates_label(req: TripRequirements) -> str | None:
    td = req.travel_dates
    if td is not None:
        if td.start_date and td.end_date:
            return f"{td.start_date.isoformat()} to {td.end_date.isoformat()}"
        if td.start_date:
            return f"From {td.start_date.isoformat()}"
        if td.description:
            return td.description
    if req.duration_days:
        return f"{req.duration_days} day(s)"
    return None


def _source_timestamp(
    source_ids: list[str],
    source_urls: list[str],
    source_map: dict[str, ResearchSource],
    fallback: dt.datetime | None,
) -> tuple[dt.datetime | None, str | None, str | None]:
    for sid in source_ids:
        src = source_map.get(sid)
        if src is not None:
            return src.retrieved_at, src.domain, src.url
    for url in source_urls:
        for src in source_map.values():
            if src.url == url:
                return src.retrieved_at, src.domain, src.url
    first_url = source_urls[0] if source_urls else None
    return fallback, None, first_url


def _filter_links(
    links: list[BookingLink | ExternalLinkSchema],
    *,
    disallowed_hosts: set[str],
) -> list[dict[str, str]]:
    seen_urls: set[str] = set()
    cleaned: list[dict[str, str]] = []
    priority = {"direct_booking": 0, "official_provider": 1, "search_results": 2}
    for link in links:
        safe = sanitize_external_url(getattr(link, "url", None), disallowed_hosts=disallowed_hosts)
        if not safe or safe in seen_urls:
            continue
        canonical_lt = classify_external_link_url(
            safe,
            link_type=getattr(link, "link_type", None),
            provider=getattr(link, "provider", None),
            is_search_link=bool(getattr(link, "is_search_link", False)),
            disallowed_hosts=disallowed_hosts,
        )
        if canonical_lt in ("informational", "unavailable"):
            continue
        seen_urls.add(safe)
        cleaned.append(
            {
                "label": str(getattr(link, "label", "View option"))[:120],
                "url": safe,
                "provider": str(getattr(link, "provider", "Provider"))[:80],
                "link_type": canonical_lt,
            }
        )
    cleaned.sort(key=lambda d: priority.get(d["link_type"], 3))
    return cleaned[:6]


def _pick_primary_link(links: list[dict[str, str]]) -> tuple[str | None, str | None]:
    if not links:
        return None, None
    actionable = [
        item
        for item in links
        if item.get("link_type") in {"direct_booking", "official_provider", "search_results"}
    ]
    if not actionable:
        return None, None
    preferred = next(
        (
            item
            for item in actionable
            if item.get("link_type") in {"direct_booking", "official_provider"}
        ),
        actionable[0],
    )
    return preferred.get("provider"), preferred.get("url")


@dataclass(slots=True)
class _CandidateRequirement:
    sync_key: str
    category: BookingCategory
    title: str
    description: str | None = None
    travel_dates_label: str | None = None
    external_provider_name: str | None = None
    external_booking_url: str | None = None
    alternative_links: list[dict[str, str]] = field(default_factory=list)
    price_amount: float | None = None
    currency: str | None = None
    price_unit: str | None = None
    price_status: BookingPriceFreshness = BookingPriceFreshness.UNAVAILABLE
    price_source_name: str | None = None
    price_source_url: str | None = None
    price_retrieved_at: dt.datetime | None = None
    price_valid_until: dt.datetime | None = None
    price_assumptions: str | None = None
    source_activity_id: uuid.UUID | None = None
    source_accommodation_id: str | None = None


class BookingService:
    """Derive, synchronize, and manage actionable booking items for a trip."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.trips = TripRepository(session)
        self.bookings = TripBookingRepository(session)
        self.itineraries = ItineraryRepository(session)
        self.research = ResearchResultRepository(session)
        self._disallowed_hosts = app_disallowed_hosts(
            settings.frontend_url,
            settings.cors_origin_list,
        )

    async def _owned_trip(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Trip:
        trip = await self.trips.get_for_identity(trip_id, identity, for_update=for_update)
        if trip is None:
            raise TripNotFoundError(f"Trip {trip_id} not found")
        ensure_guest_session_active(trip, self.settings)
        return trip

    def _build_booking_evidence(
        self,
        booking: TripBooking,
        *,
        fresh_status: BookingPriceFreshness,
        safe_primary_url: str | None,
        primary_link_type: str,
        safe_price_url: str | None,
        conv_status: str | None,
        source_map: dict[str, EvidenceSource],
        url_map: dict[str, str],
    ) -> list[EvidenceRef]:
        return build_booking_evidence_refs(
            title=booking.title,
            price_amount=booking.price_amount,
            currency=booking.currency,
            price_status_value=fresh_status.value,
            is_manual=booking.is_manual,
            safe_primary_url=safe_primary_url,
            primary_link_type=primary_link_type,
            safe_price_url=safe_price_url,
            price_source_name=booking.price_source_name,
            price_retrieved_at=booking.price_retrieved_at,
            price_assumptions=booking.price_assumptions,
            external_provider_name=booking.external_provider_name,
            conv_status=conv_status,
            source_map=source_map,
            url_map=url_map,
        )

    def _to_response(
        self,
        booking: TripBooking,
        *,
        now: dt.datetime | None = None,
        target_currency: str | None = None,
        fx_rates: FXRateTable | None = None,
        source_map: dict[str, EvidenceSource] | None = None,
        url_map: dict[str, str] | None = None,
    ) -> TripBookingResponse:
        fresh_status = effective_booking_price_status(booking, now=now, settings=self.settings)
        links: list[BookingAlternativeLink] = []
        for item in booking.alternative_links or []:
            if not isinstance(item, dict):
                continue
            safe = sanitize_external_url(
                item.get("url"),
                disallowed_hosts=self._disallowed_hosts,
            )
            if not safe:
                continue
            canonical_lt = classify_external_link_url(
                safe,
                link_type=item.get("link_type"),
                provider=item.get("provider"),
                disallowed_hosts=self._disallowed_hosts,
            )
            if canonical_lt in ("informational", "unavailable") and not booking.is_manual:
                continue
            links.append(
                BookingAlternativeLink(
                    label=str(item.get("label") or "Open link")[:120],
                    url=safe,
                    provider=str(item.get("provider") or "Provider")[:80],
                    link_type=canonical_lt,
                )
            )
        safe_primary_url = sanitize_external_url(
            booking.external_booking_url,
            disallowed_hosts=self._disallowed_hosts,
        )
        primary_link_type = "unavailable"
        if safe_primary_url:
            primary_link_type = classify_external_link_url(
                safe_primary_url,
                provider=booking.external_provider_name,
                disallowed_hosts=self._disallowed_hosts,
            )
            if primary_link_type in ("informational", "unavailable") and not booking.is_manual:
                safe_primary_url = None
                primary_link_type = "unavailable"
                if links:
                    safe_primary_url = links[0].url
                    primary_link_type = links[0].link_type
        elif links:
            primary_link_type = links[0].link_type
        safe_price_url = sanitize_external_url(
            booking.price_source_url,
            disallowed_hosts=self._disallowed_hosts,
        )

        canon = None
        conv_amt: float | None = None
        disp_curr: str | None = target_currency.upper() if target_currency else None
        fx_rate_val: float | None = None
        fx_rate_date: dt.date | None = None
        fx_provider: str | None = None
        conv_status: str | None = None
        if booking.price_amount is not None and booking.currency:
            if fx_rates is not None and target_currency:
                canon = fx_rates.convert(
                    booking.price_amount,
                    booking.currency,
                    target_currency,
                    unit=booking.price_unit,
                    evidence_status=fresh_status.value,
                )
                conv_amt = (
                    float(canon.converted_amount) if canon.converted_amount is not None else None
                )
                disp_curr = canon.display_currency or disp_curr
                fx_rate_val = float(canon.fx_rate) if canon.fx_rate is not None else None
                fx_rate_date = canon.fx_rate_date
                fx_provider = canon.fx_provider
                conv_status = canon.conversion_status
            elif target_currency and booking.currency.upper() == target_currency.upper():
                conv_amt = float(booking.price_amount)
                disp_curr = target_currency.upper()
                fx_rate_val = 1.0
                fx_provider = "identity"
                conv_status = "not_needed"
            elif target_currency:
                conv_status = "unavailable"

        smap = source_map if source_map is not None else {}
        umap = url_map if url_map is not None else {}
        evidence_refs = self._build_booking_evidence(
            booking,
            fresh_status=fresh_status,
            safe_primary_url=safe_primary_url,
            primary_link_type=primary_link_type,
            safe_price_url=safe_price_url,
            conv_status=conv_status,
            source_map=smap,
            url_map=umap,
        )

        return TripBookingResponse(
            id=booking.id,
            trip_id=booking.trip_id,
            category=BookingCategory(booking.category),
            title=booking.title,
            description=booking.description,
            booking_status=BookingStatus(booking.booking_status),
            is_manual=booking.is_manual,
            needs_review=booking.needs_review,
            review_reason=booking.review_reason,
            travel_dates_label=booking.travel_dates_label,
            external_provider_name=booking.external_provider_name,
            external_booking_url=safe_primary_url,
            primary_link_type=primary_link_type,
            alternative_links=links,
            price_amount=booking.price_amount,
            currency=booking.currency,
            price_unit=booking.price_unit,
            converted_amount=conv_amt,
            display_currency=disp_curr,
            fx_rate=fx_rate_val,
            fx_rate_date=fx_rate_date,
            fx_provider=fx_provider,
            conversion_status=conv_status,
            canonical_money=canon,
            price_status=fresh_status,
            price_source_name=booking.price_source_name,
            price_source_url=safe_price_url,
            price_retrieved_at=booking.price_retrieved_at,
            price_valid_until=booking.price_valid_until,
            price_assumptions=booking.price_assumptions,
            booking_reference=booking.booking_reference,
            user_notes=booking.user_notes,
            source_activity_id=booking.source_activity_id,
            source_accommodation_id=booking.source_accommodation_id,
            evidence_refs=evidence_refs,
            created_at=booking.created_at,
            updated_at=booking.updated_at,
        )

    async def list_bookings(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
    ) -> TripBookingsListResponse:
        trip = await self._owned_trip(trip_id, identity)
        items = await self.bookings.list_for_trip(trip.id)
        now = dt.datetime.now(dt.UTC)
        requirements = self._parse_requirements(trip)
        target_currency = requirements.budget.currency if requirements.budget else None
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=target_currency,
            destination=requirements.destination,
            extra_currencies=[item.currency for item in items if item.currency],
            now=now,
        )
        content = await self._load_active_research(trip.id)
        canon_sources, _ = deduplicate_canonical_sources(content.sources if content else [])
        source_map = {src.id: src for src in canon_sources}
        url_map = {src.url: src.id for src in canon_sources}
        mapped = [
            self._to_response(
                item,
                now=now,
                target_currency=target_currency,
                fx_rates=fx_rates,
                source_map=source_map,
                url_map=url_map,
            )
            for item in items
        ]
        used_sids = {ref.source_id for b in mapped for ref in b.evidence_refs if ref.source_id}
        scoped_sources = [source_map[sid] for sid in used_sids if sid in source_map]
        readiness = BookingReadinessService.calculate(trip.id, items, now=now)
        has_fx = any(b.conversion_status in ("converted", "stale") for b in mapped)
        return TripBookingsListResponse(
            trip_id=trip.id,
            bookings=mapped,
            readiness=readiness,
            sources=scoped_sources,
            fx_disclaimer=FX_INDICATIVE_DISCLAIMER if has_fx else None,
        )

    async def get_readiness(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
    ) -> BookingReadinessResponse:
        trip = await self._owned_trip(trip_id, identity)
        items = await self.bookings.list_for_trip(trip.id)
        return BookingReadinessService.calculate(trip.id, items, now=dt.datetime.now(dt.UTC))

    async def create_manual_booking(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        payload: CreateBookingRequest,
    ) -> TripBookingResponse:
        trip = await self._owned_trip(trip_id, identity, for_update=True)
        external_url = self._validate_user_url(payload.external_booking_url)
        price_url = self._validate_user_url(payload.price_source_url)
        now = dt.datetime.now(dt.UTC)

        price_status = (
            classify_price_freshness(
                price_amount=payload.price_amount,
                raw_status=BookingPriceStatus.ESTIMATED,
                source_url=price_url,
                now=now,
            )
            if payload.price_amount is not None
            else BookingPriceFreshness.UNAVAILABLE
        )

        record = TripBooking(
            trip_id=trip.id,
            category=payload.category.value,
            title=payload.title,
            description=payload.description,
            booking_status=payload.booking_status.value,
            is_manual=True,
            needs_review=False,
            sync_key=None,
            travel_dates_label=payload.travel_dates_label,
            external_provider_name=payload.external_provider_name,
            external_booking_url=external_url,
            alternative_links=[],
            price_amount=payload.price_amount,
            currency=payload.currency,
            price_unit=payload.price_unit,
            price_status=price_status.value,
            price_source_name=payload.price_source_name,
            price_source_url=price_url,
            price_retrieved_at=now if payload.price_amount is not None else None,
            price_assumptions=payload.price_assumptions,
            booking_reference=payload.booking_reference,
            user_notes=payload.user_notes,
        )
        await self.bookings.add(record)
        await self.session.commit()
        await self.session.refresh(record)
        requirements = self._parse_requirements(trip)
        target_currency = requirements.budget.currency if requirements.budget else None
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=target_currency,
            destination=requirements.destination,
            extra_currencies=[record.currency] if record.currency else (),
            now=now,
        )
        return self._to_response(
            record, now=now, target_currency=target_currency, fx_rates=fx_rates
        )

    async def update_booking(
        self,
        trip_id: uuid.UUID,
        booking_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
        payload: UpdateBookingRequest,
    ) -> TripBookingResponse:
        trip = await self._owned_trip(trip_id, identity)
        booking = await self.bookings.get_for_trip(booking_id, trip.id, for_update=True)
        if booking is None:
            raise NotFoundError("Booking item not found")

        fields_set = payload.model_fields_set
        now = dt.datetime.now(dt.UTC)

        if "category" in fields_set and payload.category is not None:
            booking.category = payload.category.value
        if "title" in fields_set and payload.title is not None:
            booking.title = payload.title
        if "description" in fields_set:
            booking.description = payload.description
        if "booking_status" in fields_set and payload.booking_status is not None:
            booking.booking_status = payload.booking_status.value
            if "needs_review" not in fields_set:
                booking.needs_review = False
                booking.review_reason = None
        if "needs_review" in fields_set and payload.needs_review is not None:
            booking.needs_review = payload.needs_review
            if not payload.needs_review:
                booking.review_reason = None
        if "travel_dates_label" in fields_set:
            booking.travel_dates_label = payload.travel_dates_label
        if "external_provider_name" in fields_set:
            booking.external_provider_name = payload.external_provider_name
        if "external_booking_url" in fields_set:
            booking.external_booking_url = self._validate_user_url(payload.external_booking_url)
        if "price_source_url" in fields_set:
            booking.price_source_url = self._validate_user_url(payload.price_source_url)
        if "price_source_name" in fields_set:
            booking.price_source_name = payload.price_source_name
        if "currency" in fields_set:
            booking.currency = payload.currency
        if "price_unit" in fields_set:
            booking.price_unit = payload.price_unit
        if "price_assumptions" in fields_set:
            booking.price_assumptions = payload.price_assumptions
        if "price_amount" in fields_set:
            booking.price_amount = payload.price_amount
            if payload.price_amount is None:
                booking.price_status = BookingPriceFreshness.UNAVAILABLE.value
                booking.price_retrieved_at = None
            else:
                booking.price_retrieved_at = now
                booking.price_status = classify_price_freshness(
                    price_amount=payload.price_amount,
                    raw_status=BookingPriceStatus.ESTIMATED,
                    source_url=booking.price_source_url,
                    retrieved_at=now,
                    now=now,
                ).value
        if "booking_reference" in fields_set:
            booking.booking_reference = payload.booking_reference
        if "user_notes" in fields_set:
            booking.user_notes = payload.user_notes

        await self.session.commit()
        await self.session.refresh(booking)
        requirements = self._parse_requirements(trip)
        target_currency = requirements.budget.currency if requirements.budget else None
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=target_currency,
            destination=requirements.destination,
            extra_currencies=[booking.currency] if booking.currency else (),
            now=now,
        )
        return self._to_response(
            booking, now=now, target_currency=target_currency, fx_rates=fx_rates
        )

    async def delete_booking(
        self,
        trip_id: uuid.UUID,
        booking_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
    ) -> DeleteBookingResponse:
        trip = await self._owned_trip(trip_id, identity)
        booking = await self.bookings.get_for_trip(booking_id, trip.id, for_update=True)
        if booking is None:
            raise NotFoundError("Booking item not found")
        if not booking.is_manual:
            raise InvalidStateTransitionError(
                "Generated booking requirements cannot be deleted. "
                "Mark them as 'not_required' or 'skipped' instead."
            )
        deleted = await self.bookings.delete_for_trip(booking.id, trip.id)
        await self.session.commit()
        return DeleteBookingResponse(id=booking.id, trip_id=trip.id, deleted=deleted)

    async def sync_from_trip(
        self,
        trip_id: uuid.UUID,
        identity: RequestIdentity | uuid.UUID,
    ) -> BookingSyncResponse:
        """Reconcile booking requirements cleanly from trip, research, and itinerary."""
        trip = await self._owned_trip(trip_id, identity, for_update=True)
        now = dt.datetime.now(dt.UTC)

        requirements = self._parse_requirements(trip)
        content = await self._load_active_research(trip.id)
        itinerary = await self.itineraries.get_active_for_trip(trip.id)

        candidates = self._derive_candidates(
            requirements=requirements,
            content=content,
            itinerary=itinerary,
            attraction_selections=getattr(trip, "attraction_selections", None) or {},
            now=now,
        )

        existing_items = await self.bookings.list_for_trip(trip.id)
        by_sync_key: dict[str, TripBooking] = {
            item.sync_key: item for item in existing_items if item.sync_key
        }
        by_activity_id: dict[uuid.UUID, TripBooking] = {
            item.source_activity_id: item
            for item in existing_items
            if item.source_activity_id is not None and not item.is_manual
        }

        created_count = 0
        updated_count = 0
        preserved_booked_count = 0
        matched_ids: set[uuid.UUID] = set()

        for cand in candidates:
            existing = by_sync_key.get(cand.sync_key)
            if existing is None and cand.source_activity_id is not None:
                existing = by_activity_id.get(cand.source_activity_id)

            if existing is None:
                record = TripBooking(
                    trip_id=trip.id,
                    category=cand.category.value,
                    title=cand.title,
                    description=cand.description,
                    booking_status=BookingStatus.PENDING.value,
                    is_manual=False,
                    needs_review=False,
                    sync_key=cand.sync_key,
                    travel_dates_label=cand.travel_dates_label,
                    external_provider_name=cand.external_provider_name,
                    external_booking_url=cand.external_booking_url,
                    alternative_links=cand.alternative_links,
                    price_amount=cand.price_amount,
                    currency=cand.currency,
                    price_unit=cand.price_unit,
                    price_status=cand.price_status.value,
                    price_source_name=cand.price_source_name,
                    price_source_url=cand.price_source_url,
                    price_retrieved_at=cand.price_retrieved_at,
                    price_valid_until=cand.price_valid_until,
                    price_assumptions=cand.price_assumptions,
                    source_activity_id=cand.source_activity_id,
                    source_accommodation_id=cand.source_accommodation_id,
                )
                await self.bookings.add(record)
                created_count += 1
                continue

            matched_ids.add(existing.id)
            if existing.booking_status == BookingStatus.BOOKED.value:
                preserved_booked_count += 1
                changed_reasons: list[str] = []
                if (
                    cand.source_accommodation_id
                    and existing.source_accommodation_id
                    and cand.source_accommodation_id != existing.source_accommodation_id
                ):
                    changed_reasons.append("Selected accommodation option changed in trip plan.")
                if (
                    cand.travel_dates_label
                    and existing.travel_dates_label
                    and cand.travel_dates_label != existing.travel_dates_label
                ):
                    changed_reasons.append("Trip travel dates changed.")
                if changed_reasons:
                    existing.needs_review = True
                    existing.review_reason = " ".join(changed_reasons)[:300]
                if existing.sync_key is None:
                    existing.sync_key = cand.sync_key
                if cand.alternative_links and not existing.alternative_links:
                    existing.alternative_links = cand.alternative_links
                continue

            # Preserve non-booked user status (pending/skipped/not_required), notes & reference.
            existing.category = cand.category.value
            existing.sync_key = cand.sync_key
            existing.title = cand.title
            existing.description = cand.description
            existing.travel_dates_label = cand.travel_dates_label
            existing.external_provider_name = cand.external_provider_name
            existing.external_booking_url = cand.external_booking_url
            existing.alternative_links = cand.alternative_links
            existing.price_amount = cand.price_amount
            existing.currency = cand.currency
            existing.price_unit = cand.price_unit
            existing.price_status = cand.price_status.value
            existing.price_source_name = cand.price_source_name
            existing.price_source_url = cand.price_source_url
            existing.price_retrieved_at = cand.price_retrieved_at
            existing.price_valid_until = cand.price_valid_until
            existing.price_assumptions = cand.price_assumptions
            existing.source_activity_id = cand.source_activity_id
            existing.source_accommodation_id = cand.source_accommodation_id
            existing.needs_review = False
            existing.review_reason = None
            updated_count += 1

        # Preserve synced records whose underlying item disappeared; flag for review.
        for item in existing_items:
            if item.is_manual or item.id in matched_ids:
                continue
            if item.booking_status == BookingStatus.BOOKED.value:
                preserved_booked_count += 1
            if not item.needs_review:
                item.needs_review = True
                item.review_reason = (
                    "The underlying trip activity or requirement was removed or changed."
                )

        await self.session.commit()
        refreshed = await self.bookings.list_for_trip(trip.id)
        readiness = BookingReadinessService.calculate(trip.id, refreshed, now=now)
        target_currency = requirements.budget.currency if requirements.budget else None
        fx_rates = await build_trip_fx_table(
            self.session,
            self.settings,
            target_currency=target_currency,
            destination=requirements.destination,
            extra_currencies=[item.currency for item in refreshed if item.currency],
            now=now,
        )
        canon_sources, _ = deduplicate_canonical_sources(content.sources if content else [])
        source_map = {src.id: src for src in canon_sources}
        url_map = {src.url: src.id for src in canon_sources}
        mapped = [
            self._to_response(
                item,
                now=now,
                target_currency=target_currency,
                fx_rates=fx_rates,
                source_map=source_map,
                url_map=url_map,
            )
            for item in refreshed
        ]
        used_sids = {ref.source_id for b in mapped for ref in b.evidence_refs if ref.source_id}
        scoped_sources = [source_map[sid] for sid in used_sids if sid in source_map]
        has_fx = any(b.conversion_status in ("converted", "stale") for b in mapped)
        return BookingSyncResponse(
            trip_id=trip.id,
            created_count=created_count,
            updated_count=updated_count,
            preserved_booked_count=preserved_booked_count,
            needs_review_count=readiness.needs_review_count,
            bookings=mapped,
            readiness=readiness,
            sources=scoped_sources,
            fx_disclaimer=FX_INDICATIVE_DISCLAIMER if has_fx else None,
        )

    def _validate_user_url(self, raw: str | None) -> str | None:
        if raw is None or not raw.strip():
            return None
        try:
            return validate_external_booking_url(raw, disallowed_hosts=self._disallowed_hosts)
        except ValueError as exc:
            raise AppError(str(exc), code="invalid_booking_url") from exc

    @staticmethod
    def _parse_requirements(trip: Trip) -> TripRequirements:
        try:
            return TripRequirements.model_validate(trip.requirements or {})
        except ValidationError:
            return TripRequirements()

    async def _load_active_research(self, trip_id: uuid.UUID) -> ResearchContent | None:
        record = await self.research.get_active_for_trip(trip_id)
        if record is None or not isinstance(record.result, dict):
            return None
        payload = {**record.result, "sources": record.sources or []}
        payload.setdefault("schema_version", record.schema_version)
        try:
            return ResearchContent.model_validate(payload)
        except ValidationError:
            return None

    def _derive_candidates(
        self,
        *,
        requirements: TripRequirements,
        content: ResearchContent | None,
        itinerary: Itinerary | None,
        attraction_selections: dict[str, Any],
        now: dt.datetime,
    ) -> list[_CandidateRequirement]:
        candidates: list[_CandidateRequirement] = []
        seen_keys: set[str] = set()
        destination = (
            requirements.destination or (content.destination if content else "") or ""
        ).strip()
        origin = (requirements.departure_location or "").strip()
        dates_label = _format_dates_label(requirements)
        source_map = {src.id: src for src in content.sources} if content else {}
        research_ts = content.last_researched_at if content else None
        trip_currency = (
            (requirements.budget.currency if requirements.budget else None)
            or (content.budget.currency if content else None)
            or "USD"
        )

        def add_candidate(cand: _CandidateRequirement) -> None:
            if cand.sync_key in seen_keys:
                return
            seen_keys.add(cand.sync_key)
            candidates.append(cand)

        # 1. Accommodation (only when trip includes an overnight stay)
        td = requirements.travel_dates
        stay = resolve_stay_parameters(
            days=requirements.duration_days,
            start_date=td.start_date if td else None,
            end_date=td.end_date if td else None,
            explicit_nights=requirements.duration_nights,
            travellers=requirements.travellers,
            explicit_rooms=requirements.rooms,
        )
        hotels = content.accommodation.hotels if content else []
        is_overnight = (
            (requirements.duration_days or 0) > 1
            or (requirements.duration_nights or 0) >= 1
            or bool(td and td.start_date and td.end_date and td.end_date > td.start_date)
            or bool(requirements.accommodation_preference)
            or any(h.is_selected for h in hotels)
        )
        stay_cities = ordered_destination_names(destination, requirements.confirmed_destinations)
        is_multi_city_stay = len(stay_cities) >= 2
        if is_overnight and is_multi_city_stay:
            # Never assume one hotel covers an entire multi-city trip.
            checkin = td.start_date if td else None
            checkout = td.end_date if td else None
            total_nights = max(1, stay.nights)
            num_cities = len(stay_cities)
            base_nights = total_nights // num_cities
            rem_nights = total_nights % num_cities
            for c_idx, city in enumerate(stay_cities):
                city_nights = base_nights + (1 if c_idx < rem_nights else 0)
                city_re = re.compile(rf"(?<![a-z0-9]){re.escape(city.lower())}(?![a-z0-9])")

                def _hotel_in_city(h: HotelOption, pat: re.Pattern[str] = city_re) -> bool:
                    haystack = (
                        f"{h.name} {h.area or ''} {h.address or ''} {h.description or ''}".lower()
                    )
                    return bool(pat.search(haystack))

                city_hotel: HotelOption | None = next(
                    (h for h in hotels if h.is_selected and _hotel_in_city(h)),
                    None,
                )
                if city_hotel is None:
                    city_hotel = next((h for h in hotels if _hotel_in_city(h)), None)
                nights_note = (
                    f"Approx. {city_nights} night(s) (confirm exact dates per city)"
                    if city_nights > 0
                    else "Confirm nights for this city"
                )
                stay_key = f"accommodation:{_slug_key(city)}"
                if city_hotel is not None:
                    raw_links: list[BookingLink | ExternalLinkSchema] = list(
                        city_hotel.booking_links
                    )
                    if not raw_links or city_hotel.listing_url:
                        raw_links.extend(
                            BookingLinkBuilder.hotel_search_links(
                                destination=city,
                                hotel_name=city_hotel.name,
                                area=city_hotel.area,
                                checkin=checkin,
                                checkout=checkout,
                                guests=stay.travellers,
                                rooms=stay.rooms,
                                listing_url=city_hotel.listing_url,
                                provider_name=city_hotel.provider or city_hotel.source_name,
                                tier=city_hotel.tier.value if city_hotel.tier else None,
                            )
                        )
                    alt_links = _filter_links(raw_links, disallowed_hosts=self._disallowed_hosts)
                    provider_name, primary_url = _pick_primary_link(alt_links)
                    price_amt = city_hotel.price_per_night
                    ret_at, src_domain, src_url = _source_timestamp(
                        city_hotel.source_ids,
                        city_hotel.source_urls,
                        source_map,
                        city_hotel.last_checked_at or research_ts,
                    )
                    effective_src_url = sanitize_external_url(
                        city_hotel.listing_url or src_url,
                        disallowed_hosts=self._disallowed_hosts,
                    )
                    fresh = classify_price_freshness(
                        price_amount=price_amt,
                        raw_status=city_hotel.price_status,
                        confidence=city_hotel.confidence_status,
                        retrieved_at=ret_at,
                        source_url=effective_src_url,
                        now=now,
                        verified_max_age_days=self.settings.booking_verified_price_max_age_days,
                        estimated_max_age_days=self.settings.research_evidence_max_age_days,
                    )
                    acc_title = (
                        f"Stay in {city}: {city_hotel.name}"
                        if city_hotel.is_selected
                        else f"Accommodation in {city} (e.g. {city_hotel.name})"
                    )
                    add_candidate(
                        _CandidateRequirement(
                            sync_key=stay_key,
                            category=BookingCategory.ACCOMMODATION,
                            title=acc_title[:255],
                            description=(
                                f"{nights_note}, {stay.rooms} room(s) for "
                                f"{stay.travellers} traveller(s)."
                            ),
                            travel_dates_label=dates_label,
                            external_provider_name=provider_name,
                            external_booking_url=primary_url,
                            alternative_links=alt_links,
                            price_amount=price_amt,
                            currency=city_hotel.currency,
                            price_unit="per room / night" if price_amt is not None else None,
                            price_status=fresh,
                            price_source_name=(
                                city_hotel.source_name or city_hotel.provider or src_domain
                            ),
                            price_source_url=effective_src_url,
                            price_retrieved_at=ret_at,
                            price_assumptions=nights_note,
                            source_accommodation_id=city_hotel.id or city_hotel.name,
                        )
                    )
                else:
                    alt_links = _filter_links(
                        BookingLinkBuilder.hotel_search_links(
                            destination=city,
                            checkin=checkin,
                            checkout=checkout,
                            guests=stay.travellers,
                            rooms=stay.rooms,
                        ),
                        disallowed_hosts=self._disallowed_hosts,
                    )
                    provider_name, primary_url = _pick_primary_link(alt_links)
                    add_candidate(
                        _CandidateRequirement(
                            sync_key=stay_key,
                            category=BookingCategory.ACCOMMODATION,
                            title=f"Accommodation in {city}"[:255],
                            description=(
                                f"{nights_note}, {stay.rooms} room(s) for "
                                f"{stay.travellers} traveller(s)."
                            ),
                            travel_dates_label=dates_label,
                            external_provider_name=provider_name,
                            external_booking_url=primary_url,
                            alternative_links=alt_links,
                            price_status=BookingPriceFreshness.UNAVAILABLE,
                            price_assumptions=nights_note,
                        )
                    )
        elif is_overnight and destination:
            selected_hotel: HotelOption | None = next((h for h in hotels if h.is_selected), None)
            if selected_hotel is None and hotels:
                selected_hotel = hotels[0]

            checkin = td.start_date if td else None
            checkout = td.end_date if td else None
            if selected_hotel is not None:
                raw_links: list[BookingLink | ExternalLinkSchema] = list(
                    selected_hotel.booking_links
                )
                if not raw_links or selected_hotel.listing_url:
                    raw_links.extend(
                        BookingLinkBuilder.hotel_search_links(
                            destination=destination,
                            hotel_name=selected_hotel.name,
                            area=selected_hotel.area,
                            checkin=checkin,
                            checkout=checkout,
                            guests=stay.travellers,
                            rooms=stay.rooms,
                            listing_url=selected_hotel.listing_url,
                            provider_name=selected_hotel.provider or selected_hotel.source_name,
                            tier=selected_hotel.tier.value if selected_hotel.tier else None,
                        )
                    )
                alt_links = _filter_links(raw_links, disallowed_hosts=self._disallowed_hosts)
                provider_name, primary_url = _pick_primary_link(alt_links)

                price_amt = selected_hotel.total_stay_price or selected_hotel.price_per_night
                price_unit = (
                    f"total ({stay.nights} night{'s' if stay.nights != 1 else ''}, "
                    f"{stay.rooms} room{'s' if stay.rooms != 1 else ''})"
                    if selected_hotel.total_stay_price is not None
                    else "per room / night"
                )
                ret_at, src_domain, src_url = _source_timestamp(
                    selected_hotel.source_ids,
                    selected_hotel.source_urls,
                    source_map,
                    selected_hotel.last_checked_at or research_ts,
                )
                effective_src_url = sanitize_external_url(
                    selected_hotel.listing_url or src_url,
                    disallowed_hosts=self._disallowed_hosts,
                )
                fresh = classify_price_freshness(
                    price_amount=price_amt,
                    raw_status=selected_hotel.price_status,
                    confidence=selected_hotel.confidence_status,
                    retrieved_at=ret_at,
                    source_url=effective_src_url,
                    now=now,
                    verified_max_age_days=self.settings.booking_verified_price_max_age_days,
                    estimated_max_age_days=self.settings.research_evidence_max_age_days,
                )
                acc_title = (
                    f"Stay: {selected_hotel.name}"
                    if selected_hotel.is_selected
                    else f"Accommodation in {destination} (e.g. {selected_hotel.name})"
                )
                add_candidate(
                    _CandidateRequirement(
                        sync_key="accommodation:primary",
                        category=BookingCategory.ACCOMMODATION,
                        title=acc_title[:255],
                        description=(
                            f"{stay.nights} night(s), {stay.rooms} room(s) for "
                            f"{stay.travellers} traveller(s)."
                        ),
                        travel_dates_label=dates_label,
                        external_provider_name=provider_name,
                        external_booking_url=primary_url,
                        alternative_links=alt_links,
                        price_amount=price_amt,
                        currency=selected_hotel.currency,
                        price_unit=price_unit if price_amt is not None else None,
                        price_status=fresh,
                        price_source_name=(
                            selected_hotel.source_name or selected_hotel.provider or src_domain
                        ),
                        price_source_url=effective_src_url,
                        price_retrieved_at=ret_at,
                        price_assumptions=(
                            "; ".join(stay.assumptions)
                            if stay.assumptions
                            else selected_hotel.price_note
                        ),
                        source_accommodation_id=selected_hotel.id or selected_hotel.name,
                    )
                )
            else:
                alt_links = _filter_links(
                    BookingLinkBuilder.hotel_search_links(
                        destination=destination,
                        checkin=checkin,
                        checkout=checkout,
                        guests=stay.travellers,
                        rooms=stay.rooms,
                    ),
                    disallowed_hosts=self._disallowed_hosts,
                )
                provider_name, primary_url = _pick_primary_link(alt_links)
                add_candidate(
                    _CandidateRequirement(
                        sync_key="accommodation:primary",
                        category=BookingCategory.ACCOMMODATION,
                        title=f"Accommodation in {destination}"[:255],
                        description=(
                            f"{stay.nights} night(s), {stay.rooms} room(s) for "
                            f"{stay.travellers} traveller(s)."
                        ),
                        travel_dates_label=dates_label,
                        external_provider_name=provider_name,
                        external_booking_url=primary_url,
                        alternative_links=alt_links,
                        price_status=BookingPriceFreshness.UNAVAILABLE,
                        price_assumptions="; ".join(stay.assumptions) if stay.assumptions else None,
                    )
                )

        # 2. Flights, Intercity / Rail, Airport Transfers & Local Transport
        routes = [
            r
            for r in (content.transportation.routes if content else [])
            if r.feasibility_status != FeasibilityStatus.INFEASIBLE
        ]
        flight_routes = [
            r
            for r in routes
            if ("flight" in r.mode.lower() or "air" in r.mode.lower())
            and not _AIRPORT_TRANSFER_RE.search(
                f"{r.mode} {r.departure_location or ''} {r.arrival_location or ''}"
            )
        ]
        surface_routes = [
            r
            for r in routes
            if r not in flight_routes
            and not (
                r.route_support_status == RouteSupportStatus.UNAVAILABLE
                and not r.is_selected
                and r.price_amount is None
            )
        ]

        activities_all: list[tuple[int, ItineraryActivity]] = []
        if itinerary is not None:
            for day in sorted(itinerary.days or [], key=lambda d: d.day_number):
                for act in sorted(day.activities or [], key=lambda a: a.order_index):
                    activities_all.append((day.day_number, act))

        itinerary_flight_acts = [
            (dn, a)
            for dn, a in activities_all
            if a.activity_type == ActivityType.TRANSPORT
            and _FLIGHT_HINT_RE.search(a.title)
            and not _AIRPORT_TRANSFER_RE.search(f"{a.title} {a.description or ''}")
        ]

        travel_date_start = td.start_date if td else None
        mentions_flights = bool(
            flight_routes
            or itinerary_flight_acts
            or _FLIGHT_HINT_RE.search(
                " ".join(
                    [
                        requirements.travel_style or "",
                        " ".join(requirements.special_requirements or []),
                        content.transportation.overview if content else "",
                    ]
                )
            )
        )
        flight_destination = stay_cities[0] if stay_cities else destination
        if (
            origin
            and flight_destination
            and origin.lower() != flight_destination.lower()
            and mentions_flights
        ):
            chosen_flight: TransportRouteOption | None = next(
                (r for r in flight_routes if r.is_selected), None
            )
            if chosen_flight is None and flight_routes:
                chosen_flight = flight_routes[0]

            if chosen_flight is not None:
                raw_fl_links: list[BookingLink | ExternalLinkSchema] = list(
                    chosen_flight.booking_links
                )
                if not raw_fl_links:
                    raw_fl_links.extend(
                        BookingLinkBuilder.transport_route_links(
                            origin=chosen_flight.departure_location or origin,
                            destination=chosen_flight.arrival_location or flight_destination,
                            mode="flight",
                            travel_date=travel_date_start,
                            listing_url=chosen_flight.listing_url,
                            provider_name=chosen_flight.operator,
                        )
                    )
                alt_links = _filter_links(raw_fl_links, disallowed_hosts=self._disallowed_hosts)
                prov, p_url = _pick_primary_link(alt_links)
                ret_at, src_domain, src_url = _source_timestamp(
                    chosen_flight.source_ids,
                    chosen_flight.source_urls,
                    source_map,
                    chosen_flight.last_researched_at or research_ts,
                )
                eff_src = sanitize_external_url(
                    chosen_flight.listing_url or src_url,
                    disallowed_hosts=self._disallowed_hosts,
                )
                fresh = classify_price_freshness(
                    price_amount=chosen_flight.price_amount,
                    raw_status=chosen_flight.price_status,
                    confidence=chosen_flight.confidence_status,
                    retrieved_at=ret_at,
                    source_url=eff_src,
                    now=now,
                    verified_max_age_days=self.settings.booking_verified_price_max_age_days,
                    estimated_max_age_days=self.settings.research_evidence_max_age_days,
                )
                op_note = f" ({chosen_flight.operator})" if chosen_flight.operator else ""
                arr_label = chosen_flight.arrival_location or flight_destination
                add_candidate(
                    _CandidateRequirement(
                        sync_key=f"flights:{_slug_key(origin)}->{_slug_key(arr_label)}",
                        category=BookingCategory.FLIGHTS,
                        title=f"Flights: {origin} to {arr_label}{op_note}"[:255],
                        description=chosen_flight.duration_note or chosen_flight.price_note,
                        travel_dates_label=dates_label,
                        external_provider_name=prov,
                        external_booking_url=p_url,
                        alternative_links=alt_links,
                        price_amount=chosen_flight.price_amount,
                        currency=chosen_flight.price_currency,
                        price_unit=chosen_flight.price_scope.value.replace("_", " ")
                        if chosen_flight.price_amount is not None
                        else None,
                        price_status=fresh,
                        price_source_name=chosen_flight.operator or src_domain,
                        price_source_url=eff_src,
                        price_retrieved_at=ret_at,
                        price_assumptions=chosen_flight.price_note,
                        source_activity_id=itinerary_flight_acts[0][1].id
                        if itinerary_flight_acts
                        else None,
                    )
                )
            else:
                alt_links = _filter_links(
                    BookingLinkBuilder.transport_route_links(
                        origin=origin,
                        destination=flight_destination,
                        mode="flight",
                        travel_date=travel_date_start,
                    ),
                    disallowed_hosts=self._disallowed_hosts,
                )
                prov, p_url = _pick_primary_link(alt_links)
                add_candidate(
                    _CandidateRequirement(
                        sync_key=f"flights:{_slug_key(origin)}->{_slug_key(flight_destination)}",
                        category=BookingCategory.FLIGHTS,
                        title=f"Flights: {origin} to {flight_destination}"[:255],
                        description=(
                            f"Round-trip / multi-leg flights for {stay.travellers} traveller(s)."
                        ),
                        travel_dates_label=dates_label,
                        external_provider_name=prov,
                        external_booking_url=p_url,
                        alternative_links=alt_links,
                        price_status=BookingPriceFreshness.UNAVAILABLE,
                    )
                )

        # Intercity, rail, airport transfer, and surface routes (deduplicated cleanly)
        selected_surface = [r for r in surface_routes if r.is_selected]
        for route in selected_surface or surface_routes[:2]:
            dep = (route.departure_location or origin or "").strip()
            arr = (route.arrival_location or destination or "").strip()
            if not arr:
                continue
            mode_norm = (
                "train"
                if any(k in route.mode.lower() for k in ("train", "rail"))
                else route.mode.lower()
            )
            route_label = f"{dep} to {arr}" if dep else arr
            transport_cat = BookingCategory(
                classify_transport_booking(
                    route_label,
                    mode=route.mode,
                    description=route.duration_note or route.operator or route.price_note,
                )
            )
            route_key = (
                f"{transport_cat.value}:{_slug_key(mode_norm)}:{_slug_key(dep)}->{_slug_key(arr)}"
            )
            raw_r_links: list[BookingLink | ExternalLinkSchema] = list(route.booking_links)
            if not raw_r_links:
                raw_r_links.extend(
                    BookingLinkBuilder.transport_route_links(
                        origin=dep or None,
                        destination=arr,
                        mode=route.mode,
                        travel_date=travel_date_start,
                        listing_url=route.listing_url,
                        provider_name=route.operator,
                    )
                )
            alt_links = _filter_links(raw_r_links, disallowed_hosts=self._disallowed_hosts)
            prov, p_url = _pick_primary_link(alt_links)
            ret_at, src_domain, src_url = _source_timestamp(
                route.source_ids,
                route.source_urls,
                source_map,
                route.last_researched_at or research_ts,
            )
            eff_src = sanitize_external_url(
                route.listing_url or src_url,
                disallowed_hosts=self._disallowed_hosts,
            )
            fresh = classify_price_freshness(
                price_amount=route.price_amount,
                raw_status=route.price_status,
                confidence=route.confidence_status,
                retrieved_at=ret_at,
                source_url=eff_src,
                now=now,
                verified_max_age_days=self.settings.booking_verified_price_max_age_days,
                estimated_max_age_days=self.settings.research_evidence_max_age_days,
            )
            add_candidate(
                _CandidateRequirement(
                    sync_key=route_key,
                    category=transport_cat,
                    title=f"{route.mode.title()}: {route_label}"[:255],
                    description=route.duration_note or route.operator or route.price_note,
                    travel_dates_label=dates_label,
                    external_provider_name=prov,
                    external_booking_url=p_url,
                    alternative_links=alt_links,
                    price_amount=route.price_amount,
                    currency=route.price_currency,
                    price_unit=route.price_scope.value.replace("_", " ")
                    if route.price_amount is not None
                    else None,
                    price_status=fresh,
                    price_source_name=route.operator or src_domain,
                    price_source_url=eff_src,
                    price_retrieved_at=ret_at,
                    price_assumptions=route.price_note,
                )
            )

        # Researched airport transfers & actionable transfer options
        transfers_list = list(content.transportation.transfers or []) if content else []
        for tr in transfers_list:
            tr_cat_str = classify_transport_booking(
                tr.name,
                mode=tr.route,
                description=tr.description,
                transfer_category=tr.transfer_category,
            )
            # Only create transfer bookings when researched with pricing or airport transfer
            if tr_cat_str != BookingCategory.AIRPORT_TRANSFERS.value and tr.price_amount is None:
                continue
            tr_cat = BookingCategory(tr_cat_str)
            alt_links = _filter_links(
                list(tr.booking_links or []),
                disallowed_hosts=self._disallowed_hosts,
            )
            prov, p_url = _pick_primary_link(alt_links)
            ret_at, src_domain, src_url = _source_timestamp(
                [],
                tr.source_urls,
                source_map,
                tr.last_researched_at or research_ts,
            )
            eff_src = sanitize_external_url(src_url, disallowed_hosts=self._disallowed_hosts)
            fresh = classify_price_freshness(
                price_amount=tr.price_amount,
                raw_status=tr.price_status,
                confidence=None,
                retrieved_at=ret_at,
                source_url=eff_src,
                now=now,
                verified_max_age_days=self.settings.booking_verified_price_max_age_days,
                estimated_max_age_days=self.settings.research_evidence_max_age_days,
            )
            add_candidate(
                _CandidateRequirement(
                    sync_key=f"{tr_cat.value}:transfer:{_slug_key(tr.name)}",
                    category=tr_cat,
                    title=tr.name[:255],
                    description=tr.duration_note or tr.description or tr.price_note,
                    travel_dates_label=dates_label,
                    external_provider_name=prov,
                    external_booking_url=p_url,
                    alternative_links=alt_links,
                    price_amount=tr.price_amount,
                    currency=tr.price_currency,
                    price_unit=tr.price_scope.value.replace("_", " ")
                    if tr.price_amount is not None
                    else None,
                    price_status=fresh,
                    price_source_name=tr.provider or src_domain,
                    price_source_url=eff_src,
                    price_retrieved_at=ret_at,
                    price_assumptions=tr.price_note,
                )
            )

        for dn, act in activities_all:
            if act.activity_type != ActivityType.TRANSPORT:
                continue
            act_text = f"{act.title} {act.description or ''}"
            is_airport = bool(_AIRPORT_TRANSFER_RE.search(act_text))
            if _FLIGHT_HINT_RE.search(act.title) and not is_airport:
                continue
            if not (is_airport or _INTERCITY_HINT_RE.search(act_text)):
                continue
            act_cat = BookingCategory(
                classify_transport_booking(act.title, description=act.description)
            )
            link_list = (
                BookingLinkBuilder.transfer_links(
                    origin=origin or act.location_name,
                    destination=destination or act.location_name or act.title,
                    transfer_type="airport_transfer",
                )
                if act_cat == BookingCategory.AIRPORT_TRANSFERS
                else BookingLinkBuilder.transport_route_links(
                    origin=origin or None,
                    destination=act.location_name or destination or act.title,
                    mode=act.title,
                    travel_date=travel_date_start,
                )
            )
            alt_links = _filter_links(link_list, disallowed_hosts=self._disallowed_hosts)
            prov, p_url = _pick_primary_link(alt_links)
            add_candidate(
                _CandidateRequirement(
                    sync_key=f"{act_cat.value}:act:{_slug_key(act.title)}",
                    category=act_cat,
                    title=act.title[:255],
                    description=act.description,
                    travel_dates_label=(
                        f"Day {dn}" + (f" ({act.start_time})" if act.start_time else "")
                    ),
                    external_provider_name=prov,
                    external_booking_url=p_url,
                    alternative_links=alt_links,
                    price_amount=act.cost_amount,
                    currency=act.currency or trip_currency if act.cost_amount is not None else None,
                    price_unit="estimated" if act.cost_amount is not None else None,
                    price_status=(
                        BookingPriceFreshness.ESTIMATED
                        if act.cost_amount is not None
                        else BookingPriceFreshness.UNAVAILABLE
                    ),
                    source_activity_id=act.id,
                )
            )

        # 4. Attractions & 5. Experiences (only when reservations/tickets are relevant)
        research_attractions: dict[str, Attraction] = {}
        research_experiences: dict[str, LocalExperience | DayTripOption] = {}
        if content is not None:
            for attr in content.attractions:
                research_attractions[normalize_place_identity(attr.name)] = attr
            for exp in content.local_experiences:
                research_experiences[normalize_place_identity(exp.name)] = exp
            for dt_opt in content.day_trips:
                research_experiences[normalize_place_identity(dt_opt.name)] = dt_opt

        if activities_all:
            for dn, act in activities_all:
                if act.activity_type not in {ActivityType.ATTRACTION, ActivityType.ACTIVITY}:
                    continue
                norm_title = normalize_place_identity(act.title)
                matched_attr = research_attractions.get(norm_title)
                matched_exp = research_experiences.get(norm_title)
                text_blob = f"{act.title} {act.description or ''}"
                has_paid_cost = (
                    (act.cost_amount is not None and act.cost_amount > 0)
                    or (
                        matched_attr is not None
                        and matched_attr.price_amount is not None
                        and matched_attr.price_amount > 0
                    )
                    or (
                        matched_exp is not None
                        and matched_exp.price_amount is not None
                        and matched_exp.price_amount > 0
                    )
                )
                if act.activity_type == ActivityType.ATTRACTION:
                    is_relevant = has_paid_cost or bool(_TICKET_KEYWORDS_RE.search(text_blob))
                    cat = BookingCategory.ATTRACTIONS
                    key_prefix = "attraction"
                else:
                    is_relevant = (
                        has_paid_cost
                        or bool(
                            _EXPERIENCE_KEYWORDS_RE.search(text_blob)
                            or _TICKET_KEYWORDS_RE.search(text_blob)
                        )
                        or matched_exp is not None
                    )
                    cat = BookingCategory.EXPERIENCES
                    key_prefix = "experience"

                if not is_relevant:
                    continue

                matched_research: Attraction | LocalExperience | DayTripOption | None = (
                    matched_attr or matched_exp
                )
                raw_links: list[BookingLink | ExternalLinkSchema] = (
                    list(matched_research.booking_links) if matched_research else []
                )
                if not raw_links:
                    official_url = (
                        matched_research.source_urls[0]
                        if matched_research and getattr(matched_research, "source_urls", None)
                        else None
                    )
                    raw_links.extend(
                        BookingLinkBuilder.experience_links(
                            name=act.title,
                            destination=destination or act.location_name or "",
                            official_url=official_url,
                            category=cat.value,
                        )
                    )
                alt_links = _filter_links(raw_links, disallowed_hosts=self._disallowed_hosts)
                prov, p_url = _pick_primary_link(alt_links)

                price_amt = act.cost_amount
                raw_status: BookingPriceStatus | None = None
                confidence: DataConfidence | None = None
                ret_at = research_ts
                src_domain: str | None = None
                src_url: str | None = None
                if matched_research is not None:
                    if price_amt is None:
                        price_amt = matched_research.price_amount
                    confidence = matched_research.confidence_status
                    ret_at, src_domain, src_url = _source_timestamp(
                        matched_research.source_ids,
                        getattr(matched_research, "source_urls", []) or [],
                        source_map,
                        getattr(matched_research, "last_researched_at", None) or research_ts,
                    )
                eff_src = sanitize_external_url(src_url, disallowed_hosts=self._disallowed_hosts)
                fresh = classify_price_freshness(
                    price_amount=price_amt,
                    raw_status=raw_status or BookingPriceStatus.ESTIMATED,
                    confidence=confidence,
                    retrieved_at=ret_at,
                    source_url=eff_src,
                    now=now,
                    verified_max_age_days=self.settings.booking_verified_price_max_age_days,
                    estimated_max_age_days=self.settings.research_evidence_max_age_days,
                )
                add_candidate(
                    _CandidateRequirement(
                        sync_key=f"{key_prefix}:{_slug_key(act.title)}",
                        category=cat,
                        title=act.title[:255],
                        description=act.description or act.location_name,
                        travel_dates_label=(
                            f"Day {dn}" + (f" · {act.start_time}" if act.start_time else "")
                        ),
                        external_provider_name=prov,
                        external_booking_url=p_url,
                        alternative_links=alt_links,
                        price_amount=price_amt,
                        currency=(
                            act.currency
                            or (matched_research.price_currency if matched_research else None)
                            or trip_currency
                        )
                        if price_amt is not None
                        else None,
                        price_unit="per person" if price_amt is not None else None,
                        price_status=fresh,
                        price_source_name=src_domain,
                        price_source_url=eff_src,
                        price_retrieved_at=ret_at,
                        price_assumptions=(
                            matched_research.price_note if matched_research else None
                        ),
                        source_activity_id=act.id,
                    )
                )
        elif content is not None:
            # Before itinerary generation, check explicitly shortlisted paid/bookable attractions.
            selected_names = {
                normalize_place_identity(str(v.get("name") or k))
                for k, v in attraction_selections.items()
                if isinstance(v, dict) and v.get("state") in {"must_visit", "selected"}
            }
            for attr in content.attractions:
                norm_name = normalize_place_identity(attr.name)
                if selected_names and norm_name not in selected_names:
                    continue
                if not (
                    (attr.price_amount and attr.price_amount > 0)
                    or _TICKET_KEYWORDS_RE.search(f"{attr.name} {attr.description}")
                ):
                    continue
                raw_links = list(attr.booking_links) or BookingLinkBuilder.experience_links(
                    name=attr.name,
                    destination=destination or attr.location or "",
                    official_url=attr.source_urls[0] if attr.source_urls else None,
                    category=attr.category,
                )
                alt_links = _filter_links(raw_links, disallowed_hosts=self._disallowed_hosts)
                prov, p_url = _pick_primary_link(alt_links)
                ret_at, src_domain, src_url = _source_timestamp(
                    attr.source_ids,
                    attr.source_urls,
                    source_map,
                    attr.last_researched_at or research_ts,
                )
                eff_src = sanitize_external_url(src_url, disallowed_hosts=self._disallowed_hosts)
                fresh = classify_price_freshness(
                    price_amount=attr.price_amount,
                    raw_status=BookingPriceStatus.ESTIMATED,
                    confidence=attr.confidence_status,
                    retrieved_at=ret_at,
                    source_url=eff_src,
                    now=now,
                    verified_max_age_days=self.settings.booking_verified_price_max_age_days,
                    estimated_max_age_days=self.settings.research_evidence_max_age_days,
                )
                add_candidate(
                    _CandidateRequirement(
                        sync_key=f"attraction:{_slug_key(attr.name)}",
                        category=BookingCategory.ATTRACTIONS,
                        title=attr.name[:255],
                        description=attr.description,
                        travel_dates_label=dates_label,
                        external_provider_name=prov,
                        external_booking_url=p_url,
                        alternative_links=alt_links,
                        price_amount=attr.price_amount,
                        currency=(attr.price_currency or trip_currency)
                        if attr.price_amount is not None
                        else None,
                        price_unit="per person" if attr.price_amount is not None else None,
                        price_status=fresh,
                        price_source_name=src_domain,
                        price_source_url=eff_src,
                        price_retrieved_at=ret_at,
                        price_assumptions=attr.price_note,
                    )
                )

        return candidates


__all__ = ["BookingService"]
