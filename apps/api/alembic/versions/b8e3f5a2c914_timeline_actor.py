"""Who did each timeline entry: the Twin, the recruiter, a client, the candidate or the system.

Additive. New rows always name their actor (a guard on the model refuses one
that doesn't). Older rows are filled in only where something already stored
proves who did it, and are otherwise left NULL, which means "not recorded":

- recruiter: the row names the person who acted (`by_user_id`,
  `approved_by_user_id`, `withdrawn_by_user_id`, `requested_by_user_id`,
  `declined_by_user_id` or `confirmed_by_user_id` in `event_data`) and that
  person is a user;
- twin: the row was written by a Twin run (`twin_run_id`) under a title only
  the Twin's own run writes, or it is marked `automatic` (a task the
  workspace agreed the Twin does unasked, shown as "Done by your Twin");
- candidate: a Twin run recorded the candidate's own screening answer
  ("Candidate Responded").

A twin_run_id alone is not proof: approvals, sends and answers carry the run's
id too. Nothing is inferred from wording.

Revision ID: b8e3f5a2c914
Revises: a7d2c4f91e36
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8e3f5a2c914"
down_revision: str | Sequence[str] | None = "a7d2c4f91e36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTORS = ("twin", "recruiter", "client", "candidate", "system")

# Titles that only the Twin's own run writes (twin/runtime.py), each with its twin_run_id.
TWIN_RUN_TITLES = (
    "Candidate Received", "Profile Understood", "Role Fit Assessed", "Decision Updated",
    "Screening Session Planned", "Investigation Started", "Screening Question Prepared",
    "Waiting for Recruiter Approval", "Evidence Updated", "Screening Complete", "Screening Answer Inconclusive",
)
# Keys under which a row names the signed-in person who acted.
BY_USER_KEYS = (
    "by_user_id", "approved_by_user_id", "withdrawn_by_user_id", "requested_by_user_id",
    "declined_by_user_id", "confirmed_by_user_id",
)
UUID_RE = "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"


def _quoted(values: Sequence[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def backfill() -> None:
    """Fill in actors that the stored record proves. Touches only rows still NULL."""
    by_user = " OR ".join(
        f"(e.event_data->>'{k}' ~ '{UUID_RE}' AND EXISTS "
        f"(SELECT 1 FROM users u WHERE u.id = (e.event_data->>'{k}')::uuid))"
        for k in BY_USER_KEYS
    )
    op.execute(f"UPDATE timeline_events e SET actor = 'recruiter' WHERE e.actor IS NULL AND ({by_user})")
    op.execute(
        "UPDATE timeline_events SET actor = 'candidate' "
        "WHERE actor IS NULL AND twin_run_id IS NOT NULL AND title = 'Candidate Responded'"
    )
    op.execute(
        "UPDATE timeline_events SET actor = 'twin' "
        f"WHERE actor IS NULL AND twin_run_id IS NOT NULL AND title IN ({_quoted(TWIN_RUN_TITLES)})"
    )
    op.execute(
        "UPDATE timeline_events SET actor = 'twin' "
        "WHERE actor IS NULL AND jsonb_typeof(event_data) = 'object' AND event_data->>'automatic' = 'true'"
    )


def upgrade() -> None:
    op.add_column("timeline_events", sa.Column("actor", sa.String(), nullable=True))
    op.create_check_constraint(
        "ck_timeline_events_actor", "timeline_events", f"actor IS NULL OR actor IN ({_quoted(ACTORS)})"
    )
    backfill()


def downgrade() -> None:
    op.drop_constraint("ck_timeline_events_actor", "timeline_events", type_="check")
    op.drop_column("timeline_events", "actor")
