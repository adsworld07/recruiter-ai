"""G1: a Twin decision made after an interview names the decision it replaces (D68).

Additive: one nullable column on `decisions`, a self-reference, and an index.
Existing rows keep NULL. Decisions stay immutable; this only links a new one to
the one before it. Downgrade drops the index and the column.

Revision ID: f7c2a9e4d1b3
Revises: e5b9d2a7c3f1
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f7c2a9e4d1b3"
down_revision: str | Sequence[str] | None = "e5b9d2a7c3f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("decisions", sa.Column("supersedes_decision_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_decisions_supersedes_decision_id", "decisions", "decisions", ["supersedes_decision_id"], ["id"]
    )
    op.create_index("ix_decisions_supersedes_decision_id", "decisions", ["supersedes_decision_id"])


def downgrade() -> None:
    op.drop_index("ix_decisions_supersedes_decision_id", table_name="decisions")
    op.drop_constraint("fk_decisions_supersedes_decision_id", "decisions", type_="foreignkey")
    op.drop_column("decisions", "supersedes_decision_id")
