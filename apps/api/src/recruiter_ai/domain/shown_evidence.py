"""Which quotes may stand beside a requirement's verdict.

A quote is stored with what it was extracted as saying about the requirement.
A line that settled nothing ("Python, Django, Docker" for PostgreSQL) stays on
record, but it is never shown as the reason a requirement is met, even when
another source settles that requirement later. One rule for every screen.

The exception is the line the verdict itself rests on (`cited`): when nothing
else says why, "Shown" stands beside that line, never beside nothing.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from uuid import UUID

from recruiter_ai.domain.enums import EvidenceState
from recruiter_ai.domain.models.evidence import CandidateEvidence

_SETTLES_NOTHING = {EvidenceState.UNKNOWN.value, EvidenceState.NOT_ASSESSABLE.value}
_AGAINST = {EvidenceState.ABSENT.value, EvidenceState.CONTRADICTED.value}
_CLOSE = {EvidenceState.ADJACENT.value}


def supporting(rows: Iterable[CandidateEvidence], judged: str | None, cited: Collection[UUID] = ()) -> list[CandidateEvidence]:
    """The verified quotes for one requirement that say what `judged` says.
    `cited` are the lines the judgment names as its reason."""
    rows = list(rows)
    if judged is None or judged in _SETTLES_NOTHING:
        return []
    kept = [e for e in rows if e.verified and (e.state or "").lower() not in _SETTLES_NOTHING]
    if judged in _AGAINST:
        return [e for e in kept if e.state in _AGAINST]
    if judged == EvidenceState.SUPPORTED.value:
        kept = [e for e in kept if e.state not in _AGAINST]
        return [e for e in kept if e.state not in _CLOSE] or kept or [e for e in rows if cited and e.verified and e.id in cited]
    return kept
