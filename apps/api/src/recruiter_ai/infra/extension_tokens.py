"""Extension credentials: short-lived JWT access tokens and opaque, revocable refresh tokens."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.models.sourcing import ExtensionToken
from recruiter_ai.infra.settings import Settings
from recruiter_ai.infra.tokens import EXTENSION_AUDIENCE, decode_token, issue_token


def _token_hash(secret: str, raw_token: str) -> str:
    return hmac.new(secret.encode(), raw_token.encode(), hashlib.sha256).hexdigest()


def new_refresh_token() -> str:
    return f"twy_ext_ref_{secrets.token_urlsafe(48)}"


async def create_extension_tokens(
    db: AsyncSession,
    *,
    settings: Settings,
    user_id: UUID,
    organization_id: UUID,
    client_name: str = "Recruiter AI Chrome Extension",
    access_ttl_seconds: int = 3600,          # 1 hour short-lived
    refresh_ttl_seconds: int = 30 * 86400,    # 30 days
) -> tuple[ExtensionToken, str, str]:
    """Create a new scoped extension token pair (access + refresh token)."""
    secret = settings.secret_key.get_secret_value()
    now = datetime.now(UTC)
    token_id = uuid4()
    raw_access = issue_token(
        settings,
        audience=EXTENSION_AUDIENCE,
        user_id=user_id,
        organization_id=organization_id,
        session_id=token_id,
        issued_at=now,
        expires_at=now + timedelta(seconds=access_ttl_seconds),
    )
    raw_refresh = new_refresh_token()

    token_row = ExtensionToken(
        id=token_id,
        user_id=user_id,
        organization_id=organization_id,
        client_name=client_name,
        access_token_hash=_token_hash(secret, raw_access),
        refresh_token_hash=_token_hash(secret, raw_refresh),
        access_token_expires_at=now + timedelta(seconds=access_ttl_seconds),
        refresh_token_expires_at=now + timedelta(seconds=refresh_ttl_seconds),
        is_revoked=False,
        created_at=now,
        last_used_at=now,
    )
    db.add(token_row)
    await db.flush()
    return token_row, raw_access, raw_refresh


async def resolve_extension_access_token(
    db: AsyncSession,
    *,
    settings: Settings,
    raw_token: str,
) -> ExtensionToken | None:
    """Validate and resolve an active, unrevoked extension access token."""
    claims = decode_token(settings, raw_token, audience=EXTENSION_AUDIENCE)
    if claims is None:
        return None
    secret = settings.secret_key.get_secret_value()
    digest = _token_hash(secret, raw_token)

    now = datetime.now(UTC)
    result = await db.execute(
        select(ExtensionToken).where(
            ExtensionToken.id == claims.session_id,
            ExtensionToken.user_id == claims.user_id,
            ExtensionToken.organization_id == claims.organization_id,
            ExtensionToken.access_token_hash == digest,
            ExtensionToken.is_revoked == False,  # noqa: E712
            ExtensionToken.access_token_expires_at > now,
        )
    )
    token_row = result.scalar_one_or_none()
    if token_row is not None:
        token_row.last_used_at = now
    return token_row


async def refresh_extension_access_token(
    db: AsyncSession,
    *,
    settings: Settings,
    raw_refresh_token: str,
    access_ttl_seconds: int = 3600,
    refresh_ttl_seconds: int = 30 * 86400,
) -> tuple[ExtensionToken, str, str] | None:
    """Validate a refresh token, detect reuse attacks, and issue rotated tokens."""
    secret = settings.secret_key.get_secret_value()
    digest = _token_hash(secret, raw_refresh_token)
    now = datetime.now(UTC)

    # 1. Reuse detection: if a previously rotated refresh token is presented, revoke the family
    reuse_check = await db.execute(
        select(ExtensionToken).where(
            ExtensionToken.previous_refresh_token_hash == digest,
        )
    )
    compromised_row = reuse_check.scalar_one_or_none()
    if compromised_row is not None:
        compromised_row.is_revoked = True
        compromised_row.last_used_at = now
        await db.flush()
        return None

    # 2. Find active token row with row-level lock for concurrent refresh safety
    result = await db.execute(
        select(ExtensionToken).where(
            ExtensionToken.refresh_token_hash == digest,
            ExtensionToken.is_revoked == False,  # noqa: E712
            ExtensionToken.refresh_token_expires_at > now,
        ).with_for_update()
    )
    token_row = result.scalar_one_or_none()
    if token_row is None:
        return None

    # 3. Rotate both access token and refresh token (RFC 6819)
    new_raw_access = issue_token(
        settings,
        audience=EXTENSION_AUDIENCE,
        user_id=token_row.user_id,
        organization_id=token_row.organization_id,
        session_id=token_row.id,
        issued_at=now,
        expires_at=now + timedelta(seconds=access_ttl_seconds),
    )
    new_raw_refresh = new_refresh_token()

    token_row.previous_refresh_token_hash = token_row.refresh_token_hash
    token_row.access_token_hash = _token_hash(secret, new_raw_access)
    token_row.refresh_token_hash = _token_hash(secret, new_raw_refresh)
    token_row.access_token_expires_at = now + timedelta(seconds=access_ttl_seconds)
    token_row.refresh_token_expires_at = now + timedelta(seconds=refresh_ttl_seconds)
    token_row.last_used_at = now
    await db.flush()

    return token_row, new_raw_access, new_raw_refresh


async def revoke_extension_token(
    db: AsyncSession,
    *,
    settings: Settings,
    raw_refresh_token: str,
) -> bool:
    """Explicitly revoke an extension session token family."""
    secret = settings.secret_key.get_secret_value()
    digest = _token_hash(secret, raw_refresh_token)

    result = await db.execute(
        select(ExtensionToken).where(
            (ExtensionToken.refresh_token_hash == digest)
            | (ExtensionToken.previous_refresh_token_hash == digest),
        )
    )
    token_row = result.scalar_one_or_none()
    if token_row is not None:
        token_row.is_revoked = True
        token_row.last_used_at = datetime.now(UTC)
        await db.flush()
        return True
    return False
