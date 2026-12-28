"""Remember the email provider's id for each email we send, so a bounce can find it.

Additive: one nullable, indexed column on each table that sends candidate
email. Rows sent before this have no id and simply can't be matched to a
later bounce (they stay as they were).

Revision ID: c4a1e7d9b2f0
Revises: b8e3f5a2c914
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4a1e7d9b2f0"
down_revision: str | Sequence[str] | None = "b8e3f5a2c914"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("candidate_messages", "investigation_communications")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("provider_message_id", sa.String(), nullable=True))
        op.create_index(f"ix_{table}_provider_message_id", table, ["provider_message_id"])


def downgrade() -> None:
    for table in TABLES:
        op.drop_index(f"ix_{table}_provider_message_id", table_name=table)
        op.drop_column(table, "provider_message_id")
