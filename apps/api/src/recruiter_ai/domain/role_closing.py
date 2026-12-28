"""Closing a role with an outcome (B-02, F-17).

Closing decides nothing about any candidate and contacts nobody. It records
how the role ended, says what would be left hanging, and withdraws screening
questions that were never approved.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.duplicates import why_not_tell
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.next_step import LOOSE_END_LABELS, UNDECIDED, load_standings, loose_ends
from recruiter_ai.domain.public_jobs import close_hiring_goal
from recruiter_ai.domain.recruiter_decisions import standing_action
from recruiter_ai.domain.repositories import DomainError, NotFoundError, TenantRepository

Outcome = Literal["filled", "stopped"]
CLOSED = ("closed", "achieved")


async def hired_people(repo: TenantRepository, goal_ids: list[UUID]) -> dict[UUID, list[dict[str, str]]]:
    out: dict[UUID, list[dict[str, str]]] = {g: [] for g in goal_ids}
    if goal_ids:
        rows = await repo.session.execute(
            select(CandidateApplication.hiring_goal_id, CandidateApplication.id, Candidate.name)
            .join(Decision, Decision.id == CandidateApplication.current_decision_id)
            .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
            .where(CandidateApplication.organization_id == repo.organization_id,
                   CandidateApplication.hiring_goal_id.in_(goal_ids), Decision.next_action == "recruiter_hired")
            .order_by(Decision.created_at))
        for goal_id, app_id, name in rows.all():
            out[goal_id].append({"application_id": str(app_id), "name": name or "Unnamed candidate"})
    return out


async def close_check(repo: TenantRepository, hiring_goal_id: UUID) -> dict[str, Any]:
    """Who was hired, and what closing now would leave hanging."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    rows = (await repo.session.execute(
        select(CandidateApplication, Candidate.name)
        .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .where(CandidateApplication.organization_id == repo.organization_id, CandidateApplication.hiring_goal_id == goal.id)
        .order_by(CandidateApplication.created_at))).all()
    standings = await load_standings(repo, [a for a, _ in rows])
    people: dict[str, list[dict[str, str]]] = {}
    for app, name in rows:
        for kind in loose_ends(standings[app.id].facts):
            people.setdefault(kind, []).append({"application_id": str(app.id), "name": name or "Unnamed candidate"})
    ends = []
    for kind, (one, many) in LOOSE_END_LABELS.items():
        if who := people.get(kind):
            ends.append({"kind": kind, "label": f"{len(who)} {one if len(who) == 1 else many}", "people": who})
    return {"hired": (await hired_people(repo, [goal.id]))[goal.id], "loose_ends": ends}


async def close_role(
    session: AsyncSession, repo: TenantRepository, *, hiring_goal_id: UUID, outcome: Outcome, reason: str,
    acknowledge_loose_ends: bool, user_id: UUID, user_label: str,
) -> HiringGoal:
    from recruiter_ai.domain.staleness import release_unapproved_screening

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    await session.refresh(goal, with_for_update=True)
    if goal.status in CLOSED:
        raise DomainError("already_closed", "This role is already closed.", 409)
    check = await close_check(repo, hiring_goal_id)
    if outcome == "filled" and not check["hired"]:
        raise DomainError("nobody_hired", "Mark the person you hired as hired first, so the role can say who filled it.", 409)
    reason = reason.strip()
    if outcome == "stopped" and len(reason) < 3:
        raise DomainError("reason_required", "Say briefly why this role stopped.", 422)
    if check["loose_ends"] and not acknowledge_loose_ends:
        raise DomainError("loose_ends", "Before you close: " + "; ".join(e["label"] for e in check["loose_ends"]) + ".", 409)

    app_ids = list((await session.execute(
        select(CandidateApplication.id).where(
            CandidateApplication.organization_id == repo.organization_id, CandidateApplication.hiring_goal_id == goal.id))).scalars())
    await release_unapproved_screening(
        session, repo, app_ids, actor_user_id=user_id, actor_label=user_label, because="closed the role", read_again=False)
    goal = await close_hiring_goal(session, repo, hiring_goal_id=hiring_goal_id)
    goal.close_outcome, goal.close_reason = outcome, reason or None
    await session.flush()
    return goal


async def role_closed_still_holds(session: AsyncSession, application_id: UUID) -> str | None:
    """None while "this role has closed" is the right thing to tell this person."""
    app = await session.get(CandidateApplication, application_id)
    goal = await session.get(HiringGoal, app.hiring_goal_id) if app else None
    if app is None or goal is None or goal.status not in CLOSED:
        return "The role is open, so this was not sent."
    if app.stage == "sourced":
        return "They never applied for this role."
    decision = await session.get(Decision, app.current_decision_id) if app.current_decision_id else None
    if standing_action(decision) not in UNDECIDED:
        return "You have since decided on this person, so this was not sent."
    return await why_not_tell(session, app)
