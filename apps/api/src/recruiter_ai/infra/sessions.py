from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Uuid, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from recruiter_ai.domain.models.base import Base
from recruiter_ai.infra.settings import Settings
from recruiter_ai.infra.tokens import WEB_AUDIENCE, decode_token, issue_token


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


def _token_hash(secret: str, raw_token: str) -> str:
    return hmac.new(secret.encode(), raw_token.encode(), hashlib.sha256).hexdigest()


async def create_session(
    db: AsyncSession,
    *,
    settings: Settings,
    user_id: UUID,
    organization_id: UUID,
) -> tuple[Session, str]:
    """A session row and the signed JWT that refers to it."""
    session_id = uuid4()
    now = datetime.now(UTC)
    expires_at = now + timedelta(seconds=settings.session_ttl_seconds)
    raw = issue_token(
        settings,
        audience=WEB_AUDIENCE,
        user_id=user_id,
        organization_id=organization_id,
        session_id=session_id,
        issued_at=now,
        expires_at=expires_at,
    )
    row = Session(
        id=session_id,
        user_id=user_id,
        organization_id=organization_id,
        token_hash=_token_hash(settings.secret_key.get_secret_value(), raw),
        expires_at=expires_at,
    )
    db.add(row)
    await db.flush()
    return row, raw


async def resolve_session(
    db: AsyncSession, *, settings: Settings, raw_token: str
) -> Session | None:
    """The live session for a JWT: its signature and claims are valid and its
    row has not been revoked."""
    claims = decode_token(settings, raw_token, audience=WEB_AUDIENCE)
    if claims is None:
        return None
    digest = _token_hash(settings.secret_key.get_secret_value(), raw_token)
    result = await db.execute(
        select(Session).where(
            Session.id == claims.session_id,
            Session.user_id == claims.user_id,
            Session.organization_id == claims.organization_id,
            Session.token_hash == digest,
            Session.expires_at > datetime.now(UTC),
        )
    )
    return result.scalar_one_or_none()


async def revoke_other_sessions(
    db: AsyncSession, *, settings: Settings, user_id: UUID, keep_raw_token: str | None
) -> int:
    """G-31: end every session of `user_id` except the one presenting `keep_raw_token`."""
    from sqlalchemy import delete

    stmt = delete(Session).where(Session.user_id == user_id)
    if keep_raw_token:
        stmt = stmt.where(Session.token_hash != _token_hash(settings.secret_key.get_secret_value(), keep_raw_token))
    result = await db.execute(stmt)
    return result.rowcount or 0


async def revoke_session(db: AsyncSession, *, settings: Settings, raw_token: str) -> None:
    row = await resolve_session(db, settings=settings, raw_token=raw_token)
    if row is not None:
        await db.delete(row)
