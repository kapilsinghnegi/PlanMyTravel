"""API routes for PDF trip export and revocable read-only trip sharing."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Body, Query, Request, Response, status

from planmytravel.api.deps import (
    CurrentIdentity,
    CurrentUser,
    PdfExportServiceDep,
    RateLimiterDep,
    SettingsDep,
    TripSharingServiceDep,
)
from planmytravel.schemas.sharing import (
    CreateShareLinkRequest,
    CreateShareLinkResponse,
    SharedTripResponse,
    ShareLinkListResponse,
    ShareLinkResponse,
)

export_router = APIRouter(prefix="/trips/{trip_id}/export", tags=["exports"])
shares_router = APIRouter(prefix="/trips/{trip_id}/shares", tags=["sharing"])
public_router = APIRouter(prefix="/shared-trips", tags=["sharing"])


@export_router.get("/pdf")
async def export_trip_pdf(
    request: Request,
    response: Response,
    trip_id: uuid.UUID,
    identity: CurrentIdentity,
    service: PdfExportServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    itinerary_id: uuid.UUID | None = Query(default=None),
) -> Response:
    """Generate and download a printable PDF for the owned trip and selected itinerary version."""
    await limiter.check(
        request=request,
        response=response,
        scope="export",
        limit=settings.rate_limit_export_limit,
        window_seconds=settings.rate_limit_export_window_seconds,
        identity=identity,
        trip_id=trip_id,
    )
    pdf_bytes, filename = await service.export_trip_pdf(
        trip_id,
        identity,
        itinerary_id=itinerary_id,
    )
    headers = dict(response.headers)
    headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    headers["Cache-Control"] = "no-store"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers=headers,
    )


@shares_router.post(
    "",
    response_model=CreateShareLinkResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_share_link(
    response: Response,
    trip_id: uuid.UUID,
    user: CurrentUser,
    service: TripSharingServiceDep,
    payload: CreateShareLinkRequest | None = Body(default=None),
) -> CreateShareLinkResponse:
    """Create a revocable read-only share link for an owned trip (registered users only)."""
    response.headers["Cache-Control"] = "no-store"
    return await service.create_share_link(trip_id, user, payload)


@shares_router.get("", response_model=ShareLinkListResponse)
async def list_share_links(
    response: Response,
    trip_id: uuid.UUID,
    user: CurrentUser,
    service: TripSharingServiceDep,
) -> ShareLinkListResponse:
    """List existing share links and their statuses for an owned trip."""
    response.headers["Cache-Control"] = "no-store"
    return await service.list_share_links(trip_id, user)


@shares_router.delete("/{share_id}", response_model=ShareLinkResponse)
async def delete_share_link(
    response: Response,
    trip_id: uuid.UUID,
    share_id: uuid.UUID,
    user: CurrentUser,
    service: TripSharingServiceDep,
) -> ShareLinkResponse:
    """Revoke an existing share link so it can no longer access the trip."""
    response.headers["Cache-Control"] = "no-store"
    return await service.revoke_share_link(trip_id, share_id, user)


@shares_router.post("/{share_id}/revoke", response_model=ShareLinkResponse)
async def revoke_share_link(
    response: Response,
    trip_id: uuid.UUID,
    share_id: uuid.UUID,
    user: CurrentUser,
    service: TripSharingServiceDep,
) -> ShareLinkResponse:
    """Revoke an existing share link (POST alias)."""
    response.headers["Cache-Control"] = "no-store"
    return await service.revoke_share_link(trip_id, share_id, user)


@public_router.get("/{token}", response_model=SharedTripResponse)
async def get_shared_trip(
    request: Request,
    response: Response,
    token: str,
    service: TripSharingServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> SharedTripResponse:
    """Retrieve a read-only shared trip snapshot by capability token (no auth required)."""
    await limiter.check(
        request=request,
        response=response,
        scope="shared_trip",
        limit=settings.rate_limit_shared_trip_limit,
        window_seconds=settings.rate_limit_shared_trip_window_seconds,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return await service.get_shared_trip(token)
