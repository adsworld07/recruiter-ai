"""D30: the staff admin dashboard.

Additive only. Nullable columns on users (platform role, suspension) and
organizations (suspension, account bookkeeping); triage columns on
pilot_feedback (existing reports start "open"); three new tables:
platform_audit_events, platform_ledger_entries, platform_signup_invites.

Revision ID: a1f0d3c0f30a
Revises: f2a3b4c5d6e7
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a1f0d3c0f30a"
down_revision: str | None = "f2a3b4c5d6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("platform_role", sa.String(length=16), nullable=True))
    op.add_column("users", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("suspended_reason", sa.Text(), nullable=True))
    op.create_check_constraint(
        "users_platform_role_check", "users", "platform_role IS NULL OR platform_role IN ('owner','operator')"
    )

    op.add_column("organizations", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("organizations", sa.Column("suspended_reason", sa.Text(), nullable=True))
    op.add_column(
        "organizations",
        sa.Column("account_status", sa.String(length=16), nullable=False, server_default="pilot"),
    )
    op.add_column("organizations", sa.Column("monthly_fee_minor", sa.Integer(), nullable=True))
    op.add_column(
        "organizations", sa.Column("fee_currency", sa.String(length=3), nullable=False, server_default="INR")
    )
    op.add_column("organizations", sa.Column("account_note", sa.Text(), nullable=True))
    op.create_check_constraint(
        "organizations_account_status_check",
        "organizations",
        "account_status IN ('pilot','paying','internal','churned')",
    )

    op.add_column(
        "pilot_feedback", sa.Column("status", sa.String(length=16), nullable=False, server_default="open")
    )
    op.add_column("pilot_feedback", sa.Column("internal_note", sa.Text(), nullable=True))
    op.add_column("pilot_feedback", sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pilot_feedback", sa.Column("handled_by_user_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "pilot_feedback_handled_by_fkey", "pilot_feedback", "users", ["handled_by_user_id"], ["id"]
    )
    op.create_check_constraint(
        "pilot_feedback_status_check", "pilot_feedback", "status IN ('open','in_progress','resolved')"
    )

    op.create_table(
        "platform_audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=True),
        sa.Column("target_user_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
        sa.ForeignKeyConstraint(["target_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_platform_audit_events_created", "platform_audit_events", ["created_at"])
    op.create_index(
        "ix_platform_audit_events_organization_id", "platform_audit_events", ["organization_id"]
    )

    op.create_table(
        "platform_ledger_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("reference", sa.String(length=200), nullable=True),
        sa.Column("recorded_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("void_reason", sa.Text(), nullable=True),
        sa.CheckConstraint("kind IN ('revenue','expense')", name="platform_ledger_kind_check"),
        sa.CheckConstraint("amount_minor > 0", name="platform_ledger_amount_check"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["voided_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_platform_ledger_entries_occurred", "platform_ledger_entries", ["occurred_on"])
    op.create_index(
        "ix_platform_ledger_entries_organization_id", "platform_ledger_entries", ["organization_id"]
    )

    op.create_table(
        "platform_signup_invites",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_by_organization_id", sa.Uuid(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["used_by_organization_id"], ["organizations.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_hash"),
    )


def downgrade() -> None:
    op.drop_table("platform_signup_invites")
    op.drop_index("ix_platform_ledger_entries_organization_id", table_name="platform_ledger_entries")
    op.drop_index("ix_platform_ledger_entries_occurred", table_name="platform_ledger_entries")
    op.drop_table("platform_ledger_entries")
    op.drop_index("ix_platform_audit_events_organization_id", table_name="platform_audit_events")
    op.drop_index("ix_platform_audit_events_created", table_name="platform_audit_events")
    op.drop_table("platform_audit_events")
    op.drop_constraint("pilot_feedback_status_check", "pilot_feedback", type_="check")
    op.drop_constraint("pilot_feedback_handled_by_fkey", "pilot_feedback", type_="foreignkey")
    for column in ("handled_by_user_id", "resolved_at", "internal_note", "status"):
        op.drop_column("pilot_feedback", column)
    op.drop_constraint("organizations_account_status_check", "organizations", type_="check")
    for column in ("account_note", "fee_currency", "monthly_fee_minor", "account_status", "suspended_reason", "suspended_at"):
        op.drop_column("organizations", column)
    op.drop_constraint("users_platform_role_check", "users", type_="check")
    for column in ("suspended_reason", "suspended_at", "platform_role"):
        op.drop_column("users", column)
