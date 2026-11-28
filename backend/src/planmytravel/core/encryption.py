"""Authenticated encryption helpers for per-user BYOK provider credentials."""

from __future__ import annotations

import base64
import binascii
import os
import uuid
from typing import TYPE_CHECKING

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from planmytravel.core.exceptions import ConfigurationError

if TYPE_CHECKING:
    from planmytravel.core.config import Settings

_KEY_BYTES = 32
_NONCE_BYTES = 12


class CredentialEncryptionError(ConfigurationError):
    """Raised when BYOK credential encryption or decryption fails safely."""

    status_code = 503

    def __init__(self, message: str = "Provider credential encryption error") -> None:
        super().__init__(message, code="credential_encryption_error")


def decode_encryption_key(raw: str) -> bytes:
    """Decode a 32-byte AES-256 key from base64, urlsafe base64, or hex."""
    candidate = raw.strip()
    if not candidate:
        raise ValueError("Encryption key cannot be empty")

    # 64-char hex representation of 32 bytes.
    if len(candidate) == _KEY_BYTES * 2 and all(c in "0123456789abcdefABCDEF" for c in candidate):
        decoded_hex = bytes.fromhex(candidate)
        if len(decoded_hex) == _KEY_BYTES:
            return decoded_hex

    # Standard or URL-safe base64 (with or without padding).
    padded = candidate + "=" * (-len(candidate) % 4)
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            decoded = decoder(padded.encode("ascii"))
        except (binascii.Error, UnicodeEncodeError, ValueError):
            continue
        if len(decoded) == _KEY_BYTES:
            return decoded

    raise ValueError(
        "PROVIDER_ENCRYPTION_KEY must decode to exactly 32 bytes (base64 or 64-char hex)"
    )


def load_encryption_keyring(settings: Settings) -> tuple[int, dict[int, bytes]]:
    """Return ``(active_version, {version: raw_32_byte_key})`` from dedicated env settings."""
    keys: dict[int, bytes] = {}
    fallback_raw = settings.provider_encryption_fallback_keys.get_secret_value().strip()
    if fallback_raw:
        for entry in fallback_raw.split(","):
            item = entry.strip()
            if not item:
                continue
            if ":" not in item:
                raise ValueError(
                    "PROVIDER_ENCRYPTION_FALLBACK_KEYS entries must follow 'version:key' format"
                )
            ver_str, key_str = item.split(":", 1)
            ver = int(ver_str.strip())
            if ver < 1:
                raise ValueError("Encryption key versions must be >= 1")
            keys[ver] = decode_encryption_key(key_str)

    active_raw = settings.provider_encryption_key.get_secret_value().strip()
    active_version = int(settings.provider_encryption_key_version)
    if active_raw:
        keys[active_version] = decode_encryption_key(active_raw)
    elif active_version not in keys:
        raise CredentialEncryptionError(
            "PROVIDER_ENCRYPTION_KEY is not configured for storing user API keys."
        )

    return active_version, keys


def _aad(*, user_id: uuid.UUID, provider: str, version: int) -> bytes:
    return f"{user_id}:{provider.strip().lower()}:v{version}".encode()


def encrypt_provider_secret(
    plaintext: str,
    *,
    user_id: uuid.UUID,
    provider: str,
    settings: Settings,
) -> tuple[str, int]:
    """Encrypt a user provider API key with AES-256-GCM and a unique 96-bit nonce."""
    secret = plaintext.strip()
    if not secret:
        raise ValueError("API key cannot be empty")
    try:
        active_version, keys = load_encryption_keyring(settings)
    except CredentialEncryptionError:
        raise
    except ValueError as exc:
        raise CredentialEncryptionError(str(exc)) from exc

    key_bytes = keys[active_version]
    nonce = os.urandom(_NONCE_BYTES)
    aad = _aad(user_id=user_id, provider=provider, version=active_version)
    ciphertext = AESGCM(key_bytes).encrypt(nonce, secret.encode("utf-8"), aad)
    envelope = (
        f"v{active_version}:"
        f"{base64.urlsafe_b64encode(nonce).decode('ascii')}:"
        f"{base64.urlsafe_b64encode(ciphertext).decode('ascii')}"
    )
    return envelope, active_version


def decrypt_provider_secret(
    envelope: str,
    *,
    user_id: uuid.UUID,
    provider: str,
    settings: Settings,
) -> str:
    """Decrypt and verify a versioned AES-256-GCM provider credential envelope."""
    parts = envelope.strip().split(":")
    if len(parts) != 3 or not parts[0].startswith("v"):
        raise CredentialEncryptionError("Stored provider credential envelope is malformed")

    try:
        version = int(parts[0][1:])
        nonce = base64.urlsafe_b64decode(parts[1].encode("ascii"))
        ciphertext = base64.urlsafe_b64decode(parts[2].encode("ascii"))
    except (ValueError, binascii.Error, UnicodeEncodeError) as exc:
        raise CredentialEncryptionError("Stored provider credential could not be decoded") from exc

    if len(nonce) != _NONCE_BYTES or not ciphertext:
        raise CredentialEncryptionError("Stored provider credential envelope is invalid")

    try:
        _, keys = load_encryption_keyring(settings)
    except CredentialEncryptionError:
        raise
    except ValueError as exc:
        raise CredentialEncryptionError(str(exc)) from exc

    key_bytes = keys.get(version)
    if key_bytes is None:
        raise CredentialEncryptionError(
            f"Encryption key version v{version} is not available for decryption"
        )

    aad = _aad(user_id=user_id, provider=provider, version=version)
    try:
        plaintext_bytes = AESGCM(key_bytes).decrypt(nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise CredentialEncryptionError(
            "Stored provider credential failed integrity verification"
        ) from exc

    decoded = plaintext_bytes.decode("utf-8").strip()
    if not decoded:
        raise CredentialEncryptionError("Stored provider credential is empty")
    return decoded


def mask_api_key(api_key: str) -> tuple[str, str]:
    """Return safe ``(prefix, last4)`` display metadata without exposing the secret body."""
    cleaned = api_key.strip()
    if len(cleaned) <= 4:
        return "", "*" * len(cleaned)

    last4 = cleaned[-4:]
    prefix = ""
    for candidate in ("gsk_", "tvly-dev-", "tvly-prod-", "tvly-"):
        if cleaned.startswith(candidate) and len(cleaned) > len(candidate) + 4:
            prefix = candidate
            break
    if not prefix and len(cleaned) >= 12:
        prefix = cleaned[:4]
    return prefix[:16], last4[:8]


__all__ = [
    "CredentialEncryptionError",
    "decode_encryption_key",
    "decrypt_provider_secret",
    "encrypt_provider_secret",
    "load_encryption_keyring",
    "mask_api_key",
]
