from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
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


class HiringGoal(Base):
    __tablename__ = "hiring_goals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft','job_drafted','job_confirmed','evaluation_generating','evaluation_drafted','evaluation_confirmed','published','paused','achieved','closed')",
            name="hiring_goals_status_check",
        ),
        CheckConstraint("goal_type IN ('hire')", name="hiring_goals_goal_type_check"),
        CheckConstraint("target_hires >= 1", name="hiring_goals_target_hires_check"),
        CheckConstraint("intent_version >= 1", name="hiring_goals_intent_version_check"),
        CheckConstraint(
            "requirements_version >= 1", name="hiring_goals_requirements_version_check"
        ),
        CheckConstraint("policy_version >= 1", name="hiring_goals_policy_version_check"),
        CheckConstraint("close_outcome IN ('filled','stopped')", name="hiring_goals_close_outcome_check"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    created_by: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description_raw: Mapped[str] = mapped_column(Text, nullable=False)
    goal_type: Mapped[str] = mapped_column(String, nullable=False, default="hire")
    target_hires: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String, nullable=False, default="draft")
    intent_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    requirements_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # How it ended (B-02): filled | stopped. Null on roles closed before this was asked.
    close_outcome: Mapped[str | None] = mapped_column(String, nullable=True)
    close_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # B-14: who runs this role. Emails about it go to them; null means the whole team.
    owner_user_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # The client this role is for; null when the workspace hires for itself (domain/clients.py).
    client_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    client_named: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    # B-07: up to four rounds, see domain/interview_plan.py. Empty: schedule as you go.
    interview_plan: Mapped[list[dict[str, object]]] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    # B-16: the local part of this role's forwarding address.
    inbound_token: Mapped[str | None] = mapped_column(String(32), nullable=True, unique=True)
    # B-13: criteria suggestions the recruiter said no to, so they are not repeated.
    dismissed_suggestions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False, unique=True
    )
    function_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    function_confidence: Mapped[str] = mapped_column(String, nullable=False, default="unknown")
    seniority: Mapped[str | None] = mapped_column(Text, nullable=True)
    location: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    structured: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class Requirement(Base):
    """One row is one requirement at one requirements_version.

    `stable_id` is the identity that survives version bumps. `id` is the row id
    for this version's snapshot. Current rows are those whose `version` equals
    `hiring_goals.requirements_version`.
    """

    __tablename__ = "requirements"
    __table_args__ = (
        UniqueConstraint("hiring_goal_id", "version", "stable_id", name="requirements_version_identity"),
        CheckConstraint(
            "importance IN ('must_have','preferred','nice_to_have')",
            name="requirements_importance_check",
        ),
        CheckConstraint(
            "type IN ('skill','experience','function','constraint','quality','other')",
            name="requirements_type_check",
        ),
        CheckConstraint(
            "source IN ('recruiter','twin_extracted','confirmed','recruiter_confirmation')",
            name="requirements_source_check",
        ),
        CheckConstraint(
            "confirmation_state IN ('proposed','confirmed','rejected')",
            name="requirements_confirmation_state_check",
        ),
        CheckConstraint("version >= 1", name="requirements_version_positive"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    stable_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    function_hint: Mapped[str | None] = mapped_column(Text, nullable=True)
    importance: Mapped[str] = mapped_column(String, nullable=False)
    type: Mapped[str] = mapped_column(String, nullable=False)
    evidence_needed: Mapped[str | None] = mapped_column(Text, nullable=True)
    unknown_policy: Mapped[str | None] = mapped_column(Text, nullable=True)
    adjacent_policy: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String, nullable=False)
    confirmation_state: Mapped[str] = mapped_column(String, nullable=False)
    compiled_from_ideal_candidate_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("ideal_candidates.id"), nullable=True)
    compiled_from_ideal_candidate_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    compiled_from_characteristic_stable_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class HiringGoalMessage(Base):
    __tablename__ = "hiring_goal_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user','assistant','system')", name="hiring_goal_messages_role_check"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )

class EvaluationMethod(Base):
    __tablename__ = "evaluation_methods"
    __table_args__ = (
        UniqueConstraint("hiring_goal_id", "version", name="evaluation_methods_hiring_goal_id_version_key"),
        CheckConstraint("status IN ('compiling','ready','compilation_failed')", name="evaluation_methods_status_check"),
        CheckConstraint("version >= 1", name="evaluation_methods_version_positive"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    
    compiled_from_ideal_candidate_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ideal_candidates.id"), nullable=False, index=True
    )
    compiled_from_ideal_candidate_version: Mapped[int] = mapped_column(Integer, nullable=False)
    
    status: Mapped[str] = mapped_column(String, nullable=False, default="compiling")
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    compilation_attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
