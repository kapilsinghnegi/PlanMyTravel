from fastapi import APIRouter

from planmytravel.api.v1.endpoints import health, research, trips

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(trips.router)
api_router.include_router(research.router)
