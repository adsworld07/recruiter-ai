"""add_search_room_twin_conversations

Revision ID: a3b4c5d6e7f8
Revises: 67d56102f5e1
Create Date: 2026-09-27 21:18:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'a3b4c5d6e7f8'
down_revision: str | None = '67d56102f5e1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'twin_conversations',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('hiring_goal_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('title', sa.Text(), nullable=True),
        sa.Column('message_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['hiring_goal_id'], ['hiring_goals.id']),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_twin_conversations_org', 'twin_conversations', ['organization_id'])
    op.create_index('ix_twin_conversations_goal', 'twin_conversations', ['hiring_goal_id'])
    op.create_index('ix_twin_conversations_goal_user', 'twin_conversations', ['hiring_goal_id', 'user_id'])

    op.create_table(
        'twin_messages',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('conversation_id', sa.Uuid(), nullable=False),
        sa.Column('role', sa.String(), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('message_type', sa.String(), nullable=False, server_default='text'),
        sa.Column('intent', sa.String(), nullable=True),
        sa.Column('tool_calls', postgresql.JSONB(), nullable=True),
        sa.Column('sources', postgresql.JSONB(), nullable=True),
        sa.Column('blocks', postgresql.JSONB(), nullable=True),
        sa.Column('latency_ms', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('user','assistant','system')", name='twin_messages_role_check'),
        sa.CheckConstraint("message_type IN ('text','structured')", name='twin_messages_type_check'),
        sa.ForeignKeyConstraint(['conversation_id'], ['twin_conversations.id']),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_twin_messages_org', 'twin_messages', ['organization_id'])
    op.create_index('ix_twin_messages_conversation', 'twin_messages', ['conversation_id'])
    op.create_index('ix_twin_messages_conversation_created', 'twin_messages', ['conversation_id', 'created_at'])


def downgrade() -> None:
    op.drop_table('twin_messages')
    op.drop_table('twin_conversations')
