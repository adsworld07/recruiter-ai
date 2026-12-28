"""merge

Revision ID: 39f95c841215
Revises: a3b4c5d6e7f8, fefe4bc7284f
Create Date: 2026-09-28 01:13:16.737947
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = '39f95c841215'
down_revision: str | None = ('a3b4c5d6e7f8', 'fefe4bc7284f')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
