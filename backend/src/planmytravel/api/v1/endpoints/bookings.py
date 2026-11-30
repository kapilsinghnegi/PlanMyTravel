"""API routes for trip booking readiness and external booking tracking."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, Response, status

from planmytravel.api.deps import (
    BookingServiceDep,
    CurrentIdentity,
    RateLimiterDep,
    SettingsDep,
)
from planmytravel.schemas.booking import (
    BookingReadinessResponse,
    BookingSyncResponse,
    CreateBookingRequest,
    DeleteBookingResponse,
    TripBookingResponse,
    TripBookingsListResponse,
    UpdateBookingRequest,
)

router = APIRouter(prefix="/trips/{trip_id}", tags=["bookings"])


@router.get("/bookings", response_model=TripBookingsListResponse)
async def list_trip_bookings(
    trip_id: uuid.UUID,
    identity: CurrentIdentity,
    service: BookingServiceDep,
) -> TripBookingsListResponse:
    """List persisted booking requirements, statuses, and readiness for the owned trip."""
    return await service.list_bookings(trip_id, identity)


@router.post("/bookings", response_model=TripBookingResponse, status_code=status.HTTP_201_CREATED)
async def create_manual_booking(
    trip_id: uuid.UUID,
    payload: CreateBookingRequest,
    identity: CurrentIdentity,
    service: BookingServiceDep,
) -> TripBookingResponse:
    """Create a manual booking item owned by the current trip user/guest."""
    return await service.create_manual_booking(trip_id, identity, payload)


@router.patch("/bookings/{booking_id}", response_model=TripBookingResponse)
async def update_trip_booking(
    trip_id: uuid.UUID,
    booking_id: uuid.UUID,
    payload: UpdateBookingRequest,
    identity: CurrentIdentity,
    service: BookingServiceDep,
) -> TripBookingResponse:
    """Update booking status, external links, price metadata, notes, or private reference."""
    return await service.update_booking(trip_id, booking_id, identity, payload)


@router.delete("/bookings/{booking_id}", response_model=DeleteBookingResponse)
async def delete_trip_booking(
    trip_id: uuid.UUID,
    booking_id: uuid.UUID,
    identity: CurrentIdentity,
    service: BookingServiceDep,
) -> DeleteBookingResponse:
    """Delete a user-created manual booking item."""
    return await service.delete_booking(trip_id, booking_id, identity)


@router.post("/bookings/sync", response_model=BookingSyncResponse)
async def sync_trip_bookings(
    request: Request,
    response: Response,
    trip_id: uuid.UUID,
    identity: CurrentIdentity,
    service: BookingServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> BookingSyncResponse:
    """Reconcile booking requirements against persisted trip, research, and itinerary."""
    await limiter.check(
        request=request,
        response=response,
        scope="booking_sync",
        limit=settings.rate_limit_booking_sync_limit,
        window_seconds=settings.rate_limit_booking_sync_window_seconds,
        identity=identity,
        trip_id=trip_id,
    )
    return await service.sync_from_trip(trip_id, identity)


@router.get("/booking-readiness", response_model=BookingReadinessResponse)
async def get_trip_booking_readiness(
    trip_id: uuid.UUID,
    identity: CurrentIdentity,
    service: BookingServiceDep,
) -> BookingReadinessResponse:
    """Return category-level and overall booking readiness summary for the owned trip."""
    return await service.get_readiness(trip_id, identity)
