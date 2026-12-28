"""S3: LinkedIn job feed settings on organizations

Schema only: two nullable columns. job_feed_token is the random, rotatable
token in the public feed URL (unique); linkedin_company_id is the LinkedIn
company page id the feed names.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-11 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9d0e1f2a3b4"
down_revision: str | None = "b8c9d0e1f2a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("organizations", sa.Column("job_feed_token", sa.String(length=64), nullable=True))
    op.add_column("organizations", sa.Column("linkedin_company_id", sa.String(length=32), nullable=True))
    op.create_unique_constraint("uq_organizations_job_feed_token", "organizations", ["job_feed_token"])


def downgrade() -> None:
    op.drop_constraint("uq_organizations_job_feed_token", "organizations", type_="unique")
    op.drop_column("organizations", "linkedin_company_id")
    op.drop_column("organizations", "job_feed_token")
