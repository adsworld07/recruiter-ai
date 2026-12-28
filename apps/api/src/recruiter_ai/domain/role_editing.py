"""Correcting a live role, and copying one (B-03).

Criteria are versioned: an edit writes a new version and never touches a
decision already made. People read against the old version are then offered
for another read, which only the recruiter starts (D13, domain/staleness.py).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.enums import ConfirmationState, HiringGoalStatus, RequirementImportance, RequirementSource, RequirementType
from recruiter_ai.domain.models.ideal_candidates import CandidateCharacteristic, IdealCandidate
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.domain.public_jobs import CreatePublicJobInput, create_public_job
from recruiter_ai.domain.repositories import DomainError, NotFoundError, TenantRepository

logger = logging.getLogger(__name__)

EDITABLE = (HiringGoalStatus.PUBLISHED.value, HiringGoalStatus.EVALUATION_CONFIRMED.value)
_CARRIED = ("type", "evidence_needed", "unknown_policy", "adjacent_policy", "function_hint",
            "compiled_from_ideal_candidate_id", "compiled_from_ideal_candidate_version", "compiled_from_characteristic_stable_id")


class CriterionIn(BaseModel):
    stable_id: UUID | None = None  # None: a new one
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    importance: RequirementImportance


def same_words(a: Requirement, b: Requirement) -> bool:
    """Whether a judgment made against one still says something true about the other."""
    return (a.name.strip(), a.description.strip()) == (b.name.strip(), b.description.strip())


async def current_criteria(repo: TenantRepository, goal) -> tuple[list[Requirement], dict[UUID, UUID]]:
    """The role's criteria now, and which judged requirement rows still speak for
    them: {requirement row id: stable id}. Each version has its own rows, so a
    judgment made before an edit counts only while the words are the same (B-03)."""
    every = (
        await repo.session.execute(
            repo.scoped(select(Requirement).where(Requirement.hiring_goal_id == goal.id).order_by(Requirement.created_at),
                        Requirement.organization_id)
        )
    ).scalars().all()
    now = [r for r in every if r.version == goal.requirements_version]
    by_stable = {r.stable_id: r for r in now}
    return now, {r.id: r.stable_id for r in every if r.stable_id in by_stable and same_words(r, by_stable[r.stable_id])}


def newest_per_criterion(judgments, speaks_for) -> list:
    """One judgment per criterion: the newest (they come newest first) that still
    speaks for it. `speaks_for` maps a judged requirement row to its criterion now."""
    seen, out = set(), []
    for j in judgments:
        criterion = speaks_for.get(j.requirement_id)
        if criterion is not None and criterion not in seen:
            seen.add(criterion)
            out.append(j)
    return out


def resume_states(judgments, same_as: dict[str, str]) -> dict[str, str]:
    """{criterion row id now: what the resume showed}, for `current_with_aliases`."""
    newest = newest_per_criterion(judgments, {UUID(old): now for old, now in same_as.items()})
    return {same_as[str(j.requirement_id)]: j.state for j in newest}


async def current_with_aliases(repo: TenantRepository, goal) -> tuple[list[Requirement], dict[str, str]]:
    """The criteria now, and {requirement row id, any version: row id now} for
    joining what was judged or rated earlier."""
    reqs, still_says = await current_criteria(repo, goal)
    now_id = {r.stable_id: str(r.id) for r in reqs}
    return reqs, {str(old): now_id[stable] for old, stable in still_says.items()}


def _evidence_needed(name: str, description: str) -> str:
    return f"Evidence demonstrating: {name}. Context: {description or 'N/A'}"


async def _record_scorecard(
    session: AsyncSession, repo: TenantRepository, *, goal: HiringGoal, reqs: list[Requirement],
    source_goal_id: UUID, keep_narrative: bool, now: datetime,
) -> None:
    """The confirmed scorecard says the same as the criteria. The Twin describes the
    role and plans sourcing from it, so a list edited or copied without it would
    leave both working from the old one."""
    old = await repo.get_ideal_candidate(source_goal_id)
    why = {c.name: c.why_it_matters for c in await repo.list_candidate_characteristics(old.id)} if old else {}
    card = IdealCandidate(
        id=uuid4(), organization_id=goal.organization_id, hiring_goal_id=goal.id,
        version=old.version + 1 if old and source_goal_id == goal.id else 1,
        narrative=old.narrative if old and keep_narrative else None, status="confirmed",
        created_at=now, updated_at=now, confirmed_at=now,
    )
    session.add(card)
    await session.flush()
    for r in reqs:
        session.add(CandidateCharacteristic(
            id=uuid4(), stable_id=r.stable_id, organization_id=goal.organization_id, ideal_candidate_id=card.id, name=r.name,
            description=r.description, importance=r.importance, why_it_matters=why.get(r.name), source="explicit",
        ))


async def edit_criteria(
    session: AsyncSession, repo: TenantRepository, *, hiring_goal_id: UUID, criteria: list[CriterionIn],
    user_id: UUID, acknowledge_fairness_flags: bool = False,
) -> HiringGoal:
    from recruiter_ai.intelligence.fairness import lint_requirement

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    # Locked: two people saving at once must not both write the next version.
    await session.refresh(goal, with_for_update=True)
    if goal.status in (HiringGoalStatus.CLOSED.value, HiringGoalStatus.ACHIEVED.value):
        raise DomainError("goal_closed", "This role is closed, so what it looks for can't change.", 409)
    if goal.status not in EDITABLE:
        raise DomainError("not_confirmed_yet", "Finish setting up this role first.", 409)

    wanted = [c.model_copy(update={"name": c.name.strip(), "description": c.description.strip()}) for c in criteria]
    if any(not c.name for c in wanted):
        raise DomainError("name_required", "Every requirement needs a name.", 422)
    if len({c.name.lower() for c in wanted}) != len(wanted):
        raise DomainError("duplicate_requirement", "Two requirements have the same name.", 422)
    if not any(c.importance == RequirementImportance.MUST_HAVE for c in wanted):
        raise DomainError(
            "must_have_required",
            "Keep at least one must-have. Without one I can't tell who meets the bar, so I'd recommend no one.", 409)
    current = {r.stable_id: r for r in await repo.current_requirements(goal)}
    given = [c.stable_id for c in wanted if c.stable_id]
    if len(set(given)) != len(given) or any(sid not in current for sid in given):
        raise DomainError("stale_criteria", "These requirements changed since you opened them. Reload and try again.", 422)

    def unchanged(c: CriterionIn) -> bool:
        r = current.get(c.stable_id) if c.stable_id else None
        return r is not None and (r.name, r.description, r.importance) == (c.name, c.description or r.description, c.importance.value)

    if len(wanted) == len(current) and all(unchanged(c) for c in wanted):
        return goal

    # AI §6: only words the recruiter has just written are checked; the rest were
    # acknowledged when they were confirmed.
    flagged = [(c.name, f) for c in wanted if not unchanged(c) for f in lint_requirement(f"{c.name}. {c.description}")]
    if flagged and not acknowledge_fairness_flags:
        details = "; ".join(f'"{name}" mentions {f.characteristic} ("{f.matched}"): {f.suggestion}' for name, f in flagged)
        raise DomainError(
            "fairness_review_required",
            f"Some criteria mention protected characteristics. {details} Edit them, or confirm they are genuinely required for the job.",
            409)

    now = datetime.now(UTC)
    version = goal.requirements_version + 1
    for c in wanted:
        old = current.get(c.stable_id) if c.stable_id else None
        description = c.description or (old.description if old and old.name == c.name else c.name)
        carried = {k: getattr(old, k) for k in _CARRIED} if old else {
            "type": RequirementType.OTHER.value,
            "unknown_policy": "Insufficient evidence = Unknown",
            "adjacent_policy": "Related experience does not automatically satisfy the requirement.",
        }
        if old is None or (old.name, old.description) != (c.name, description):
            carried["evidence_needed"] = _evidence_needed(c.name, description)
        session.add(Requirement(
            id=uuid4(), stable_id=old.stable_id if old else uuid4(), organization_id=goal.organization_id, hiring_goal_id=goal.id,
            version=version, name=c.name, description=description, importance=c.importance.value,
            source=RequirementSource.CONFIRMED.value, confirmation_state=ConfirmationState.CONFIRMED.value, created_at=now, **carried,
        ))
    goal.requirements_version = version
    goal.updated_at = now
    await session.flush()
    await _record_scorecard(
        session, repo, goal=goal, reqs=list(await repo.current_requirements(goal)), source_goal_id=goal.id, keep_narrative=False, now=now)
    logger.info("hiring_goal.criteria_edited goal=%s user=%s version=%s fairness_acknowledged=%s", goal.id, user_id, version, bool(flagged))
    await session.flush()
    return goal


async def copy_role(session: AsyncSession, repo: TenantRepository, *, hiring_goal_id: UUID, user_id: UUID) -> HiringGoal:
    """The same role again, ready to publish: job text, form and criteria. No
    people, decisions or messages. Works from a closed role too."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    reqs = await repo.current_requirements(goal)
    job = await repo.get_public_job_for_goal(goal.id)
    if not reqs or job is None or goal.status in (HiringGoalStatus.DRAFT.value, HiringGoalStatus.JOB_DRAFTED.value):
        raise DomainError("nothing_to_copy", "Finish setting up this role before copying it.", 409)
    role = await repo.get_role_for_goal(goal.id)
    now = datetime.now(UTC)
    new = HiringGoal(
        organization_id=goal.organization_id, created_by=user_id, owner_user_id=user_id, title=goal.title, description_raw=goal.description_raw,
        goal_type=goal.goal_type, target_hires=goal.target_hires, status=HiringGoalStatus.EVALUATION_CONFIRMED.value,
        intent_version=1, requirements_version=1, policy_version=goal.policy_version, created_at=now, updated_at=now,
        client_name=goal.client_name, client_named=goal.client_named,
    )
    session.add(new)
    await session.flush()
    if role is not None:
        session.add(Role(
            organization_id=new.organization_id, hiring_goal_id=new.id, function_label=role.function_label,
            function_confidence=role.function_confidence, seniority=role.seniority, location=role.location, summary=role.summary,
            structured={k: v for k, v in (role.structured or {}).items() if k != "active_clarifications"},
        ))
    for r in reqs:
        session.add(Requirement(
            id=uuid4(), stable_id=uuid4(), organization_id=new.organization_id, hiring_goal_id=new.id, version=1, name=r.name,
            description=r.description, importance=r.importance, source=RequirementSource.CONFIRMED.value,
            confirmation_state=ConfirmationState.CONFIRMED.value, created_at=now,
            **{k: getattr(r, k) for k in _CARRIED if not k.startswith("compiled_from")},
        ))
    await create_public_job(session, repo, hiring_goal_id=new.id, data=CreatePublicJobInput(
        public_title=job.public_title, public_description=job.public_description, location=job.location, work_mode=job.work_mode,
        employment_type=job.employment_type, pay=job.pay, application_form=job.application_form))
    await session.flush()
    await _record_scorecard(
        session, repo, goal=new, reqs=list(await repo.current_requirements(new)), source_goal_id=goal.id, keep_narrative=True, now=now)
    await session.flush()
    return new
