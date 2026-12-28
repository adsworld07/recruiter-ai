"""Requirements keep the order they were written in.

Additive. Existing rows are numbered as they are read today.

Revision ID: a7d2c4f91e36
Revises: f3b7c1e85d29
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7d2c4f91e36"
down_revision: str | Sequence[str] | None = "f3b7c1e85d29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("candidate_characteristics", sa.Column("position", sa.BigInteger(), sa.Identity(), nullable=False))


def downgrade() -> None:
    op.drop_column("candidate_characteristics", "position")
