from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from recruiter_ai.domain.models.base import Base


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    # S3 (D21): the LinkedIn job feed. The feed URL carries a random token
    # (rotated or removed by an admin), never the workspace id.
    job_feed_token: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    linkedin_company_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # D30: a platform owner stopped this workspace. Nobody in it can sign in,
    # its job pages stop taking applications and its job feed goes away.
    # Nothing is deleted; reactivating restores everything.
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # A staff label, never a gate: every workspace has every feature.
    #   active | internal (demos and testing, left out of quality figures) | archived
    account_status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")
    account_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # B-15: routine internal work the Twin does unasked; see domain/working_agreements.py.
    working_agreements: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    # How long people who weren't hired are kept. Null: until someone erases them.
    retention_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retention_set_by: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", use_alter=True), nullable=True)
    # B-16: people outside the workspace who may forward resumes to a role's address.
    inbound_senders: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
