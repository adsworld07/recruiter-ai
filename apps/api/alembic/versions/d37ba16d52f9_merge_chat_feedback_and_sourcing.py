"""Merge: chat answer feedback (chat audit 2.2) and sourcing (D30/D31 on main).

Both lines branched from f2a3b4c5d6e7. A merge rather than re-pointing the chat
migration, because databases that already ran 0a1b2c3d4e5f on its original parent
(the chat eval database) would otherwise skip main's migrations without an error.
No schema change.

Revision ID: d37ba16d52f9
Revises: 0a1b2c3d4e5f, b2c3d4e5f6a7
Create Date: 2026-12-14
"""

from collections.abc import Sequence

revision: str = "d37ba16d52f9"
down_revision: str | Sequence[str] | None = ("0a1b2c3d4e5f", "b2c3d4e5f6a7")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
