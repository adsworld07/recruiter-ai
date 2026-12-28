"""Two things worth saying about a role, both by counting (no model).

- Health (B-18): one sentence when something is off, nothing when it isn't.
- A suggestion (B-13): the recruiter keeps shortlisting people whose resume
  doesn't show a must-have, so perhaps it isn't one. It only asks. The criteria
  change when the recruiter says yes, and a "no" is remembered."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision, RequirementJudgment
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.domain.recruiter_decisions import standing_action
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.domain.role_editing import same_words
from recruiter_ai.domain.working_agreements import agreed
from recruiter_ai.intelligence.fairness import lint_requirement

QUIET = timedelta(days=7)
ENOUGH_READ = 5
ENOUGH_OVERRIDES = 3
_SHOWN = ("supported", "partially_supported", "adjacent")
# Past the recruiter's yes: shortlisted, or further.
_YES = ("advance", "offer_made", "offer_accepted", "hired")


@dataclass
class Signals:
    health: dict[str, Any] | None = None
    suggestion: dict[str, Any] | None = None
    # When the quiet week ran out, so an email says it once.
    quiet_since: datetime | None = None


def _missing(states: dict[UUID, str], r: Requirement) -> bool:
    """Read for it and not found. A requirement nobody has been read for counts for nothing."""
    return r.stable_id in states and states[r.stable_id] not in _SHOWN


def _days(span: timedelta) -> str:
    n = max(1, span.days)
    return f"{n} day{'' if n == 1 else 's'}"


async def for_roles(repo: TenantRepository, goal_id: UUID | None = None, now: datetime | None = None) -> dict[UUID, Signals]:
    """Signals for every open role (or one), with a fixed number of queries."""
    now, db = now or datetime.now(UTC), repo.session
    org = await db.get(Organization, repo.organization_id)

    def mine(model, *where):
        return select(model).where(model.organization_id == repo.organization_id, *where)

    goals = {g.id: g for g in (await db.execute(mine(
        HiringGoal, HiringGoal.status.not_in(("closed", "achieved")), *([HiringGoal.id == goal_id] if goal_id else [])))).scalars()}
    if not goals:
        return {}
    live_since = {j.hiring_goal_id: j.published_at for j in (await db.execute(mine(
        PublicJob, PublicJob.hiring_goal_id.in_(goals), PublicJob.status == "published"))).scalars() if j.published_at}
    reqs: dict[UUID, list[Requirement]] = {}
    every = list((await db.execute(mine(Requirement, Requirement.hiring_goal_id.in_(goals)))).scalars())
    for r in every:
        if r.version == goals[r.hiring_goal_id].requirements_version:
            reqs.setdefault(r.hiring_goal_id, []).append(r)
    now_by_stable = {r.stable_id: r for rows in reqs.values() for r in rows}
    speaks_for = {r.id: r.stable_id for r in every if r.stable_id in now_by_stable and same_words(r, now_by_stable[r.stable_id])}
    apps = {a.id: (a, name, decision) for a, name, decision in (await db.execute(
        select(CandidateApplication, Candidate.name, Decision)
        .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .outerjoin(Decision, Decision.id == CandidateApplication.current_decision_id)
        .where(CandidateApplication.organization_id == repo.organization_id, CandidateApplication.hiring_goal_id.in_(goals),
               CandidateApplication.stage != "sourced", Candidate.pii_cleared_at.is_(None))
        .order_by(CandidateApplication.created_at))).all()}
    strong: dict[UUID, datetime] = {}
    for gid, app_id, at in (await db.execute(
        select(Decision.hiring_goal_id, Decision.application_id, Decision.created_at)
        .where(Decision.organization_id == repo.organization_id, Decision.hiring_goal_id.in_(goals),
               Decision.created_by == "twin", Decision.lane == "1"))).all():
        if app_id in apps and (gid not in strong or at > strong[gid]):
            strong[gid] = at
    states: dict[UUID, dict[UUID, str]] = {}  # application -> stable requirement -> state, newest
    for app_id, rid, state in (await db.execute(
        select(RequirementJudgment.application_id, RequirementJudgment.requirement_id, RequirementJudgment.state)
        .where(RequirementJudgment.organization_id == repo.organization_id, RequirementJudgment.requirement_id.in_(speaks_for))
        .order_by(RequirementJudgment.created_at.desc()))).all() if speaks_for else []:
        if app_id in apps:
            states.setdefault(app_id, {}).setdefault(speaks_for[rid], state)

    out: dict[UUID, Signals] = {}
    for gid, goal in goals.items():
        mine_apps = [x for x in apps.values() if x[0].hiring_goal_id == gid]
        read = [states[a.id] for a, _, _ in mine_apps if a.id in states]
        musts = [r for r in reqs.get(gid, []) if r.importance == "must_have"]
        s = out[gid] = Signals()
        started = live_since.get(gid)
        if started and not mine_apps and now - started >= QUIET:
            s.health = {"kind": "no_applicants", "text": f"Open for {_days(now - started)} and nobody has applied yet.", "action": "share"}
        elif started and len(read) >= ENOUGH_READ and agreed(org, "warn_no_strong_match"):
            quiet_from = max(started, strong.get(gid, started))
            if now - quiet_from >= QUIET:
                missing = sorted(((sum(_missing(st, r) for st in read), r) for r in musts), key=lambda x: -x[0])
                text, action = f"No strong match in {_days(now - quiet_from)}.", None
                if missing and missing[0][0] * 2 >= len(read):
                    text, action = f"{text} {missing[0][0]} of {len(read)} people don't show {missing[0][1].name}.", "edit_criteria"
                s.health, s.quiet_since = {"kind": "no_strong_match", "text": text, "action": action}, quiet_from + QUIET
        if len(musts) < 2:
            continue  # the only must-have can't be given up
        yes = [(states[a.id], name) for a, name, d in mine_apps if a.id in states and standing_action(d) in _YES]
        best: tuple[int, Requirement, list[str]] | None = None
        for r in musts:
            if str(r.stable_id) in (goal.dismissed_suggestions or []) or lint_requirement(f"{r.name}. {r.description}"):
                continue
            without = [name or "Unnamed candidate" for st, name in yes if _missing(st, r)]
            if len(without) >= ENOUGH_OVERRIDES and len(without) * 2 > len(yes) and (best is None or len(without) > best[0]):
                best = (len(without), r, without)
        if best:
            s.suggestion = {
                "requirement_id": str(best[1].stable_id), "requirement": best[1].name, "people": best[2],
                "text": f"You've shortlisted {best[0]} people whose resume doesn't show {best[1].name}. Make it a nice-to-have?"}
    return out


async def answer(repo: TenantRepository, goal: HiringGoal, stable_id: UUID, *, accept: bool, user_id: UUID) -> bool:
    """Change the criterion, or remember the "no". False when it isn't one of the role's."""
    from recruiter_ai.domain.role_editing import CriterionIn, edit_criteria

    now = list(await repo.current_requirements(goal))
    if all(r.stable_id != stable_id for r in now):
        return False
    if accept:
        await edit_criteria(repo.session, repo, hiring_goal_id=goal.id, user_id=user_id, acknowledge_fairness_flags=True, criteria=[
            CriterionIn(stable_id=r.stable_id, name=r.name, description=r.description,
                        importance="nice_to_have" if r.stable_id == stable_id else r.importance) for r in now])
    else:
        goal.dismissed_suggestions = sorted({*(goal.dismissed_suggestions or []), str(stable_id)})
    return True
