from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.enums import GoalType, HiringGoalStatus
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.domain.repositories import DomainError, NotFoundError, TenantRepository
from recruiter_ai.domain.requirements import RequirementDraft, bump_requirement_rows


class CreateHiringGoalInput(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description_raw: str = Field(min_length=1)
    target_hires: int = Field(default=1, ge=1)


class ReplaceRequirementsInput(BaseModel):
    requirements: list[RequirementDraft]


async def create_hiring_goal(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    created_by: UUID,
    data: CreateHiringGoalInput,
) -> HiringGoal:
    now = datetime.now(UTC)
    goal = HiringGoal(
        organization_id=repo.organization_id,
        created_by=created_by,
        owner_user_id=created_by,
        title=data.title,
        description_raw=data.description_raw,
        goal_type=GoalType.HIRE.value,
        target_hires=data.target_hires,
        status=HiringGoalStatus.DRAFT.value,
        intent_version=1,
        requirements_version=1,
        policy_version=1,
        created_at=now,
        updated_at=now,
    )
    session.add(goal)
    await session.flush()
    session.add(
        Role(
            organization_id=repo.organization_id,
            hiring_goal_id=goal.id,
            structured={},
        )
    )
    await session.flush()
    return goal


async def replace_requirements(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    hiring_goal_id: UUID,
    data: ReplaceRequirementsInput,
) -> HiringGoal:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")

    new_version = goal.requirements_version + 1
    rows = bump_requirement_rows(
        organization_id=repo.organization_id,
        hiring_goal_id=goal.id,
        new_version=new_version,
        drafts=data.requirements,
    )
    for payload in rows:
        session.add(Requirement(**payload))
    goal.requirements_version = new_version
    goal.updated_at = datetime.now(UTC)
    await session.flush()
    return goal


async def add_twin_proposed_requirements(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    hiring_goal_id: UUID,
    drafts: list[RequirementDraft],
) -> HiringGoal:
    """Store Twin proposals as a new version. All remain confirmation_state=proposed."""
    forced = [
        d.model_copy(
            update={
                "source": d.source,
                "confirmation_state": d.confirmation_state,
                "stable_id": d.stable_id or uuid4(),
            }
        )
        for d in drafts
    ]
    return await replace_requirements(
        session,
        repo,
        hiring_goal_id=hiring_goal_id,
        data=ReplaceRequirementsInput(requirements=forced),
    )


class InvalidStateTransitionError(DomainError):
    def __init__(self, current: str, target: str) -> None:
        super().__init__("invalid_state_transition", f"Cannot transition from {current} to {target}", 400)


def transition_status(goal: HiringGoal, new_status: str) -> None:
    """Enforce state machine transitions."""
    if goal.status == new_status:
        return

    # Define allowed transitions
    allowed = {
        HiringGoalStatus.DRAFT.value: {HiringGoalStatus.JOB_DRAFTED.value},
        HiringGoalStatus.JOB_DRAFTED.value: {HiringGoalStatus.JOB_CONFIRMED.value, HiringGoalStatus.DRAFT.value},
        HiringGoalStatus.JOB_CONFIRMED.value: {HiringGoalStatus.EVALUATION_GENERATING.value, HiringGoalStatus.EVALUATION_CONFIRMED.value},
        HiringGoalStatus.EVALUATION_GENERATING.value: {HiringGoalStatus.EVALUATION_DRAFTED.value, HiringGoalStatus.JOB_CONFIRMED.value},
        HiringGoalStatus.EVALUATION_DRAFTED.value: {HiringGoalStatus.EVALUATION_CONFIRMED.value, HiringGoalStatus.EVALUATION_GENERATING.value},
        HiringGoalStatus.EVALUATION_CONFIRMED.value: {HiringGoalStatus.PUBLISHED.value},
        # PUBLISHED can go to CLOSED, PAUSED etc (but out of scope of creation flow mostly, just allow for later)
        HiringGoalStatus.PUBLISHED.value: {HiringGoalStatus.CLOSED.value, HiringGoalStatus.PAUSED.value},
    }

    allowed_next = allowed.get(goal.status, set())
    if new_status not in allowed_next:
        raise InvalidStateTransitionError(goal.status, new_status)

    goal.status = new_status
    goal.updated_at = datetime.now(UTC)


async def add_chat_message(
    session: AsyncSession,
    repo: TenantRepository,
    hiring_goal_id: UUID,
    role: str,
    content: str,
) -> None:
    from recruiter_ai.domain.models.hiring import HiringGoalMessage
    msg = HiringGoalMessage(
        organization_id=repo.organization_id,
        hiring_goal_id=hiring_goal_id,
        role=role,
        content=content,
        created_at=datetime.now(UTC),
    )
    session.add(msg)
    await session.flush()

