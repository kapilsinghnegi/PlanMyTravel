"""Service layer for managing per-user BYOK AI provider credentials."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from planmytravel.core.config import Settings
from planmytravel.core.encryption import (
    CredentialEncryptionError,
    decrypt_provider_secret,
    encrypt_provider_secret,
    mask_api_key,
)
from planmytravel.core.exceptions import AppError, NotFoundError
from planmytravel.core.logging import redact_sensitive_text
from planmytravel.models.provider_credential import (
    SUPPORTED_BYOK_PROVIDERS,
    ProviderCredentialStatus,
    UserProviderCredential,
)
from planmytravel.models.user import User
from planmytravel.repositories.provider_credentials import UserProviderCredentialRepository
from planmytravel.schemas.provider_settings import (
    DeleteProviderKeyResponse,
    ProviderMetadataResponse,
    ProviderName,
    ProviderSettingsListResponse,
    ProviderValidationResponse,
)
from planmytravel.services.provider_resolver import (
    ProviderCredentialResolver,
    normalize_provider_name,
)
from planmytravel.services.provider_validation import ProviderValidator


class ProviderKeyValidationError(AppError):
    """Validation failure with an explicit HTTP status code."""

    def __init__(
        self,
        message: str,
        *,
        code: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message, code=code, details=details)
        self.status_code = status_code

_PROVIDER_DISPLAY_META: dict[ProviderName, tuple[str, str]] = {
    "groq": (
        "Groq (LLM Inference)",
        "Powers conversational trip planning, itinerary edits, and research synthesis.",
    ),
    "tavily": (
        "Tavily (Web Research)",
        "Powers destination discovery, accommodation pricing lookups, and web citations.",
    ),
}


def _format_masked_key(prefix: str, last4: str) -> str:
    return f"{prefix}••••••••{last4}" if last4 else "••••••••"


def _status_from_validation(validation: ProviderValidationResponse) -> str:
    if validation.valid:
        return ProviderCredentialStatus.ACTIVE.value
    if validation.status == "invalid":
        return ProviderCredentialStatus.INVALID.value
    if validation.status == "quota_exceeded":
        return ProviderCredentialStatus.QUOTA_EXCEEDED.value
    if validation.status == "rate_limited":
        return ProviderCredentialStatus.RATE_LIMITED.value
    return ProviderCredentialStatus.UNVERIFIED.value


class ProviderSettingsService:
    """Manage user-configured Groq and Tavily API keys safely."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        *,
        validator: ProviderValidator | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.repo = UserProviderCredentialRepository(session)
        self.resolver = ProviderCredentialResolver(session, settings)
        self.validator = validator or ProviderValidator()

    async def list_providers(self, user: User) -> ProviderSettingsListResponse:
        records = await self.repo.list_for_user(user.id)
        by_provider = {record.provider: record for record in records}
        items = [
            self._to_metadata(provider, by_provider.get(provider))
            for provider in SUPPORTED_BYOK_PROVIDERS
        ]
        return ProviderSettingsListResponse(providers=items)

    async def save_provider_key(
        self,
        user: User,
        provider: str,
        *,
        api_key: str,
        verify: bool = True,
    ) -> ProviderMetadataResponse:
        normalized = self._require_supported_provider(provider)
        cleaned = api_key.strip()

        status_value = ProviderCredentialStatus.UNVERIFIED.value
        validated_at: datetime | None = None
        error_code: str | None = None
        error_message: str | None = None

        if verify:
            validation = await self.validator.validate(normalized, cleaned, self.settings)
            if not validation.valid:
                if validation.status == "unavailable":
                    raise ProviderKeyValidationError(
                        validation.message,
                        code="provider_validation_unavailable",
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        details={"provider": normalized, "status": validation.status},
                    )
                if validation.status == "rate_limited":
                    raise ProviderKeyValidationError(
                        validation.message,
                        code="provider_rate_limited",
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        details={"provider": normalized, "status": validation.status},
                    )
                if validation.status == "quota_exceeded":
                    raise ProviderKeyValidationError(
                        validation.message,
                        code="provider_quota_exceeded",
                        status_code=status.HTTP_400_BAD_REQUEST,
                        details={"provider": normalized, "status": validation.status},
                    )
                raise ProviderKeyValidationError(
                    validation.message,
                    code="invalid_provider_key",
                    status_code=status.HTTP_400_BAD_REQUEST,
                    details={"provider": normalized, "status": validation.status},
                )
            status_value = ProviderCredentialStatus.ACTIVE.value
            validated_at = validation.validated_at

        envelope, key_version = encrypt_provider_secret(
            cleaned,
            user_id=user.id,
            provider=normalized,
            settings=self.settings,
        )
        prefix, last4 = mask_api_key(cleaned)

        record = await self.repo.upsert_for_user(
            user_id=user.id,
            provider=normalized,
            encrypted_api_key=envelope,
            encryption_key_version=key_version,
            key_prefix=prefix,
            key_last4=last4,
            status=status_value,
            last_validated_at=validated_at,
            last_error_code=error_code,
            last_error_message=error_message,
        )
        await self.session.commit()
        await self.session.refresh(record)
        return self._to_metadata(normalized, record)

    async def validate_provider_key(
        self,
        user: User,
        provider: str,
        *,
        api_key: str | None = None,
    ) -> ProviderValidationResponse:
        normalized = self._require_supported_provider(provider)
        candidate = api_key.strip() if api_key else None
        stored_record: UserProviderCredential | None = None

        if candidate is None:
            stored_record = await self.repo.get_for_user_provider(user.id, normalized)
            if stored_record is None:
                raise NotFoundError(f"No saved {normalized} API key found to validate.")
            try:
                candidate = decrypt_provider_secret(
                    stored_record.encrypted_api_key,
                    user_id=user.id,
                    provider=normalized,
                    settings=self.settings,
                )
            except CredentialEncryptionError as exc:
                await self.repo.update_status(
                    user_id=user.id,
                    provider=normalized,
                    status=ProviderCredentialStatus.INVALID.value,
                    last_validated_at=datetime.now(UTC),
                    last_error_code="credential_decryption_failed",
                    last_error_message="Saved API key could not be decrypted. Please re-enter it.",
                )
                await self.session.commit()
                raise exc

        result = await self.validator.validate(normalized, candidate, self.settings)

        if stored_record is not None:
            await self.repo.update_status(
                user_id=user.id,
                provider=normalized,
                status=_status_from_validation(result),
                last_validated_at=result.validated_at,
                last_error_code=result.error_code,
                last_error_message=None if result.valid else redact_sensitive_text(result.message),
            )
            await self.session.commit()

        return result

    async def delete_provider_key(
        self,
        user: User,
        provider: str,
    ) -> DeleteProviderKeyResponse:
        normalized = self._require_supported_provider(provider)
        deleted = await self.repo.delete_for_user_provider(user.id, normalized)
        await self.session.commit()
        admin_available = self.resolver.admin_available(normalized)
        return DeleteProviderKeyResponse(
            provider=normalized,
            deleted=deleted,
            credential_source="admin" if admin_available else "unavailable",
            admin_fallback_available=admin_available,
        )

    @staticmethod
    def _require_supported_provider(provider: str) -> ProviderName:
        try:
            return normalize_provider_name(provider)
        except ValueError as exc:
            raise AppError(str(exc), code="unsupported_provider") from exc

    def _to_metadata(
        self,
        provider: str,
        record: UserProviderCredential | None,
    ) -> ProviderMetadataResponse:
        normalized: ProviderName = normalize_provider_name(provider)
        display_name, purpose = _PROVIDER_DISPLAY_META[normalized]
        admin_available = self.resolver.admin_available(normalized)
        if record is not None:
            return ProviderMetadataResponse(
                provider=normalized,
                display_name=display_name,
                purpose=purpose,
                configured=True,
                credential_source="user",
                admin_fallback_available=admin_available,
                effective_ready=record.status != ProviderCredentialStatus.INVALID.value,
                masked_key=_format_masked_key(record.key_prefix, record.key_last4),
                status=record.status,
                last_validated_at=record.last_validated_at,
                last_error_code=record.last_error_code,
                last_error_message=record.last_error_message,
                updated_at=record.updated_at,
            )

        return ProviderMetadataResponse(
            provider=normalized,
            display_name=display_name,
            purpose=purpose,
            configured=False,
            credential_source="admin" if admin_available else "unavailable",
            admin_fallback_available=admin_available,
            effective_ready=admin_available,
            masked_key=None,
            status=None,
            last_validated_at=None,
            last_error_code=None,
            last_error_message=None,
            updated_at=None,
        )


__all__ = ["ProviderSettingsService"]
