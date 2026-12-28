from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from recruiter_ai.domain.models.base import Base

class IdealCandidate(Base):
    __tablename__ = "ideal_candidates"
    __table_args__ = (
        UniqueConstraint("hiring_goal_id", "version", name="ideal_candidates_hiring_goal_id_version_key"),
        CheckConstraint("status IN ('draft','confirmed')", name="ideal_candidates_status_check"),
        CheckConstraint("version >= 1", name="ideal_candidates_version_positive"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    narrative: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="draft")
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CandidateCharacteristic(Base):
    __tablename__ = "candidate_characteristics"
    __table_args__ = (
        CheckConstraint(
            "importance IN ('must_have','preferred','nice_to_have')",
            name="candidate_characteristics_importance_check",
        ),
        CheckConstraint(
            "source IN ('explicit','inferred','confirmed_inference')",
            name="candidate_characteristics_source_check",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    stable_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    ideal_candidate_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("ideal_candidates.id"), nullable=False, index=True
    )
    
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    importance: Mapped[str] = mapped_column(String, nullable=False)
    why_it_matters: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String, nullable=False, default="explicit")
    # The order they were written in. Given by the database, never changed by an edit.
    position: Mapped[int] = mapped_column(BigInteger, Identity(), nullable=False)


class Clarification(Base):
    __tablename__ = "clarifications"
    __table_args__ = (
        CheckConstraint(
            "status IN ('needs_clarification','clarified')",
            name="clarifications_status_check",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False, index=True
    )
    
    question: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    related_context: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="needs_clarification")
    
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

