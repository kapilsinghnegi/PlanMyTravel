"""API routes for managing per-user BYOK AI provider credentials."""

from __future__ import annotations

from fastapi import APIRouter, Body, Request, Response

from planmytravel.api.deps import (
    CurrentUser,
    ProviderSettingsServiceDep,
    RateLimiterDep,
    SettingsDep,
)
from planmytravel.core.auth import RequestIdentity
from planmytravel.schemas.provider_settings import (
    DeleteProviderKeyResponse,
    ProviderMetadataResponse,
    ProviderName,
    ProviderSettingsListResponse,
    ProviderValidationResponse,
    SaveProviderKeyRequest,
    ValidateProviderKeyRequest,
)

router = APIRouter(prefix="/settings/providers", tags=["provider-settings"])


@router.get("", response_model=ProviderSettingsListResponse)
async def list_provider_settings(
    response: Response,
    user: CurrentUser,
    service: ProviderSettingsServiceDep,
) -> ProviderSettingsListResponse:
    """List BYOK configuration and effective availability for the authenticated user."""
    response.headers["Cache-Control"] = "no-store"
    return await service.list_providers(user)


@router.put("/{provider}", response_model=ProviderMetadataResponse)
async def upsert_provider_key(
    request: Request,
    response: Response,
    provider: ProviderName,
    payload: SaveProviderKeyRequest,
    user: CurrentUser,
    service: ProviderSettingsServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> ProviderMetadataResponse:
    """Validate (unless skipped) and save an encrypted API key for the current user."""
    await limiter.check(
        request=request,
        response=response,
        scope="provider_settings",
        limit=settings.rate_limit_provider_settings_limit,
        window_seconds=settings.rate_limit_provider_settings_window_seconds,
        identity=RequestIdentity.for_user(user),
    )
    response.headers["Cache-Control"] = "no-store"
    return await service.save_provider_key(
        user,
        provider,
        api_key=payload.api_key,
        verify=payload.verify,
    )


@router.post("/{provider}/validate", response_model=ProviderValidationResponse)
async def validate_provider_key(
    request: Request,
    response: Response,
    provider: ProviderName,
    user: CurrentUser,
    service: ProviderSettingsServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
    payload: ValidateProviderKeyRequest | None = Body(default=None),
) -> ProviderValidationResponse:
    """Validate either a submitted API key or the user's saved key for a provider."""
    await limiter.check(
        request=request,
        response=response,
        scope="provider_settings",
        limit=settings.rate_limit_provider_settings_limit,
        window_seconds=settings.rate_limit_provider_settings_window_seconds,
        identity=RequestIdentity.for_user(user),
    )
    response.headers["Cache-Control"] = "no-store"
    return await service.validate_provider_key(
        user,
        provider,
        api_key=payload.api_key if payload is not None else None,
    )


@router.delete("/{provider}", response_model=DeleteProviderKeyResponse)
async def delete_provider_key(
    request: Request,
    response: Response,
    provider: ProviderName,
    user: CurrentUser,
    service: ProviderSettingsServiceDep,
    settings: SettingsDep,
    limiter: RateLimiterDep,
) -> DeleteProviderKeyResponse:
    """Remove the user's stored API key and fall back to admin credentials if configured."""
    await limiter.check(
        request=request,
        response=response,
        scope="provider_settings",
        limit=settings.rate_limit_provider_settings_limit,
        window_seconds=settings.rate_limit_provider_settings_window_seconds,
        identity=RequestIdentity.for_user(user),
    )
    response.headers["Cache-Control"] = "no-store"
    return await service.delete_provider_key(user, provider)
