"""Add heartbeat and lease expiration to CandidateProcessingJob

Revision ID: c1d2e3f4a5b6
Revises: a35f3fddc8f0
Create Date: 2026-10-30 22:05:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'c1d2e3f4a5b6'
down_revision: str | None = 'a35f3fddc8f0'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'candidate_processing_jobs',
        sa.Column('heartbeat_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        'candidate_processing_jobs',
        sa.Column('lease_expires_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        'ix_processing_jobs_status_lease',
        'candidate_processing_jobs',
        ['status', 'lease_expires_at'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_processing_jobs_status_lease', table_name='candidate_processing_jobs')
    op.drop_column('candidate_processing_jobs', 'lease_expires_at')
    op.drop_column('candidate_processing_jobs', 'heartbeat_at')
