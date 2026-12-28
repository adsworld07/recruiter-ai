"""B-15: routine internal work the Twin does unasked, as plain sentences with a
switch. Not a rule builder, and nothing here can reach a candidate: that always
waits for an approval (D1)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from recruiter_ai.domain.models.organization import Organization

# key -> (sentence, on until someone says otherwise)
AGREEMENTS: dict[str, tuple[str, bool]] = {
    "ask_feedback": ("Ask interviewers for feedback when an interview ends.", True),
    "nudge_feedback": ("Remind them once, after one working day.", True),
    "rejection_drafts_on_close": ("Prepare rejection emails when I close a role. I approve them before anything is sent.", False),
    "warn_no_strong_match": ("Tell me when a role has had no strong match for 7 days.", True),
}


class AgreementsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ask_feedback: bool | None = None
    nudge_feedback: bool | None = None
    rejection_drafts_on_close: bool | None = None
    warn_no_strong_match: bool | None = None


def agreed(org: Organization, key: str) -> bool:
    return bool((org.working_agreements or {}).get(key, AGREEMENTS[key][1]))


def as_rows(org: Organization) -> list[dict[str, Any]]:
    return [{"key": k, "sentence": sentence, "on": agreed(org, k)} for k, (sentence, _) in AGREEMENTS.items()]
