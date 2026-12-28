"""D28: calendar sync for interviews.

Additive only: one new table (calendar_connections) and seven nullable or
defaulted columns on interviews. No existing row changes meaning.

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e1f2a3b4c5d6"
down_revision: str | None = "d0e1f2a3b4c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "calendar_connections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("account_email", sa.Text(), nullable=False),
        sa.Column("refresh_token_sealed", sa.Text(), nullable=False),
        sa.Column("scopes", sa.Text(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("status_detail", sa.Text(), nullable=True),
        sa.Column("timezone", sa.String(), nullable=False),
        sa.Column(
            "working_hours",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("""'{"days":[0,1,2,3,4],"start":"09:00","end":"18:00"}'::jsonb"""),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("provider IN ('google','microsoft')", name="calendar_connections_provider_check"),
        sa.CheckConstraint("status IN ('active','needs_reconnect')", name="calendar_connections_status_check"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_calendar_connections_org_user"),
    )
    op.create_index(op.f("ix_calendar_connections_organization_id"), "calendar_connections", ["organization_id"])

    op.add_column("interviews", sa.Column("calendar_sync_state", sa.String(), server_default="none", nullable=False))
    op.add_column("interviews", sa.Column("calendar_owner_user_id", sa.Uuid(), nullable=True))
    op.add_column("interviews", sa.Column("calendar_provider", sa.String(), nullable=True))
    op.add_column("interviews", sa.Column("calendar_event_id", sa.Text(), nullable=True))
    op.add_column("interviews", sa.Column("calendar_sync_detail", sa.Text(), nullable=True))
    op.add_column("interviews", sa.Column("calendar_sync_attempts", sa.Integer(), server_default="0", nullable=False))
    op.add_column("interviews", sa.Column("calendar_synced_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        "fk_interviews_calendar_owner_user_id", "interviews", "users", ["calendar_owner_user_id"], ["id"]
    )
    # The reconcile sweep reads interviews that still owe a calendar action.
    op.create_index(
        "ix_interviews_calendar_pending",
        "interviews",
        ["calendar_sync_state"],
        postgresql_where=sa.text("calendar_sync_state IN ('pending','failed','remove_pending')"),
    )


def downgrade() -> None:
    op.drop_index("ix_interviews_calendar_pending", table_name="interviews")
    op.drop_constraint("fk_interviews_calendar_owner_user_id", "interviews", type_="foreignkey")
    for column in (
        "calendar_synced_at",
        "calendar_sync_attempts",
        "calendar_sync_detail",
        "calendar_event_id",
        "calendar_provider",
        "calendar_owner_user_id",
        "calendar_sync_state",
    ):
        op.drop_column("interviews", column)
    op.drop_index(op.f("ix_calendar_connections_organization_id"), table_name="calendar_connections")
    op.drop_table("calendar_connections")
