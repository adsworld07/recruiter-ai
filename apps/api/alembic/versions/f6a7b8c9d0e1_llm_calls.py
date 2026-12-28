"""T14: llm_calls, one metadata row per model call

Additive: a new table. No existing rows are touched. Stores no prompt bodies,
resume text or model output.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-04 13:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'f6a7b8c9d0e1'
down_revision: str | None = 'e5f6a7b8c9d0'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'llm_calls',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=True),
        sa.Column('application_id', sa.Uuid(), nullable=True),
        sa.Column('twin_run_id', sa.Uuid(), nullable=True),
        sa.Column('processing_job_id', sa.Uuid(), nullable=True),
        sa.Column('task', sa.String(), nullable=False),
        sa.Column('output_schema', sa.String(), nullable=False),
        sa.Column('input_hash', sa.String(length=64), nullable=False),
        sa.Column('prompt_version', sa.String(), nullable=False),
        sa.Column('provider', sa.String(), nullable=False),
        sa.Column('model', sa.String(), nullable=False),
        sa.Column('model_reported', sa.String(), nullable=True),
        sa.Column('model_config_version', sa.String(), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('error_type', sa.String(), nullable=True),
        sa.Column('latency_ms', sa.Integer(), nullable=False),
        sa.Column('input_tokens', sa.Integer(), nullable=True),
        sa.Column('output_tokens', sa.Integer(), nullable=True),
    )
    op.create_index('ix_llm_calls_org_created', 'llm_calls', ['organization_id', 'created_at'])
    op.create_index('ix_llm_calls_application', 'llm_calls', ['application_id'])
    op.create_index('ix_llm_calls_twin_run', 'llm_calls', ['twin_run_id'])


def downgrade() -> None:
    op.drop_table('llm_calls')
