"""Sourcing domain models.

SourcingRun tracks a recruiter-initiated external sourcing session
for a hiring goal. SourcingCandidateLink associates imported candidates
with their sourcing run and platform origin.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from recruiter_ai.domain.models.base import Base


class SourcingRun(Base):
    """A recruiter-initiated external sourcing session for a hiring goal."""

    __tablename__ = "sourcing_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','active','completed','failed','cancelled')",
            name="sourcing_runs_status_check",
        ),
        Index("ix_sourcing_runs_org_goal", "organization_id", "hiring_goal_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False
    )
    created_by: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="draft")

    # Sourcing plan snapshot — platform list, constraints, generated queries
    sources: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    target_count: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    plan_snapshot: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    queries: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    # Progress counters
    imported_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    evaluated_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SourcingCandidateLink(Base):
    """Associates a candidate/application with the sourcing run and platform that produced it."""

    __tablename__ = "sourcing_candidate_links"
    __table_args__ = (
        UniqueConstraint("application_id", name="uq_sourcing_links_app"),
        Index("ix_sourcing_candidate_links_run", "sourcing_run_id"),
        Index(
            "ix_sourcing_candidate_links_idempotency",
            "organization_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    sourcing_run_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("sourcing_runs.id"), nullable=False
    )
    candidate_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("candidates.id"), nullable=False
    )
    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("candidate_applications.id"), nullable=False
    )
    source_platform: Mapped[str] = mapped_column(String(64), nullable=False)
    external_profile_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ExtensionToken(Base):
    """Scoped, revocable token for Chrome extension authentication."""

    __tablename__ = "extension_tokens"
    __table_args__ = (
        Index("ix_extension_tokens_user", "user_id"),
        Index("ix_extension_tokens_access_hash", "access_token_hash"),
        Index("ix_extension_tokens_refresh_hash", "refresh_token_hash"),
        Index("ix_extension_tokens_prev_refresh", "previous_refresh_token_hash"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    client_name: Mapped[str] = mapped_column(
        String(128), nullable=False, default="Recruiter AI Chrome Extension"
    )
    access_token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    previous_refresh_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    access_token_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    refresh_token_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    is_revoked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )



class AtsConnection(Base):
    """A workspace's connection to its applicant-tracking system (D31).

    Today only Greenhouse (Harvest API key). The key is sealed with AES-GCM and
    never returned; `secret_hint` keeps its last four characters so an admin can
    tell which key is saved."""

    __tablename__ = "ats_connections"
    __table_args__ = (
        UniqueConstraint("organization_id", "provider", name="ats_connections_org_provider_unique"),
        CheckConstraint("provider IN ('greenhouse')", name="ats_connections_provider_check"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    sealed_secret: Mapped[str] = mapped_column(Text, nullable=False)
    secret_hint: Mapped[str] = mapped_column(String(8), nullable=False)
    created_by_user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
