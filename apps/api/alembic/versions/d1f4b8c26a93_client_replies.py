"""The recruiter's reply to a client's answer, and what a client link shows.

Additive. Links already sent keep showing the whole shortlist
(application_ids is null), with pay hidden like every other link.

Revision ID: d1f4b8c26a93
Revises: c3e9a1d75f20
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "d1f4b8c26a93"
down_revision: str | Sequence[str] | None = "c3e9a1d75f20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("role_review_responses", sa.Column("reply", sa.Text(), nullable=True))
    op.add_column("role_review_responses", sa.Column("reply_state", sa.String(20), nullable=True))
    op.add_column("role_review_responses", sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("role_review_responses", sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("role_review_links", sa.Column("application_ids", JSONB(), nullable=True))
    op.add_column("role_review_links", sa.Column("show_pay", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("role_review_links", "show_pay")
    op.drop_column("role_review_links", "application_ids")
    for name in ("settled_at", "replied_at", "reply_state", "reply"):
        op.drop_column("role_review_responses", name)
