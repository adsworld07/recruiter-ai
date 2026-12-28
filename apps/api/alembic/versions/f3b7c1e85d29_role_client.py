"""Who a role is for, and whether candidates see the client's name.

Additive. Roles without a client keep naming the workspace.

Revision ID: f3b7c1e85d29
Revises: e2a6d9f41b07
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3b7c1e85d29"
down_revision: str | Sequence[str] | None = "e2a6d9f41b07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("hiring_goals", sa.Column("client_name", sa.String(120), nullable=True))
    op.add_column("hiring_goals", sa.Column("client_named", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("hiring_goals", "client_named")
    op.drop_column("hiring_goals", "client_name")
