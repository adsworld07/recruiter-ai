"""create_extension_tokens_table

Revision ID: 8f1d07d5a92a
Revises: 6e25fb9e3971
Create Date: 2026-10-30 19:48:53.142486
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = '8f1d07d5a92a'
down_revision: str | None = '6e25fb9e3971'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'extension_tokens',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('client_name', sa.String(length=128), nullable=False, server_default='Recruiter AI Chrome Extension'),
        sa.Column('access_token_hash', sa.String(length=64), nullable=False),
        sa.Column('refresh_token_hash', sa.String(length=64), nullable=False),
        sa.Column('access_token_expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('refresh_token_expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('is_revoked', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('access_token_hash', name='uq_extension_tokens_access_hash'),
        sa.UniqueConstraint('refresh_token_hash', name='uq_extension_tokens_refresh_hash'),
    )
    op.create_index(op.f('ix_extension_tokens_organization_id'), 'extension_tokens', ['organization_id'], unique=False)
    op.create_index('ix_extension_tokens_user', 'extension_tokens', ['user_id'], unique=False)
    op.create_index('ix_extension_tokens_access_hash', 'extension_tokens', ['access_token_hash'], unique=False)
    op.create_index('ix_extension_tokens_refresh_hash', 'extension_tokens', ['refresh_token_hash'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_extension_tokens_refresh_hash', table_name='extension_tokens')
    op.drop_index('ix_extension_tokens_access_hash', table_name='extension_tokens')
    op.drop_index('ix_extension_tokens_user', table_name='extension_tokens')
    op.drop_index(op.f('ix_extension_tokens_organization_id'), table_name='extension_tokens')
    op.drop_table('extension_tokens')
