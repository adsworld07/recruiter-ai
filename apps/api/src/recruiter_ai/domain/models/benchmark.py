"""D65, D73: Hire Benchmark Lab run reports, as uploaded by a Recruiter AI owner.

Staff-only, like the other platform tables: read and written only through
/v1/platform/benchmark. Every row describes a run over the benchmark's own
synthetic candidates. No customer or tenant data, and no candidate names or
contact details (identity fields are stripped before a report is stored).
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from recruiter_ai.domain.models.base import Base


class BenchmarkReport(Base):
    __tablename__ = "benchmark_reports"
    __table_args__ = (Index("ix_benchmark_reports_uploaded", "uploaded_at"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    run_id: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    mechanics_only: Mapped[bool] = mapped_column(Boolean, nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(32), nullable=False)
    candidates: Mapped[int] = mapped_column(Integer, nullable=False)
    failed: Mapped[int] = mapped_column(Integer, nullable=False)
    run_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    uploaded_by_user_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), nullable=True)
    # The whole report, with identity removed from every record.
    report: Mapped[dict] = mapped_column(JSONB, nullable=False)
