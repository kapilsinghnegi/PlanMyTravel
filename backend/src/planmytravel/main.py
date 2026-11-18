from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from planmytravel.api.deps import close_groq_provider
from planmytravel.api.v1.router import api_router
from planmytravel.core.config import get_settings
from planmytravel.core.exceptions import register_exception_handlers
from planmytravel.core.logging import configure_logging
from planmytravel.db.session import dispose_engine


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    configure_logging(settings)
    settings.validate_runtime()
    yield
    await close_groq_provider()
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/health", tags=["health"])
    async def root_health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()


def run() -> None:
    uvicorn.run("planmytravel.main:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    run()
