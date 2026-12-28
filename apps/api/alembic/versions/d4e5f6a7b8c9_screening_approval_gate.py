"""T4 (G-04): recruiter approval gate for screening communications

Additive only: six nullable columns on investigation_communications that record
who approved or declined a communication, when, and exactly which question and
recipient the approval covers. No existing rows are modified.

Revision ID: d4e5f6a7b8c9
Revises: c1d2e3f4a5b6
Create Date: 2026-12-04 00:00:00.000000
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'd4e5f6a7b8c9'
down_revision: str | None = 'c1d2e3f4a5b6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = 'investigation_communications'


def upgrade() -> None:
    op.add_column(TABLE, sa.Column('approved_by_user_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column(TABLE, sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column(TABLE, sa.Column('approved_recipient_email', sa.Text(), nullable=True))
    op.add_column(TABLE, sa.Column('approved_question_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column(TABLE, sa.Column('declined_by_user_id', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column(TABLE, sa.Column('declined_at', sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        'fk_inv_comm_approved_by_user', TABLE, 'users', ['approved_by_user_id'], ['id']
    )
    op.create_foreign_key(
        'fk_inv_comm_approved_question', TABLE, 'screening_questions', ['approved_question_id'], ['id']
    )
    op.create_foreign_key(
        'fk_inv_comm_declined_by_user', TABLE, 'users', ['declined_by_user_id'], ['id']
    )


def downgrade() -> None:
    op.drop_constraint('fk_inv_comm_declined_by_user', TABLE, type_='foreignkey')
    op.drop_constraint('fk_inv_comm_approved_question', TABLE, type_='foreignkey')
    op.drop_constraint('fk_inv_comm_approved_by_user', TABLE, type_='foreignkey')
    for column in (
        'declined_at',
        'declined_by_user_id',
        'approved_question_id',
        'approved_recipient_email',
        'approved_at',
        'approved_by_user_id',
    ):
        op.drop_column(TABLE, column)
