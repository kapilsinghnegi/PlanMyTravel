from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

ProviderName = Literal["groq", "tavily"]
CredentialSourceType = Literal["user", "admin", "unavailable"]


class ProviderMetadataResponse(BaseModel):
    provider: ProviderName
    display_name: str
    purpose: str
    configured: bool
    credential_source: CredentialSourceType
    admin_fallback_available: bool
    effective_ready: bool
    masked_key: str | None = None
    status: str | None = None
    last_validated_at: datetime | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None
    updated_at: datetime | None = None


class ProviderSettingsListResponse(BaseModel):
    providers: list[ProviderMetadataResponse]


class SaveProviderKeyRequest(BaseModel):
    api_key: str = Field(min_length=8, max_length=512)
    verify: bool = True

    @field_validator("api_key")
    @classmethod
    def _validate_api_key(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 8:
            raise ValueError("API key is too short")
        if any(char.isspace() for char in cleaned):
            raise ValueError("API key must not contain whitespace")
        return cleaned


class ValidateProviderKeyRequest(BaseModel):
    api_key: str | None = Field(default=None, min_length=8, max_length=512)

    @field_validator("api_key")
    @classmethod
    def _validate_optional_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) < 8:
            raise ValueError("API key is too short")
        if any(char.isspace() for char in cleaned):
            raise ValueError("API key must not contain whitespace")
        return cleaned


class ProviderValidationResponse(BaseModel):
    provider: ProviderName
    valid: bool
    status: Literal["valid", "invalid", "quota_exceeded", "rate_limited", "unavailable"]
    message: str
    error_code: str | None = None
    validated_at: datetime


class DeleteProviderKeyResponse(BaseModel):
    provider: ProviderName
    deleted: bool
    credential_source: Literal["admin", "unavailable"]
    admin_fallback_available: bool


__all__ = [
    "CredentialSourceType",
    "DeleteProviderKeyResponse",
    "ProviderMetadataResponse",
    "ProviderName",
    "ProviderSettingsListResponse",
    "ProviderValidationResponse",
    "SaveProviderKeyRequest",
    "ValidateProviderKeyRequest",
]
