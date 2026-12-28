"""Per-answer feedback on the Twin's chat replies (chat audit 2.2).

Additive: two nullable columns on twin_messages (the rating, never free text)
and one nullable column on pilot_feedback linking a "Something's wrong" report
to the answer it is about. The reason a recruiter types lives only in
pilot_feedback, which erasure already scrubs.

Revision ID: 0a1b2c3d4e5f
Revises: f2a3b4c5d6e7
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0a1b2c3d4e5f"
down_revision: str | None = "f2a3b4c5d6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("twin_messages", sa.Column("feedback_rating", sa.String(), nullable=True))
    op.add_column("twin_messages", sa.Column("feedback_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "twin_messages_feedback_rating_check", "twin_messages", "feedback_rating IN ('helpful','wrong')"
    )
    op.add_column("pilot_feedback", sa.Column("twin_message_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "pilot_feedback_twin_message_id_fkey", "pilot_feedback", "twin_messages", ["twin_message_id"], ["id"]
    )
    op.create_index("ix_pilot_feedback_twin_message_id", "pilot_feedback", ["twin_message_id"])


def downgrade() -> None:
    op.drop_index("ix_pilot_feedback_twin_message_id", table_name="pilot_feedback")
    op.drop_constraint("pilot_feedback_twin_message_id_fkey", "pilot_feedback", type_="foreignkey")
    op.drop_column("pilot_feedback", "twin_message_id")
    op.drop_constraint("twin_messages_feedback_rating_check", "twin_messages", type_="check")
    op.drop_column("twin_messages", "feedback_at")
    op.drop_column("twin_messages", "feedback_rating")
