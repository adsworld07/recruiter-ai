"""Add recruiter_confirmation to requirements_source_check

Revision ID: 4440f0ccfe23
Revises: 42d81d115ec3
Create Date: 2026-09-19 11:21:41.144045
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = '4440f0ccfe23'
down_revision: str | None = '42d81d115ec3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE requirements DROP CONSTRAINT IF EXISTS requirements_source_check")
    op.execute("ALTER TABLE requirements ADD CONSTRAINT requirements_source_check CHECK (source IN ('recruiter','twin_extracted','confirmed','recruiter_confirmation'))")


def downgrade() -> None:
    op.execute("ALTER TABLE requirements DROP CONSTRAINT IF EXISTS requirements_source_check")
    op.execute("ALTER TABLE requirements ADD CONSTRAINT requirements_source_check CHECK (source IN ('recruiter','twin_extracted','confirmed'))")
