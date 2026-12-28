"""Add function_confidence to roles.

Revision ID: 0003_function_confidence
Revises: 0002_vertical_slice
Create Date: 2026-09-18
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_function_confidence"
down_revision: str | None = "0002_vertical_slice"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("roles", sa.Column("function_confidence", sa.String(), nullable=False, server_default="unknown"))


def downgrade() -> None:
    op.drop_column("roles", "function_confidence")
