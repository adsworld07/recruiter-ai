"""One person entered twice (G-29). Candidates are never merged; what is known is
that two entries share an address, or a name and a phone number.

Two rules follow for email: nobody is sent a rejection when their other
entry on the same role is still going on, and two entries turned down are told once.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select

from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision, ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.recruiter_decisions import standing_action
from recruiter_ai.intelligence.fairness import phone_numbers

ADDRESS = func.lower(func.trim(Candidate.email))
# Someone with one of these is past "undecided": closing the role doesn't end it for them.
PAST_DECIDING = ("offer_made", "offer_accepted", "hired")
# The recruiter chose this entry, least to most settled.
KEPT = ("advance", *PAST_DECIDING)
STANDING = {
    "advance": "shortlisted", "hold": "on hold", "reject": "marked not progressing", "offer_made": "at the offer stage",
    "offer_accepted": "at the offer stage", "offer_declined": "closed: they declined", "withdrew": "closed: they withdrew", "hired": "hired",
}


def address(email: str | None) -> str:
    return (email or "").strip().lower()


def goes_on(action: str | None, role_open: bool) -> bool:
    return action in PAST_DECIDING or (role_open and action in (None, "advance", "hold"))


@dataclass(frozen=True)
class Entry:
    """The other entry for one person on one role."""

    application_id: UUID
    action: str | None
    going_on: bool
    first: bool  # it was added before this one, and has an address to write to
    matched_on: str = "address"


async def other_entries(session, organization_id: UUID, apps: list[Any]) -> dict[UUID, list[Entry]]:
    """For each application, the others on the same role that are the same person:
    the same address, or the same name and phone number under another one."""
    if not apps:
        return {}
    rows = (await session.execute(
        select(CandidateApplication, Candidate, Decision, HiringGoal.status)
        .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .join(HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id)
        .outerjoin(Decision, Decision.id == CandidateApplication.current_decision_id)
        .where(CandidateApplication.organization_id == organization_id,
               CandidateApplication.hiring_goal_id.in_({a.hiring_goal_id for a in apps}),
               CandidateApplication.stage != "sourced", Candidate.pii_cleared_at.is_(None)))).all()
    at: dict[tuple[UUID, str], list[Any]] = {}
    named: dict[tuple[UUID, str], list[Any]] = {}
    for row in rows:
        app, person = row[0], row[1]
        if email := address(person.email):
            at.setdefault((app.hiring_goal_id, email), []).append(row)
        if name := _plain_name(person):
            named.setdefault((app.hiring_goal_id, name), []).append(row)
    # Resumes are opened for a phone number only where a name stands twice.
    namesakes = {row[1].id: row[1] for group in named.values() if len(group) > 1 for row in group}
    phones = await _phones(session, organization_id, list(namesakes.values())) if namesakes else {}
    who = {row[0].id: row[1] for row in rows}
    out: dict[UUID, list[Entry]] = {}
    for a in apps:
        if (me := who.get(a.id)) is None:
            continue
        email = address(me.email)
        alike = [(row, "address") for row in at.get((a.hiring_goal_id, email), [])] if email else []
        same = {row[0].id for row, _ in alike}
        alike += [(row, "name and phone number") for row in named.get((a.hiring_goal_id, _plain_name(me)), [])
                  if row[0].id not in same and phones.get(row[1].id, set()) & phones.get(me.id, set())]
        for (other, person, decision, status), matched_on in alike:
            if other.id != a.id:
                action = standing_action(decision)
                out.setdefault(a.id, []).append(Entry(
                    other.id, action, goes_on(action, status not in ("closed", "achieved")),
                    bool(address(person.email)) and (other.created_at, str(other.id)) < (a.created_at, str(a.id)), matched_on))
    return out


async def why_not_tell(session, app: CandidateApplication) -> str | None:
    """Why "we're not taking this further" must not go to this address, or None."""
    for e in (await other_entries(session, app.organization_id, [app])).get(app.id, []):
        if e.going_on:
            where = STANDING.get(e.action or "", "still being considered")
            return f"Their other entry on this role has the same {e.matched_on} and is {where}, so this email isn't sent."
    return None


async def same_person(session, organization_id: UUID, candidate: Candidate, hiring_goal_id: UUID) -> list[dict[str, Any]]:
    """Other entries, on any role, that look like this person, and where they stand."""
    if candidate.pii_cleared_at is not None:
        return []
    email, name = address(candidate.email), _plain_name(candidate)
    alike = [c for c in (ADDRESS == email if email else None,
                         func.lower(func.regexp_replace(func.trim(Candidate.name), r"\s+", " ", "g")) == name if name else None) if c is not None]
    if not alike:
        return []
    found = {c.id: c for c in (await session.execute(select(Candidate).where(
        Candidate.organization_id == organization_id, Candidate.id != candidate.id, Candidate.pii_cleared_at.is_(None),
        or_(*alike)).limit(20))).scalars()}
    if not found:
        return []
    by_email = {i for i, c in found.items() if email and address(c.email) == email}
    phones = await _phones(session, organization_id, [candidate, *(c for i, c in found.items() if i not in by_email)])
    matched = {i: "email" if i in by_email else "phone" for i in found if i in by_email or phones[i] & phones[candidate.id]}
    rows = (await session.execute(
        select(CandidateApplication, HiringGoal.title, HiringGoal.status, Decision)
        .join(HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id)
        .outerjoin(Decision, Decision.id == CandidateApplication.current_decision_id)
        .where(CandidateApplication.organization_id == organization_id, CandidateApplication.candidate_id.in_(matched))
        .order_by(CandidateApplication.created_at.desc()))).all()
    out = []
    for app, title, status, decision in rows:
        action = standing_action(decision)
        label = STANDING.get(action or "", "not decided yet")
        out.append({
            "application_id": str(app.id), "hiring_goal_id": str(app.hiring_goal_id), "name": found[app.candidate_id].name,
            "role_title": title, "same_role": app.hiring_goal_id == hiring_goal_id, "matched_on": matched[app.candidate_id],
            "standing": label[:1].upper() + label[1:], "going_on": goes_on(action, status not in ("closed", "achieved")),
        })
    return sorted(out, key=lambda x: not x["same_role"])


def _plain_name(person: Candidate) -> str:
    return " ".join((person.name or "").lower().split())


async def _phones(session, organization_id: UUID, people: list[Candidate]) -> dict[UUID, set[str]]:
    """The last ten digits of every phone number on record for each person."""
    out = {c.id: _digits([str((c.normalized_profile or {}).get("phone") or "")]) for c in people}
    for cid, text in (await session.execute(select(ResumeArtifact.candidate_id, ResumeArtifact.extracted_text).where(
            ResumeArtifact.organization_id == organization_id, ResumeArtifact.candidate_id.in_(out)))).all():
        out[cid] |= _digits(phone_numbers(text or ""))
    return out


def _digits(numbers: list[str]) -> set[str]:
    return {d[-10:] for n in numbers if len(d := "".join(ch for ch in n if ch.isdigit())) >= 8}
