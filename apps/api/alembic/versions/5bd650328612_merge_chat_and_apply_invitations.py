"""Merge: the chat line (d37ba16d52f9) and invitations to apply (D32, c3d4e5f6a7b8).

Both follow b2c3d4e5f6a7. Joined rather than re-pointed, for the same reason as
d37ba16d52f9: databases that already ran either line must keep upgrading. No
schema change.

Revision ID: 5bd650328612
Revises: d37ba16d52f9, c3d4e5f6a7b8
Create Date: 2026-12-14
"""

from collections.abc import Sequence

revision: str = "5bd650328612"
down_revision: str | Sequence[str] | None = ("d37ba16d52f9", "c3d4e5f6a7b8")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
