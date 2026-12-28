"""Calendar connections: OAuth state, tokens, busy times (D28).

OAuth state is stateless and signed: it names the person, the workspace, the
provider and an expiry, and the PKCE verifier is derived from it with the
server secret, so nothing is stored between "Connect" and the callback. The
callback also requires that the signed-in person is the one in the state.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.calendar import crypto
from recruiter_ai.calendar.providers import Busy, CalendarAuthError, CalendarError, CalendarProvider, provider_for
from recruiter_ai.domain.models.calendar import CalendarConnection
from recruiter_ai.infra.settings import Settings

STATE_LIFETIME_SECONDS = 600
_STATE_CONTEXT = b"recruiter-ai:calendar-oauth-state:v1:"
_PKCE_CONTEXT = b"recruiter-ai:calendar-oauth-pkce:v1:"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _secret(settings: Settings) -> bytes:
    return settings.secret_key.get_secret_value().encode()


@dataclass(frozen=True)
class OAuthState:
    user_id: UUID
    organization_id: UUID
    provider: str
    timezone: str
    nonce: str
    expires_at: int


def make_state(settings: Settings, *, user_id: UUID, organization_id: UUID, provider: str, timezone: str) -> str:
    payload = {
        "u": str(user_id), "o": str(organization_id), "p": provider, "tz": timezone,
        "n": _b64(os.urandom(16)), "e": int(time.time()) + STATE_LIFETIME_SECONDS,
    }
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_secret(settings), _STATE_CONTEXT + body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_state(settings: Settings, state: str) -> OAuthState | None:
    body, _, sig = (state or "").partition(".")
    if not body or not sig:
        return None
    expected = _b64(hmac.new(_secret(settings), _STATE_CONTEXT + body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        data = json.loads(_unb64(body))
        parsed = OAuthState(UUID(data["u"]), UUID(data["o"]), str(data["p"]), str(data["tz"]), str(data["n"]), int(data["e"]))
    except (ValueError, KeyError, TypeError):
        return None
    if parsed.expires_at < time.time():
        return None
    return parsed


def pkce_verifier(settings: Settings, nonce: str) -> str:
    return _b64(hmac.new(_secret(settings), _PKCE_CONTEXT + nonce.encode(), hashlib.sha256).digest())


def pkce_challenge(verifier: str) -> str:
    return _b64(hashlib.sha256(verifier.encode()).digest())


def redirect_uri(settings: Settings, provider: str) -> str:
    # Through the web app's /api proxy, so the session cookie comes with it.
    return f"{settings.app_url.rstrip('/')}/api/v1/calendar/oauth/{provider}/callback"


async def connection_for(session: AsyncSession, organization_id: UUID, user_id: UUID) -> CalendarConnection | None:
    return (
        await session.execute(
            select(CalendarConnection).where(
                CalendarConnection.organization_id == organization_id, CalendarConnection.user_id == user_id
            )
        )
    ).scalar_one_or_none()


def _mark_needs_reconnect(connection: CalendarConnection, detail: str) -> None:
    connection.status = "needs_reconnect"
    connection.status_detail = detail
    connection.updated_at = datetime.now(UTC)


async def access_token(
    session: AsyncSession, connection: CalendarConnection, settings: Settings
) -> tuple[CalendarProvider, str]:
    """A fresh access token. A revoked grant marks the connection for
    reconnecting (the caller commits) and raises CalendarAuthError."""
    if connection.status != "active":
        raise CalendarAuthError("This calendar needs to be reconnected.")
    provider = provider_for(connection.provider, settings)
    try:
        grant = await provider.refresh(crypto.unseal(connection.refresh_token_sealed, settings))
    except CalendarAuthError as exc:
        _mark_needs_reconnect(connection, str(exc))
        raise
    except ValueError as exc:  # the token can no longer be unsealed (key changed)
        _mark_needs_reconnect(connection, "The stored connection could not be read. Reconnect.")
        raise CalendarAuthError("The stored connection could not be read.") from exc
    if grant.refresh_token:
        # Microsoft rotates refresh tokens; keep the newest.
        connection.refresh_token_sealed = crypto.seal(grant.refresh_token, settings)
        connection.updated_at = datetime.now(UTC)
    return provider, grant.access_token


async def busy_for(
    session: AsyncSession, connection: CalendarConnection, settings: Settings, start: datetime, end: datetime
) -> list[Busy]:
    provider, token = await access_token(session, connection, settings)
    return await provider.busy(token, account_email=connection.account_email, start=start, end=end)


def describe_error(exc: Exception) -> str:
    if isinstance(exc, CalendarAuthError):
        return "needs reconnecting in Settings → Calendar"
    if isinstance(exc, CalendarError):
        return "could not be read just now"
    return "could not be read just now"
