"""Calendar connections (D28).

One connected calendar per person per workspace. The refresh token is stored
sealed (recruiter_ai.calendar.crypto); busy times and event contents are never stored.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from recruiter_ai.domain.models.base import Base

DEFAULT_WORKING_HOURS: dict[str, object] = {"days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00"}


def _now() -> datetime:
    return datetime.now(UTC)


class CalendarConnection(Base):
    __tablename__ = "calendar_connections"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_calendar_connections_org_user"),
        CheckConstraint("provider IN ('google','microsoft')", name="calendar_connections_provider_check"),
        CheckConstraint("status IN ('active','needs_reconnect')", name="calendar_connections_status_check"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False, index=True)
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    account_email: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token_sealed: Mapped[str] = mapped_column(Text, nullable=False)
    scopes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String, nullable=False, default="active")
    status_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    timezone: Mapped[str] = mapped_column(String, nullable=False)
    # {"days": [0..6, Monday=0], "start": "HH:MM", "end": "HH:MM"} in `timezone`.
    working_hours: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("""'{"days":[0,1,2,3,4],"start":"09:00","end":"18:00"}'::jsonb""")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
