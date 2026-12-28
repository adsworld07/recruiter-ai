"""D31: post once, import from anywhere, feedback from anyone.

Additive only:
- candidate_applications.channel: the site that sent an applicant
  (linkedin, indeed, naukri, google, ...); NULL for every door other than the
  public job page and for rows written before this revision.
- interview_feedback.source ('internal' | 'external_link') and reviewer_email:
  feedback written by an interviewer outside the workspace through a signed link.
- interview_feedback_requests: those links (only a hash of the token is stored).
- ats_connections: a workspace's connection to its ATS (Greenhouse Harvest key,
  sealed with AES-GCM; never returned by the API).

Revision ID: b2c3d4e5f6a7
Revises: a1f0d3c0f30a
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2c3d4e5f6a7"
down_revision: str | None = "a1f0d3c0f30a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("candidate_applications", sa.Column("channel", sa.String(length=20), nullable=True))

    op.add_column(
        "interview_feedback",
        sa.Column("source", sa.String(length=20), nullable=False, server_default="internal"),
    )
    op.add_column("interview_feedback", sa.Column("reviewer_email", sa.Text(), nullable=True))
    op.create_check_constraint(
        "interview_feedback_source_check", "interview_feedback", "source IN ('internal','external_link')"
    )

    op.create_table(
        "interview_feedback_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id"), nullable=False, index=True),
        sa.Column("application_id", sa.Uuid(), sa.ForeignKey("candidate_applications.id"), nullable=False),
        sa.Column("hiring_goal_id", sa.Uuid(), sa.ForeignKey("hiring_goals.id"), nullable=False),
        sa.Column("interview_id", sa.Uuid(), sa.ForeignKey("interviews.id"), nullable=True),
        sa.Column("reviewer_name", sa.Text(), nullable=False),
        sa.Column("reviewer_email", sa.Text(), nullable=False),
        sa.Column("interview_type", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="open"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("email_state", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("feedback_id", sa.Uuid(), sa.ForeignKey("interview_feedback.id"), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('open','submitted','cancelled')", name="feedback_requests_status_check"),
        sa.CheckConstraint(
            "email_state IN ('pending','sent','failed','uncertain')", name="feedback_requests_email_state_check"
        ),
    )
    op.create_index(
        "ix_feedback_requests_org_app", "interview_feedback_requests", ["organization_id", "application_id"]
    )

    op.create_table(
        "ats_connections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("sealed_secret", sa.Text(), nullable=False),
        sa.Column("secret_hint", sa.String(length=8), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.UniqueConstraint("organization_id", "provider", name="ats_connections_org_provider_unique"),
        sa.CheckConstraint("provider IN ('greenhouse')", name="ats_connections_provider_check"),
    )


def downgrade() -> None:
    op.drop_table("ats_connections")
    op.drop_index("ix_feedback_requests_org_app", table_name="interview_feedback_requests")
    op.drop_table("interview_feedback_requests")
    op.drop_constraint("interview_feedback_source_check", "interview_feedback", type_="check")
    op.drop_column("interview_feedback", "reviewer_email")
    op.drop_column("interview_feedback", "source")
    op.drop_column("candidate_applications", "channel")
