"""The email that says a role has closed, to people nobody had decided on.

Additive: one more kind of candidate message, at most one live per application.

Revision ID: e2a6d9f41b07
Revises: d1f4b8c26a93
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e2a6d9f41b07"
down_revision: str | Sequence[str] | None = "d1f4b8c26a93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS = ("'rejection','interview_invitation','interview_cancellation','general','apply_invitation',"
          "'interview_confirmation','interview_reminder','acknowledgement'")


def _kinds(listed: str) -> None:
    op.drop_constraint("candidate_messages_kind_check", "candidate_messages", type_="check")
    op.create_check_constraint("candidate_messages_kind_check", "candidate_messages", f"kind IN ({listed})")


def upgrade() -> None:
    _kinds(f"{_KINDS},'role_closed'")
    op.create_index("uq_candidate_messages_one_role_closed", "candidate_messages", ["application_id"], unique=True,
                    postgresql_where=sa.text("kind = 'role_closed' AND status <> 'cancelled'"))


def downgrade() -> None:
    op.drop_index("uq_candidate_messages_one_role_closed", table_name="candidate_messages")
    op.execute("DELETE FROM candidate_messages WHERE kind = 'role_closed'")
    _kinds(_KINDS)
