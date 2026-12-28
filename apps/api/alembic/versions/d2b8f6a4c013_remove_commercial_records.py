"""Remove the commercial records: the ledger, workspace fees and customer statuses.

Revision ID: d2b8f6a4c013
Revises: c1a7e5d3b902

The downgrade restores the tables and columns, not the rows.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d2b8f6a4c013"
down_revision: str | None = "c1a7e5d3b902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECK = "organizations_account_status_check"


def upgrade() -> None:
    op.drop_table("platform_ledger_entries")
    op.drop_column("organizations", "monthly_fee_minor")
    op.drop_column("organizations", "fee_currency")
    op.drop_constraint(CHECK, "organizations", type_="check")
    op.execute("UPDATE organizations SET account_status = 'active' WHERE account_status IN ('pilot', 'paying')")
    op.execute("UPDATE organizations SET account_status = 'archived' WHERE account_status = 'churned'")
    op.alter_column("organizations", "account_status", server_default="active")
    op.create_check_constraint(CHECK, "organizations", "account_status IN ('active','internal','archived')")


def downgrade() -> None:
    op.drop_constraint(CHECK, "organizations", type_="check")
    op.execute("UPDATE organizations SET account_status = 'pilot' WHERE account_status = 'active'")
    op.execute("UPDATE organizations SET account_status = 'churned' WHERE account_status = 'archived'")
    op.alter_column("organizations", "account_status", server_default="pilot")
    op.create_check_constraint(CHECK, "organizations", "account_status IN ('pilot','paying','internal','churned')")
    op.add_column("organizations", sa.Column("monthly_fee_minor", sa.Integer(), nullable=True))
    op.add_column("organizations", sa.Column("fee_currency", sa.String(length=3), nullable=False, server_default="INR"))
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
    op.create_index("ix_platform_ledger_entries_organization_id", "platform_ledger_entries", ["organization_id"])
