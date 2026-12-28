"""One row per model call (T14, G-12/G-23/G-34).

Metadata only: never prompt bodies, resume text or model output. Answers "which
model, how many tokens, how long, did it work" per candidate and per
organization, so cost per candidate can be computed from tokens.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from recruiter_ai.domain.models.base import Base


class LLMCall(Base):
    __tablename__ = "llm_calls"
    __table_args__ = (
        Index("ix_llm_calls_org_created", "organization_id", "created_at"),
        Index("ix_llm_calls_application", "application_id"),
        Index("ix_llm_calls_twin_run", "twin_run_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False)
    # Attribution (nullable: some calls happen outside an organization, e.g. tests).
    organization_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    application_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    twin_run_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    processing_job_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    # What was asked
    task: Mapped[str] = mapped_column(String, nullable=False)
    output_schema: Mapped[str] = mapped_column(String, nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String, nullable=False)
    # Who answered
    provider: Mapped[str] = mapped_column(String, nullable=False)
    model: Mapped[str] = mapped_column(String, nullable=False)  # configured model
    model_reported: Mapped[str | None] = mapped_column(String, nullable=True)  # what the provider says answered
    model_config_version: Mapped[str] = mapped_column(String, nullable=False)
    # How it went
    status: Mapped[str] = mapped_column(String, nullable=False)  # ok | timeout | provider_error | invalid_output
    error_type: Mapped[str | None] = mapped_column(String, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
