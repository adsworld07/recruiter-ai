"""add_file_name_to_resume_artifacts

Revision ID: ac4e91ffb649
Revises: 6691efeb5195
Create Date: 2026-10-29 02:42:28.716748
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'ac4e91ffb649'
down_revision: str | None = '6691efeb5195'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("resume_artifacts", sa.Column("file_name", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("resume_artifacts", "file_name")
