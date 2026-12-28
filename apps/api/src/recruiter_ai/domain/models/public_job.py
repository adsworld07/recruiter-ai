from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import text

from recruiter_ai.domain.models.base import Base


class PublicJob(Base):
    """Candidate-facing publication surface for a HiringGoal.

    INVARIANT: PublicJob is a publication surface, not a second source of truth.
    HiringGoal remains authoritative for requirements, function, hiring intent,
    candidate evaluation, and decisions.

    PublicJob.public_* fields are presentation/publication data only.
    """

    __tablename__ = "public_jobs"
    __table_args__ = (
        UniqueConstraint("hiring_goal_id", name="public_jobs_hiring_goal_unique"),
        UniqueConstraint("slug", name="public_jobs_slug_unique"),
        UniqueConstraint("public_token", name="public_jobs_token_unique"),
        CheckConstraint(
            "status IN ('draft','published','closed')",
            name="public_jobs_status_check",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id"), nullable=False, index=True
    )
    hiring_goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("hiring_goals.id"), nullable=False
    )
    slug: Mapped[str] = mapped_column(String(100), nullable=False)
    public_token: Mapped[str] = mapped_column(String(64), nullable=False)
    public_title: Mapped[str] = mapped_column(Text, nullable=False)
    public_description: Mapped[str] = mapped_column(Text, nullable=False)
    location: Mapped[str | None] = mapped_column(Text, nullable=True)
    work_mode: Mapped[str | None] = mapped_column(String(50), nullable=True)
    employment_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # As the recruiter wrote it ("₹30–40 lakh a year"); never parsed or compared.
    pay: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    # B-08: the "we received your application" email a recruiter approved, word for
    # word: {subject, body, content_hash, approved_by_user_id, approved_at}. Null: none is sent.
    acknowledgement: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    application_form: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
