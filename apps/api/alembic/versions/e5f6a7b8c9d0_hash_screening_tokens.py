"""G-30: store only a hash of screening link tokens

Renames investigation_communications.secure_token to secure_token_hash and
replaces every stored token with its SHA-256 (lowercase hex). Links already
emailed keep working: the API hashes the incoming token and compares.

Irreversible in data: the plaintext tokens are gone after upgrade. Downgrade
restores the column name only; links sent before the upgrade would then stop
working under pre-G-30 code. Do not downgrade in production.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-04 12:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = 'e5f6a7b8c9d0'
down_revision: str | None = 'd4e5f6a7b8c9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = 'investigation_communications'


def upgrade() -> None:
    op.alter_column(TABLE, 'secure_token', new_column_name='secure_token_hash')
    # sha256() is built into PostgreSQL 11+; no extension needed. Tokens were
    # generated lowercase and are looked up lowercased.
    op.execute(
        f"UPDATE {TABLE} SET secure_token_hash = encode(sha256(convert_to(lower(secure_token_hash), 'UTF8')), 'hex')"
    )
    op.execute("ALTER INDEX IF EXISTS ix_investigation_communications_secure_token "
               "RENAME TO ix_investigation_communications_secure_token_hash")


def downgrade() -> None:
    op.execute("ALTER INDEX IF EXISTS ix_investigation_communications_secure_token_hash "
               "RENAME TO ix_investigation_communications_secure_token")
    op.alter_column(TABLE, 'secure_token_hash', new_column_name='secure_token')
