"""create_sourcing_tables

Revision ID: 6e25fb9e3971
Revises: ac4e91ffb649
Create Date: 2026-10-30 19:30:51.502753
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '6e25fb9e3971'
down_revision: str | None = 'ac4e91ffb649'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'sourcing_runs',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('hiring_goal_id', sa.Uuid(), nullable=False),
        sa.Column('created_by', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(), nullable=False, server_default='draft'),
        sa.Column('sources', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column('target_count', sa.Integer(), nullable=False, server_default=sa.text('20')),
        sa.Column('plan_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('queries', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('imported_count', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('evaluated_count', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft','active','completed','failed','cancelled')",
            name='sourcing_runs_status_check',
        ),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['hiring_goal_id'], ['hiring_goals.id']),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_sourcing_runs_organization_id'), 'sourcing_runs', ['organization_id'], unique=False)
    op.create_index('ix_sourcing_runs_org_goal', 'sourcing_runs', ['organization_id', 'hiring_goal_id'], unique=False)

    op.create_table(
        'sourcing_candidate_links',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('sourcing_run_id', sa.Uuid(), nullable=False),
        sa.Column('candidate_id', sa.Uuid(), nullable=False),
        sa.Column('application_id', sa.Uuid(), nullable=False),
        sa.Column('source_platform', sa.String(length=64), nullable=False),
        sa.Column('external_profile_url', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['candidate_applications.id']),
        sa.ForeignKeyConstraint(['candidate_id'], ['candidates.id']),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id']),
        sa.ForeignKeyConstraint(['sourcing_run_id'], ['sourcing_runs.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('application_id', name='uq_sourcing_links_app'),
    )
    op.create_index(op.f('ix_sourcing_candidate_links_organization_id'), 'sourcing_candidate_links', ['organization_id'], unique=False)
    op.create_index('ix_sourcing_candidate_links_run', 'sourcing_candidate_links', ['sourcing_run_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_sourcing_candidate_links_run', table_name='sourcing_candidate_links')
    op.drop_index(op.f('ix_sourcing_candidate_links_organization_id'), table_name='sourcing_candidate_links')
    op.drop_table('sourcing_candidate_links')

    op.drop_index('ix_sourcing_runs_org_goal', table_name='sourcing_runs')
    op.drop_index(op.f('ix_sourcing_runs_organization_id'), table_name='sourcing_runs')
    op.drop_table('sourcing_runs')
