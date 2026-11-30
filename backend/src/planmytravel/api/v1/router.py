from fastapi import APIRouter

from planmytravel.api.v1.endpoints import (
    auth,
    bookings,
    health,
    itineraries,
    provider_settings,
    research,
    sharing,
    trips,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(provider_settings.router)
api_router.include_router(trips.router)
api_router.include_router(bookings.router)
api_router.include_router(research.router)
api_router.include_router(itineraries.router)
api_router.include_router(itineraries.jobs_router)
api_router.include_router(sharing.export_router)
api_router.include_router(sharing.shares_router)
api_router.include_router(sharing.public_router)
