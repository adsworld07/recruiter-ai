"""G-16: admin role and organization invitations

Data: in every organization the earliest member (by account creation) becomes
`admin`; everyone else stays `recruiter`. Today every organization has exactly
one member, so every existing member becomes the admin of their workspace.

Schema: new table organization_invitations (stores only a token hash).

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-04 14:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'a7b8c9d0e1f2'
down_revision: str | None = 'f6a7b8c9d0e1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'organization_invitations',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('organization_id', sa.Uuid(), sa.ForeignKey('organizations.id'), nullable=False),
        sa.Column('email', postgresql.CITEXT(), nullable=False),
        sa.Column('role', sa.String(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False, unique=True),
        sa.Column('invited_by_user_id', sa.Uuid(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('accepted_user_id', sa.Uuid(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(op.f('ix_organization_invitations_organization_id'), 'organization_invitations', ['organization_id'])
    op.execute(
        """
        UPDATE memberships m SET role = 'admin'
        FROM (
            SELECT DISTINCT ON (m2.organization_id) m2.organization_id, m2.user_id
            FROM memberships m2 JOIN users u ON u.id = m2.user_id
            ORDER BY m2.organization_id, u.created_at ASC, m2.user_id
        ) first_member
        WHERE m.organization_id = first_member.organization_id AND m.user_id = first_member.user_id
        """
    )


def downgrade() -> None:
    op.execute("UPDATE memberships SET role = 'recruiter' WHERE role = 'admin'")
    op.drop_index(op.f('ix_organization_invitations_organization_id'), table_name='organization_invitations')
    op.drop_table('organization_invitations')
