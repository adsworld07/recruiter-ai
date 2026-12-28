"""D30: Recruiter AI's own records about running the business.

None of these tables hold candidate data, and none of them is tenant data:
they are written only through the platform admin API (http/routes/platform.py)
by Recruiter AI staff (users.platform_role).
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from recruiter_ai.domain.models.base import Base


def _now() -> datetime:
    return datetime.now(UTC)


class PlatformAuditEvent(Base):
    """Append-only: every change a platform staff member makes, with who,
    what, which workspace or person, and why."""

    __tablename__ = "platform_audit_events"
    __table_args__ = (Index("ix_platform_audit_events_created", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    actor_user_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    # e.g. workspace.suspended, user.reactivated
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    organization_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=True, index=True)
    target_user_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class SignupInvite(Base):
    """A single-use code that lets one new customer create a workspace,
    issued from the admin dashboard. Only a hash of the code is stored; the
    code is shown once to the owner who issued it."""

    __tablename__ = "platform_signup_invites"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    # Optional: the code then works only for this address.
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    used_by_organization_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
