"""Hire Benchmark Lab run reports, so Recruiter AI staff can read them on the deployed site (D73).

Additive: one new table, nothing else touched. Staff-only; holds reports over
the benchmark's synthetic candidates, never customer data. Downgrade drops it.

Revision ID: e5b9d2a7c3f1
Revises: c4a1e7d9b2f0
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e5b9d2a7c3f1"
down_revision: str | Sequence[str] | None = "c4a1e7d9b2f0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "benchmark_reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.String(80), nullable=False, unique=True),
        sa.Column("mode", sa.String(32), nullable=False),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("mechanics_only", sa.Boolean(), nullable=False),
        sa.Column("dataset_version", sa.String(32), nullable=False),
        sa.Column("candidates", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("run_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uploaded_by_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("report", postgresql.JSONB(), nullable=False),
    )
    op.create_index("ix_benchmark_reports_uploaded", "benchmark_reports", ["uploaded_at"])


def downgrade() -> None:
    op.drop_index("ix_benchmark_reports_uploaded", table_name="benchmark_reports")
    op.drop_table("benchmark_reports")
