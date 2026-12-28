"""Recruiter label review: survey invites and their answers (design 2026-12-21, PENDING decisions).

Additive: two new platform-level tables, nothing else touched. They hold
answers about the benchmark's synthetic candidates and the reviewing
recruiter's own details (staff-only), never tenant or customer data.
Downgrade drops both.

Revision ID: b8d4e2f6a1c9
Revises: f7c2a9e4d1b3
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b8d4e2f6a1c9"
down_revision: str | Sequence[str] | None = "f7c2a9e4d1b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "label_review_invites",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("role_code", sa.String(8), nullable=False),
        sa.Column("candidate_ids", postgresql.JSONB(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewer_name", sa.Text(), nullable=True),
        sa.Column("reviewer_email", sa.Text(), nullable=True),
        sa.Column("reviewer_years", sa.Integer(), nullable=True),
        sa.Column("reviewer_role_types", postgresql.JSONB(), nullable=True),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("erased_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('open','revoked')", name="label_review_invites_status_check"),
    )
    op.create_index("ix_label_review_invites_role", "label_review_invites", ["role_code", "created_at"])
    op.create_table(
        "label_review_answers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("invite_id", sa.Uuid(), sa.ForeignKey("label_review_invites.id", ondelete="CASCADE"), nullable=False),
        sa.Column("candidate_id", sa.String(32), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("item", sa.String(64), nullable=False),
        sa.Column("rating", sa.String(2), nullable=True),
        sa.Column("na_reason", sa.String(20), nullable=True),
        sa.Column("function_view", sa.String(16), nullable=True),
        sa.Column("advance", sa.String(8), nullable=True),
        sa.Column("evidence_refs", postgresql.JSONB(), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verdict", sa.String(10), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source IN ('resume','function','overall')", name="label_review_answers_source_check"),
        sa.CheckConstraint(
            "rating IS NULL OR rating IN ('1','2','3','4','5','NA')", name="label_review_answers_rating_check"
        ),
        sa.CheckConstraint(
            "na_reason IS NULL OR na_reason IN ('unknown','not_assessable')", name="label_review_answers_na_check"
        ),
        sa.CheckConstraint(
            "function_view IS NULL OR function_view IN ('match','adjacent','mixed','different','unknown')",
            name="label_review_answers_function_check",
        ),
        sa.CheckConstraint(
            "advance IS NULL OR advance IN ('yes','maybe','no')", name="label_review_answers_advance_check"
        ),
        sa.CheckConstraint(
            "verdict IS NULL OR verdict IN ('agree','disagree')", name="label_review_answers_verdict_check"
        ),
        sa.UniqueConstraint("invite_id", "candidate_id", "item", name="label_review_answers_one_each"),
    )
    op.create_index("ix_label_review_answers_invite_id", "label_review_answers", ["invite_id"])


def downgrade() -> None:
    op.drop_index("ix_label_review_answers_invite_id", table_name="label_review_answers")
    op.drop_table("label_review_answers")
    op.drop_index("ix_label_review_invites_role", table_name="label_review_invites")
    op.drop_table("label_review_invites")
