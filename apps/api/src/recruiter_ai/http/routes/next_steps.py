"""Who is waiting on whom, across every role (B-01). Read-only and derived:
see domain/next_step.py for the rule. One request: a fixed number of queries, plus one
pool read per role where someone waits on the recruiter (D42). Never more per person."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import or_, select

from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.next_step import Standing, in_turn, load_standings, loose_ends
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.twin.search_room.needs_you import strengths
from recruiter_ai.http.deps import RepoDep

router = APIRouter(prefix="/v1", tags=["next-steps"])

# A closed role can still have an unsent email or an uncancelled interview.
CLOSED_LOOKBACK = timedelta(days=30)
_SHOWN = ("you", "interviewer", "candidate")


async def overview(
    repo: TenantRepository, *, hiring_goal_id: UUID | None = None, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    stmt = (
        select(CandidateApplication, Candidate, HiringGoal)
        .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .join(HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id)
        .where(
            CandidateApplication.organization_id == repo.organization_id,
            or_(HiringGoal.status.not_in(("closed", "achieved")), HiringGoal.closed_at > now - CLOSED_LOOKBACK),
        )
    )
    if hiring_goal_id is not None:
        stmt = stmt.where(CandidateApplication.hiring_goal_id == hiring_goal_id)
    rows = (await repo.session.execute(stmt)).all()
    standings = await load_standings(repo, [a for a, _, _ in rows], now=now)
    files: dict[UUID, str | None] = {}
    if rows:
        for app_id, name in (
            await repo.session.execute(
                select(ResumeArtifact.application_id, ResumeArtifact.file_name)
                .where(ResumeArtifact.organization_id == repo.organization_id,
                       ResumeArtifact.application_id.in_([a.id for a, _, _ in rows]))
                .order_by(ResumeArtifact.created_at.desc())
            )
        ).all():
            files.setdefault(app_id, name)

    people: list[tuple[Any, Any, datetime, UUID, dict[str, Any]]] = []
    roles: dict[UUID, dict[str, Any]] = {}
    for app, cand, goal in rows:
        standing: Standing = standings[app.id]
        step = standing.step
        role = roles.setdefault(goal.id, {
            "hiring_goal_id": str(goal.id), "title": goal.title, "status": goal.status,
            "candidates": 0, "needs_you": 0, "not_told": 0, "reading": 0, "phases": {},
        })
        role["candidates"] += 1
        # "Now:" on Home (D48): a resume whose reading job is open right now.
        if standing.facts.reading and not standing.facts.erased:
            role["reading"] += 1
        role["phases"][step.phase] = role["phases"].get(step.phase, 0) + 1
        if step.who == "you":
            role["needs_you"] += 1
        # Telling people is the recruiter's choice, so it isn't a task; it is never hidden either.
        if "not_told" in loose_ends(standing.facts):
            role["not_told"] += 1
        if step.who not in _SHOWN:
            continue
        people.append((app.id, step, app.created_at, goal.id, {
            "application_id": str(app.id), "hiring_goal_id": str(goal.id), "role_title": goal.title,
            "candidate_name": cand.name, "resume_filename": files.get(app.id), "next_step": step.as_dict(),
        }))
    strength = await strengths(repo, [(pid, step, goal_id) for pid, step, _, goal_id, _ in people])
    order = in_turn([(pid, step, at, goal_id) for pid, step, at, goal_id, _ in people], strength)
    shown = {pid: out for pid, *_, out in people}
    return {"as_of": now.isoformat(), "people": [shown[pid] for pid in order], "roles": list(roles.values())}



@router.get("/next-steps")
async def next_steps(repo: RepoDep, hiring_goal_id: UUID | None = None) -> dict[str, Any]:
    return await overview(repo, hiring_goal_id=hiring_goal_id)
