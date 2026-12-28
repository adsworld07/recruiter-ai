from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.twin.search_room.tools import get_candidate_statistics

@dataclass
class HiringGoalContext:
    id: UUID
    title: str
    status: str


@dataclass
class PublicJobContext:
    version: str | None
    title: str | None
    description: str | None


@dataclass
class IdealCandidateContext:
    id: UUID | None
    version: int
    status: str
    narrative: str | None
    characteristics: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class EvaluationContext:
    version: int
    status: str


@dataclass
class CandidatePoolContext:
    total: int
    processing: int
    evaluated: int
    promising: int
    needs_review: int
    not_a_match: int


@dataclass
class SearchRoomContext:
    """The foundational truth object for a Search Room session."""
    organization_id: UUID
    hiring_goal_id: UUID
    conversation_id: str | None
    
    hiring_goal: HiringGoalContext
    public_job: PublicJobContext
    ideal_candidate: IdealCandidateContext
    evaluation: EvaluationContext
    candidate_pool: CandidatePoolContext
    
    selected_candidate_id: UUID | None = None
    recent_history: list[dict[str, Any]] = field(default_factory=list)
    selected_application_id: UUID | None = None
    active_filters: dict[str, Any] = field(default_factory=dict)


async def build_search_room_context(
    repo: TenantRepository,
    hiring_goal_id: UUID,
    conversation_id: str | None = None,
    selected_application_id: UUID | None = None,
    active_filters: dict[str, Any] | None = None,
    conversation_history: list[Any] | None = None,
) -> SearchRoomContext | None:
    """Deterministically builds the Search Room context from the domain layer."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        return None
        
    # Get current requirements / Ideal Candidate
    ic = await repo.get_ideal_candidate(hiring_goal_id)
    ic_ctx = IdealCandidateContext(
        id=ic.id if ic else None,
        version=ic.version if ic else 0,
        status=ic.status if ic else "not_created",
        narrative=ic.narrative if ic else None,
        characteristics=[]
    )
    if ic:
        chars = await repo.list_candidate_characteristics(ic.id)
        ic_ctx.characteristics = [
            {"id": str(c.id), "name": c.name, "importance": c.importance} 
            for c in chars
        ]

    # Candidate Pool stats
    stats = await get_candidate_statistics(repo, hiring_goal_id)
    # Lanes, as the rest of the product counts them (chat audit 0.5); the
    # stage keys read here before never existed, so the model saw zeros.
    pool_ctx = CandidatePoolContext(
        total=stats.total_candidates,
        processing=stats.by_lane.get("none", 0),
        evaluated=stats.evaluated_count,
        promising=stats.by_lane.get("1", 0),
        needs_review=stats.by_lane.get("4", 0) + stats.by_lane.get("2", 0),
        not_a_match=stats.by_lane.get("3", 0),
    )

    # Look up application ID if a candidate is selected
    selected_candidate_id = None
    if selected_application_id:
        app = await repo.get_application(selected_application_id)
        if app and app.hiring_goal_id == hiring_goal_id:
            selected_candidate_id = app.candidate_id
        else:
            # Enforce ownership/validity
            selected_application_id = None

    # Convert ActionLogs into a concise dictionary representation for the LLM
    recent_history_dicts = []
    if conversation_history:
        # Keep only the last 5 turns to prevent context window bloat
        for log in conversation_history[-5:]:
            turn_dict = {"role": log.role, "content": log.content}
            if getattr(log, "tool_calls", None):
                turn_dict["tools_used"] = log.tool_calls
            if getattr(log, "intent", None):
                turn_dict["intent"] = log.intent
            recent_history_dicts.append(turn_dict)
            
    # Default to the most recent conversation_id if available
    conv_id = conversation_id
    if not conv_id and conversation_history:
        conv_id = conversation_history[-1].conversation_id

    return SearchRoomContext(
        organization_id=goal.organization_id,
        hiring_goal_id=goal.id,
        conversation_id=conv_id,
        hiring_goal=HiringGoalContext(
            id=goal.id,
            title=goal.title,
            status=goal.status,
        ),
        public_job=PublicJobContext(
            version=None, # TBD: Implement actual job extraction
            title=goal.title,
            description=None
        ),
        ideal_candidate=ic_ctx,
        evaluation=EvaluationContext(
            version=ic_ctx.version,
            status=ic_ctx.status
        ),
        candidate_pool=pool_ctx,
        selected_candidate_id=selected_candidate_id,
        selected_application_id=selected_application_id,
        active_filters=active_filters or {},
        recent_history=recent_history_dicts,
    )
