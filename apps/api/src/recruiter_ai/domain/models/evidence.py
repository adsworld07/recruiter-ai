from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    Integer,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text as sql_text

from pgvector.sqlalchemy import Vector

from recruiter_ai.domain.models.base import Base


class ResumeArtifact(Base):
    __tablename__ = "resume_artifacts"
    __table_args__ = (
        # B-12: finding people by what their resume says.
        Index("ix_resume_artifacts_text_search", sql_text("to_tsvector('english', coalesce(extracted_text, ''))"), postgresql_using="gin"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    candidate_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("candidates.id"), nullable=False)
    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("candidate_applications.id"), nullable=False
    )
    s3_key: Mapped[str] = mapped_column(String, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String, nullable=False)
    file_name: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    mime_type: Mapped[str | None] = mapped_column(String, nullable=True)
    parse_status: Mapped[str] = mapped_column(String, nullable=False)
    extracted_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    parse_version: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ResumeDocument(Base):
    __tablename__ = "resume_documents"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False, index=True)
    hiring_goal_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("hiring_goals.id"), nullable=True, index=True)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("candidates.id"), nullable=False, index=True)
    application_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("candidate_applications.id"), nullable=False, index=True)
    resume_artifact_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("resume_artifacts.id"), nullable=False, index=True)
    document_version: Mapped[str] = mapped_column(String, nullable=False, default="v1")
    text: Mapped[str] = mapped_column(Text, nullable=False)
    pages: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    doc_metadata: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False, server_default=sql_text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)


class ResumeChunk(Base):
    __tablename__ = "resume_chunks"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False, index=True)
    document_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("resume_documents.id"), nullable=False, index=True)
    document_version: Mapped[str] = mapped_column(String, nullable=False, default="v1")
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    section: Mapped[str] = mapped_column(String, nullable=False)
    subsection: Mapped[str | None] = mapped_column(String, nullable=True)
    company: Mapped[str | None] = mapped_column(String, nullable=True)
    role: Mapped[str | None] = mapped_column(String, nullable=True)
    date_range: Mapped[str | None] = mapped_column(String, nullable=True)
    page: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_end: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String, nullable=False)
    embedding_model: Mapped[str | None] = mapped_column(String, nullable=True)
    embedding_version: Mapped[str | None] = mapped_column(String, nullable=True)
    embedding = mapped_column(Vector(None), nullable=True)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)


class CandidateEvidence(Base):
    __tablename__ = "candidate_evidence"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("candidate_applications.id"), nullable=False, index=True
    )
    requirement_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    evidence_type: Mapped[str] = mapped_column(String, nullable=False, server_default="requirement")
    source_type: Mapped[str] = mapped_column(String, nullable=False)
    source_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    source_locator: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    verbatim_text: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False)
    relevance: Mapped[str | None] = mapped_column(Text, nullable=True)
    function_relevance: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    extraction_version: Mapped[str] = mapped_column(String, nullable=False)
    verifier_version: Mapped[str] = mapped_column(String, nullable=False)
    twin_run_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("twin_runs.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class CandidateEvaluation(Base):
    __tablename__ = "candidate_evaluations"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("organizations.id"), nullable=False, index=True)
    evaluation_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    candidate_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("candidates.id"), nullable=False, index=True)
    application_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("candidate_applications.id"), nullable=False, index=True)
    hiring_goal_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("hiring_goals.id"), nullable=False, index=True)
    ideal_candidate_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    ideal_candidate_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)


class RequirementJudgment(Base):
    __tablename__ = "requirement_judgments"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("candidate_applications.id"), nullable=False
    )
    evaluation_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("candidate_evaluations.id"), nullable=True)
    requirement_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    twin_run_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("twin_runs.id"), nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False)
    evidence_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    unknowns: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'[]'::jsonb")
    )
    contradictions: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class Decision(Base):
    __tablename__ = "decisions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    application_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("candidate_applications.id"), nullable=False
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False
    )
    decision_type: Mapped[str] = mapped_column(String, nullable=False)
    lane: Mapped[str] = mapped_column(String, nullable=False)
    eligibility_status: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid), nullable=False)
    requirement_states: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    function_state: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    next_action: Mapped[str] = mapped_column(String, nullable=False)
    twin_run_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("twin_runs.id"), nullable=True
    )
    decision_policy_version: Mapped[str] = mapped_column(String, nullable=False)
    # G1 (D68): a re-judgment after an interview names the decision it replaces.
    # NULL for every first reading. Decisions are never updated.
    supersedes_decision_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("decisions.id"), nullable=True, index=True
    )
    created_by: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
