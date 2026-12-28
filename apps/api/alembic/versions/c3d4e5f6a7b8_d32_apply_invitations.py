"""D32: invitations to apply for people added from a profile page.

Additive only: a new candidate message kind ('apply_invitation'), at most one
live invitation per application. Sourced-and-held applications use the
existing free-text `stage` column ('sourced'), so no column changes.

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: str | None = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None

OLD_KINDS = "('rejection','interview_invitation','interview_cancellation','general')"
NEW_KINDS = "('rejection','interview_invitation','interview_cancellation','general','apply_invitation')"


def upgrade() -> None:
    op.drop_constraint("candidate_messages_kind_check", "candidate_messages", type_="check")
    op.create_check_constraint("candidate_messages_kind_check", "candidate_messages", f"kind IN {NEW_KINDS}")
    op.create_index(
        "uq_candidate_messages_one_apply_invitation",
        "candidate_messages",
        ["application_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'apply_invitation' AND status <> 'cancelled'"),
    )


def downgrade() -> None:
    op.drop_index("uq_candidate_messages_one_apply_invitation", table_name="candidate_messages")
    op.execute("DELETE FROM candidate_messages WHERE kind = 'apply_invitation'")
    op.drop_constraint("candidate_messages_kind_check", "candidate_messages", type_="check")
    op.create_check_constraint("candidate_messages_kind_check", "candidate_messages", f"kind IN {OLD_KINDS}")
