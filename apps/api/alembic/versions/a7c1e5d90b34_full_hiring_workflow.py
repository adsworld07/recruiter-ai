"""Full hiring workflow (B-02, B-04, F-15): how a role ended, pay on the job
page, and automatic feedback requests.

Additive. Interviews already booked keep automatic requests off: the recruiter
who booked them was never told the interviewer would be emailed.

Revision ID: a7c1e5d90b34
Revises: 5bd650328612
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c1e5d90b34"
down_revision: str | Sequence[str] | None = "5bd650328612"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("hiring_goals", sa.Column("close_outcome", sa.String(), nullable=True))
    op.add_column("hiring_goals", sa.Column("close_reason", sa.Text(), nullable=True))
    op.create_check_constraint("hiring_goals_close_outcome_check", "hiring_goals", "close_outcome IN ('filled','stopped')")
    op.add_column("public_jobs", sa.Column("pay", sa.Text(), nullable=True))
    # Existing rows get false, new ones true.
    op.add_column("interviews", sa.Column("auto_feedback_request", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.alter_column("interviews", "auto_feedback_request", server_default=sa.true())
    op.add_column("interview_feedback_requests", sa.Column("automatic", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("interview_feedback_requests", sa.Column("nudged_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("interview_feedback_requests", "nudged_at")
    op.drop_column("interview_feedback_requests", "automatic")
    op.drop_column("interviews", "auto_feedback_request")
    op.drop_column("public_jobs", "pay")
    op.drop_constraint("hiring_goals_close_outcome_check", "hiring_goals", type_="check")
    op.drop_column("hiring_goals", "close_reason")
    op.drop_column("hiring_goals", "close_outcome")
