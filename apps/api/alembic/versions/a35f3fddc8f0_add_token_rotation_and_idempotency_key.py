"""add_token_rotation_and_idempotency_key

Revision ID: a35f3fddc8f0
Revises: 8f1d07d5a92a
Create Date: 2026-10-30 20:24:07.887418
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = 'a35f3fddc8f0'
down_revision: str | None = '8f1d07d5a92a'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'extension_tokens',
        sa.Column('previous_refresh_token_hash', sa.String(length=64), nullable=True),
    )
    op.create_index(
        'ix_extension_tokens_prev_refresh',
        'extension_tokens',
        ['previous_refresh_token_hash'],
        unique=False,
    )
    op.add_column(
        'sourcing_candidate_links',
        sa.Column('idempotency_key', sa.String(length=128), nullable=True),
    )
    op.create_index(
        'ix_sourcing_candidate_links_idempotency',
        'sourcing_candidate_links',
        ['organization_id', 'idempotency_key'],
        unique=True,
        postgresql_where=sa.text('idempotency_key IS NOT NULL'),
    )


def downgrade() -> None:
    op.drop_index('ix_sourcing_candidate_links_idempotency', table_name='sourcing_candidate_links')
    op.drop_column('sourcing_candidate_links', 'idempotency_key')
    op.drop_index('ix_extension_tokens_prev_refresh', table_name='extension_tokens')
    op.drop_column('extension_tokens', 'previous_refresh_token_hash')
