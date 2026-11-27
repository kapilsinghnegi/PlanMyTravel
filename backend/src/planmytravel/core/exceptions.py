import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base class for expected application errors."""

    status_code = status.HTTP_400_BAD_REQUEST
    code = "application_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details
        if code:
            self.code = code


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class TripNotFoundError(NotFoundError):
    def __init__(self, message: str = "Trip not found") -> None:
        super().__init__(message, code="trip_not_found")


class ItineraryNotFoundError(NotFoundError):
    def __init__(self, message: str = "Itinerary not found") -> None:
        super().__init__(message, code="itinerary_not_found")


class ItineraryDayNotFoundError(NotFoundError):
    def __init__(self, message: str = "Itinerary day not found") -> None:
        super().__init__(message, code="itinerary_day_not_found")


class ItineraryActivityNotFoundError(NotFoundError):
    def __init__(self, message: str = "Itinerary activity not found") -> None:
        super().__init__(message, code="itinerary_activity_not_found")


class GuestSessionRequiredError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "guest_session_required"


class AuthenticationRequiredError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "authentication_required"


class InvalidTokenError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    code = "invalid_token"


class ForbiddenError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "forbidden"


class CSRFValidationError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "csrf_validation_failed"


class RateLimitExceededError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "rate_limit_exceeded"

    def __init__(
        self,
        message: str = "Too many requests. Please slow down and try again.",
        *,
        retry_after: int = 60,
        limit: int | None = None,
        remaining: int = 0,
        reset_after: int | None = None,
    ) -> None:
        super().__init__(message, details={"retry_after": retry_after})
        self.retry_after = retry_after
        self.limit = limit
        self.remaining = remaining
        self.reset_after = reset_after if reset_after is not None else retry_after


SAFE_STREAM_ERROR_MESSAGE = "Something went wrong while processing your request. Please try again."


class GuestSessionExpiredError(AppError):
    status_code = status.HTTP_410_GONE
    code = "guest_session_expired"


class InvalidStateTransitionError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "invalid_state_transition"


class VersionConflictError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "version_conflict"


class StaleProposalError(AppError):
    status_code = status.HTTP_409_CONFLICT
    code = "stale_proposal"


class ProposalNotFoundError(NotFoundError):
    def __init__(self, message: str = "Edit proposal not found") -> None:
        super().__init__(message, code="proposal_not_found")


class ScheduleValidationError(AppError):
    status_code = status.HTTP_400_BAD_REQUEST
    code = "schedule_validation_failed"


class LLMProviderError(AppError):
    status_code = status.HTTP_502_BAD_GATEWAY
    code = "llm_provider_error"


class AIProviderNotConfiguredError(AppError):
    """No usable AI provider is configured for this deployment."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "ai_provider_not_configured"

    def __init__(self) -> None:
        super().__init__(
            "The AI assistant is not configured yet. "
            "Add an AI provider API key in AI Provider Settings to enable it."
        )


class LLMRateLimitError(LLMProviderError):
    """The provider is rate limited and suggested how long to wait."""

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class AIResponseValidationError(AppError):
    status_code = status.HTTP_502_BAD_GATEWAY
    code = "ai_response_invalid"


class ResearchUnavailableError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "research_unavailable"


class ConfigurationError(AppError):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    code = "configuration_error"


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        body: dict[str, Any] = {
            "detail": getattr(exc, "public_message", exc.message),
            "code": getattr(exc, "public_code", exc.code),
        }
        details = getattr(exc, "details", None)
        if details:
            body["details"] = details
        headers: dict[str, str] = {}
        if isinstance(exc, RateLimitExceededError):
            headers["Retry-After"] = str(exc.retry_after)
            if exc.limit is not None:
                headers["X-RateLimit-Limit"] = str(exc.limit)
                headers["X-RateLimit-Remaining"] = str(exc.remaining)
                headers["X-RateLimit-Reset"] = str(exc.reset_after)
        return JSONResponse(
            status_code=getattr(exc, "public_status_code", exc.status_code),
            content=body,
            headers=headers or None,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error.get("loc", ()))
            errors.append({"field": location, "message": error.get("msg", "Invalid value")})
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": "Invalid request", "code": "validation_error", "errors": errors},
        )

    @app.exception_handler(SQLAlchemyError)
    async def _handle_database_error(_: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.exception("Database operation failed")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "The service is temporarily unavailable", "code": "database_error"},
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled application error", exc_info=exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An unexpected error occurred", "code": "internal_error"},
        )
