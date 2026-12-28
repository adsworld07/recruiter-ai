"""Interrupted reads: how often one was cut off, and which worker holds it (CTO review F4).

Additive: two columns on candidate_processing_jobs. Existing rows get 0 and NULL,
which is what they mean. Downgrade drops both; no other data is touched.

Revision ID: c1a7e5d3b902
Revises: b8d4e2f6a1c9
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c1a7e5d3b902"
down_revision: str | Sequence[str] | None = "b8d4e2f6a1c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("candidate_processing_jobs", sa.Column("interruptions", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("candidate_processing_jobs", sa.Column("claim_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("candidate_processing_jobs", "claim_id")
    op.drop_column("candidate_processing_jobs", "interruptions")
