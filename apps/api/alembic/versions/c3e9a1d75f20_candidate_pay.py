"""Current CTC, expected CTC and notice period on a candidate.

Additive: everyone starts with nothing stated. Resumes already read are looked
at once by the worker (domain/compensation.read_older_resumes).

Revision ID: c3e9a1d75f20
Revises: b8d2f6a01c45
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "c3e9a1d75f20"
down_revision: str | Sequence[str] | None = "b8d2f6a01c45"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("candidates", sa.Column("pay", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))


def downgrade() -> None:
    op.drop_column("candidates", "pay")
