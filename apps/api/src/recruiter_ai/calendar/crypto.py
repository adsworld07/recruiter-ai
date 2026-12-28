"""Calendar refresh tokens at rest (D28).

A refresh token gives standing access to someone's calendar, so a database
copy alone must not be enough to use one. Tokens are sealed with AES-GCM under
CALENDAR_TOKEN_KEY (32 bytes, base64). Outside production, when no key is set,
a key is derived from SECRET_KEY so local development works; the production
guard requires an explicit key once a provider is configured.
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from recruiter_ai.infra.settings import Settings, get_settings

_AAD = b"recruiter-ai:calendar-refresh-token:v1"
_PREFIX = "v1:"


class TokenKeyMissing(RuntimeError):
    pass


def _key(settings: Settings) -> bytes:
    if settings.calendar_token_key is not None:
        raw = base64.b64decode(settings.calendar_token_key.get_secret_value())
        if len(raw) != 32:
            raise TokenKeyMissing("CALENDAR_TOKEN_KEY must be 32 bytes, base64-encoded")
        return raw
    if settings.app_env == "production":
        raise TokenKeyMissing("CALENDAR_TOKEN_KEY is not set")
    return hashlib.sha256(_AAD + settings.secret_key.get_secret_value().encode()).digest()


def seal(token: str, settings: Settings | None = None) -> str:
    nonce = os.urandom(12)
    sealed = AESGCM(_key(settings or get_settings())).encrypt(nonce, token.encode(), _AAD)
    return _PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode()


def unseal(value: str, settings: Settings | None = None) -> str:
    if not value.startswith(_PREFIX):
        raise ValueError("Unknown token format")
    raw = base64.urlsafe_b64decode(value[len(_PREFIX):])
    return AESGCM(_key(settings or get_settings())).decrypt(raw[:12], raw[12:], _AAD).decode()
