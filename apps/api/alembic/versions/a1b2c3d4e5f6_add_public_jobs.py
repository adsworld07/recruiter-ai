"""add_public_jobs

Revision ID: a1b2c3d4e5f6
Revises: 67d56102f5e1
Create Date: 2026-09-21 16:40:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'a1b2c3d4e5f6'
down_revision: str | None = '67d56102f5e1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'public_jobs',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('hiring_goal_id', sa.UUID(), nullable=False),
        sa.Column('slug', sa.String(100), nullable=False),
        sa.Column('public_token', sa.String(64), nullable=False),
        sa.Column('public_title', sa.Text(), nullable=False),
        sa.Column('public_description', sa.Text(), nullable=False),
        sa.Column('location', sa.Text(), nullable=True),
        sa.Column('work_mode', sa.String(50), nullable=True),
        sa.Column('employment_type', sa.String(50), nullable=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='draft'),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id']),
        sa.ForeignKeyConstraint(['hiring_goal_id'], ['hiring_goals.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('hiring_goal_id', name='public_jobs_hiring_goal_unique'),
        sa.UniqueConstraint('slug', name='public_jobs_slug_unique'),
        sa.UniqueConstraint('public_token', name='public_jobs_token_unique'),
        sa.CheckConstraint(
            "status IN ('draft','published','closed')",
            name='public_jobs_status_check',
        ),
    )
    op.create_index('ix_public_jobs_organization_id', 'public_jobs', ['organization_id'])
    op.create_index('ix_public_jobs_slug', 'public_jobs', ['slug'])
    op.create_index('ix_public_jobs_public_token', 'public_jobs', ['public_token'])


def downgrade() -> None:
    op.drop_index('ix_public_jobs_public_token', table_name='public_jobs')
    op.drop_index('ix_public_jobs_slug', table_name='public_jobs')
    op.drop_index('ix_public_jobs_organization_id', table_name='public_jobs')
    op.drop_table('public_jobs')
