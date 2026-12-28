"""Add requirements_review status to hiring goals

Revision ID: 42d81d115ec3
Revises: 5cf035ac8e18
Create Date: 2026-09-19 11:11:59.243552
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = '42d81d115ec3'
down_revision: str | None = '5cf035ac8e18'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE hiring_goals DROP CONSTRAINT IF EXISTS hiring_goals_status_check")
    op.execute("ALTER TABLE hiring_goals ADD CONSTRAINT hiring_goals_status_check CHECK (status IN ('created','understanding','requirements_review','active','paused','achieved','closed'))")


def downgrade() -> None:
    op.execute("ALTER TABLE hiring_goals DROP CONSTRAINT IF EXISTS hiring_goals_status_check")
    op.execute("ALTER TABLE hiring_goals ADD CONSTRAINT hiring_goals_status_check CHECK (status IN ('created','understanding','active','paused','achieved','closed'))")
