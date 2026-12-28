from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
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


class Candidate(Base):
    """Person record. Email and name are PII. `pii_cleared_at` supports later erasure."""

    __tablename__ = "candidates"
    __table_args__ = (
        Index(
            "candidates_org_email_hash_unique",
            "organization_id",
            "email_hash",
            unique=True,
            postgresql_where=text("email_hash IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    email_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    email: Mapped[str | None] = mapped_column(Text, nullable=True)
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String, nullable=False)
    normalized_profile: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    # Current pay, expected pay and notice period, as stated (domain/compensation.py).
    # Personal data; never evidence and never part of a match.
    pay: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    pii_cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class CandidateApplication(Base):
    __tablename__ = "candidate_applications"
    __table_args__ = (
        UniqueConstraint("candidate_id", "hiring_goal_id", name="applications_person_goal_unique"),
        CheckConstraint(
            "eligibility_status IN ('pending','eligible','ineligible','not_assessable')",
            name="applications_eligibility_check",
        ),
        CheckConstraint(
            "waiting_for IN ('none','recruiter','screening_response')",
            name="applications_waiting_for_check",
        ),
        Index("ix_applications_goal_created", "hiring_goal_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    candidate_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("candidates.id"), nullable=False)
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String, nullable=False)
    # D31: the site that sent a public-page applicant (linkedin, indeed, ...).
    channel: Mapped[str | None] = mapped_column(String(20), nullable=True)
    stage: Mapped[str] = mapped_column(String, nullable=False, default="applied")
    eligibility_status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    current_decision_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    current_lane: Mapped[str | None] = mapped_column(String, nullable=True)
    waiting_for: Mapped[str] = mapped_column(String, nullable=False, default="none")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class CandidateProcessingJob(Base):
    __tablename__ = "candidate_processing_jobs"
    __table_args__ = (
        Index("ix_processing_jobs_org_app", "organization_id", "application_id"),
        Index("ix_processing_jobs_status", "status"),
        Index("ix_processing_jobs_status_lease", "status", "lease_expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False
    )
    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("candidate_applications.id"), nullable=False
    )
    resume_artifact_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("resume_artifacts.id"), nullable=False
    )
    twin_run_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("twin_runs.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String, nullable=False, default="queued")
    current_stage: Mapped[str] = mapped_column(String, nullable=False, default="received")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    last_error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # F4: how often a restart cut this reading off, and which worker holds it now.
    interruptions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    claim_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
