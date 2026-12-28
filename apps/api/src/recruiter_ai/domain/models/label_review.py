"""Recruiter label review: a survey link that checks the benchmark's answer key.

Platform-level, like `benchmark_reports`: no tenant, no customer data. An
invite names one benchmark role and the synthetic candidates (by ID) its
recruiter reviews; only a hash of its link is kept. The reviewer's name and
email are Recruiter AI's own record, read by staff only, never returned by the
public survey and never sent to a model; erasing them clears every personal
field and keeps the answers under the invite's pseudonym.

An answer is one blind judgment of one item (the job type, or one rubric
competency on the resume), locked when it is stored. Claude's draft for that
item is shown only after the lock; the recruiter's Agree or Disagree is kept
beside the blind answer and never changes it. Agreement with Claude verifies
nothing; only two recruiters' matching blind answers (or an adjudication) do.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from recruiter_ai.domain.models.base import Base


def _now() -> datetime:
    return datetime.now(UTC)


class LabelReviewInvite(Base):
    __tablename__ = "label_review_invites"
    __table_args__ = (
        CheckConstraint("status IN ('open','revoked')", name="label_review_invites_status_check"),
        Index("ix_label_review_invites_role", "role_code", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    role_code: Mapped[str] = mapped_column(String(8), nullable=False)
    # Benchmark candidate IDs (e.g. BE-X007), in the order the reviewer sees them.
    candidate_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", server_default="open")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # About the reviewer (staff-only; cleared by erasure).
    reviewer_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer_email: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer_years: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reviewer_role_types: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LabelReviewAnswer(Base):
    __tablename__ = "label_review_answers"
    __table_args__ = (
        CheckConstraint("source IN ('resume','function','overall')", name="label_review_answers_source_check"),
        CheckConstraint(
            "rating IS NULL OR rating IN ('1','2','3','4','5','NA')", name="label_review_answers_rating_check"
        ),
        CheckConstraint(
            "na_reason IS NULL OR na_reason IN ('unknown','not_assessable')", name="label_review_answers_na_check"
        ),
        CheckConstraint(
            "function_view IS NULL OR function_view IN ('match','adjacent','mixed','different','unknown')",
            name="label_review_answers_function_check",
        ),
        CheckConstraint(
            "advance IS NULL OR advance IN ('yes','maybe','no')", name="label_review_answers_advance_check"
        ),
        CheckConstraint(
            "verdict IS NULL OR verdict IN ('agree','disagree')", name="label_review_answers_verdict_check"
        ),
        UniqueConstraint("invite_id", "candidate_id", "item", name="label_review_answers_one_each"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    invite_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("label_review_invites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    candidate_id: Mapped[str] = mapped_column(String(32), nullable=False)
    # resume: a competency on the resume; function: the job-type row; overall: would they advance.
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    # "function", a rubric competency key, or "overall".
    item: Mapped[str] = mapped_column(String(64), nullable=False)
    rating: Mapped[str | None] = mapped_column(String(2), nullable=True)
    na_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    function_view: Mapped[str | None] = mapped_column(String(16), nullable=True)
    advance: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # The exact resume lines the answer rests on.
    evidence_refs: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verdict: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
