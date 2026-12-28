"""Password reset: single-use links, stored only as hashes.

Two ways in, one way out:
- the person asks ("forgot password"): a 1-hour link is emailed to the
  account's address; the request never reveals whether the account exists;
- a workspace admin issues a 24-hour link for a teammate and shares it
  themselves (as with invitations), which works even with no email provider.
Setting the new password uses the link once and ends every session and
extension token the person had, everywhere.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.models.sourcing import ExtensionToken
from recruiter_ai.domain.models.user import PasswordResetToken, User
from recruiter_ai.domain.repositories import DomainError
from recruiter_ai.infra.passwords import hash_password
from recruiter_ai.infra.sessions import Session

SELF_SERVICE_TTL = timedelta(hours=1)
ADMIN_ISSUED_TTL = timedelta(hours=24)
MIN_PASSWORD_LENGTH = 8

INVALID_LINK = "This reset link is not valid. Ask for a new one."
EXPIRED_LINK = "This reset link has expired. Ask for a new one."


def token_hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def issue(db: AsyncSession, *, user_id: UUID, ttl: timedelta, issued_by_user_id: UUID | None = None) -> str:
    """Create a link and return its token (shown or sent once, never stored).
    Earlier unused links for the same person stop working."""
    now = datetime.now(UTC)
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    token = secrets.token_urlsafe(32)
    db.add(
        PasswordResetToken(
            user_id=user_id,
            token_hash=token_hash(token),
            issued_by_user_id=issued_by_user_id,
            created_at=now,
            expires_at=now + ttl,
        )
    )
    await db.flush()
    return token


async def open_link(db: AsyncSession, token: str, *, lock: bool = False) -> tuple[PasswordResetToken, User]:
    stmt = select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash(token))
    if lock:
        stmt = stmt.with_for_update()
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None or row.used_at is not None:
        raise DomainError("reset_link_invalid", INVALID_LINK, 404)
    if _aware(row.expires_at) <= datetime.now(UTC):
        raise DomainError("reset_link_expired", EXPIRED_LINK, 410)
    user = await db.get(User, row.user_id)
    if user is None:
        raise DomainError("reset_link_invalid", INVALID_LINK, 404)
    return row, user


async def complete(db: AsyncSession, token: str, new_password: str) -> User:
    if len(new_password) < MIN_PASSWORD_LENGTH or len(new_password) > 256:
        raise DomainError("weak_password", f"Use at least {MIN_PASSWORD_LENGTH} characters.", 422)
    row, user = await open_link(db, token, lock=True)
    user.password_hash = hash_password(new_password)
    row.used_at = datetime.now(UTC)
    # Whoever had the old password is signed out everywhere.
    await db.execute(delete(Session).where(Session.user_id == user.id))
    await db.execute(update(ExtensionToken).where(ExtensionToken.user_id == user.id).values(is_revoked=True))
    await db.flush()
    return user
