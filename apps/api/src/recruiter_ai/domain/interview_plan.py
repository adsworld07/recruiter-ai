"""A role's interview plan (B-07) and what each interviewer should ask (B-11).

Rules only, no model. A plan is one to four rounds; without one, scheduling
works as before. Questions come from the requirements nothing has settled yet,
so an interview fills a real gap instead of repeating the resume.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import select

from recruiter_ai.domain.interviews import MAX_DURATION, MIN_DURATION
from recruiter_ai.domain.models.journey import Interview, InterviewFeedback
from recruiter_ai.domain.repositories import DomainError, TenantRepository
from recruiter_ai.domain.role_editing import current_with_aliases, resume_states
from recruiter_ai.intelligence.fairness import lint_requirement

MAX_STEPS = 4
MAX_QUESTIONS = 3
GOOD_RATING = 3
# "other" is a requirement nobody gave a kind: everything in an approved profile.
_HANDS_ON = ("skill", "experience", "function", "other")


class PlanStepIn(BaseModel):
    id: str | None = Field(default=None, max_length=36)
    name: str = Field(min_length=2, max_length=80)
    duration_minutes: int = Field(default=45, ge=MIN_DURATION, le=MAX_DURATION)
    interviewer_user_id: UUID | None = None
    interviewer_name: str | None = Field(default=None, max_length=120)
    interviewer_email: str | None = Field(default=None, max_length=320)
    covers: list[UUID] = Field(default_factory=list, max_length=20)  # Requirement.stable_id


def clean_steps(steps: list[PlanStepIn], known: set[UUID]) -> list[dict[str, Any]]:
    out, names = [], set()
    for s in steps:
        name = s.name.strip()
        if len(name) < 2 or name.lower() in names:
            raise DomainError("invalid_plan", "Give each round its own name.", 422)
        names.add(name.lower())
        if any(c not in known for c in s.covers):
            raise DomainError("stale_criteria", "The requirements changed since you opened this. Reload and try again.", 422)
        out.append({
            "id": s.id or str(uuid4()), "name": name, "duration_minutes": s.duration_minutes,
            "interviewer_user_id": str(s.interviewer_user_id) if s.interviewer_user_id else None,
            "interviewer_name": (s.interviewer_name or "").strip() or None,
            "interviewer_email": (s.interviewer_email or "").strip().lower() or None,
            "covers": [str(c) for c in dict.fromkeys(s.covers)],
        })
    return out


def suggest(requirements: list[Any]) -> list[dict[str, Any]]:
    """A starting point made from the criteria: a short call for the practical
    conditions, a skills round, and a team round when there is something for it."""
    def ids(match) -> list[str]:
        return [str(r.stable_id) for r in sorted(requirements, key=lambda r: r.importance != "must_have") if match(r)]

    rounds = [
        ("Introduction call", 30, ids(lambda r: r.type == "constraint")),
        ("Skills interview", 60, ids(lambda r: r.type in _HANDS_ON)),
        ("Team interview", 45, ids(lambda r: r.type not in (*_HANDS_ON, "constraint"))),
    ]
    return [{"id": None, "name": name, "duration_minutes": minutes, "interviewer_user_id": None, "interviewer_name": None,
             "interviewer_email": None, "covers": covers}
            for name, minutes, covers in rounds if covers or name == "Introduction call"]


def find_step(plan: list[dict[str, Any]], step_id: str | None) -> dict[str, Any] | None:
    return next((s for s in plan or [] if s.get("id") == step_id), None) if step_id else None


def round_covers(goal, requirements: list[Any], interview: Interview | None) -> list[str]:
    """What this interview is there to find out, as the plan says, by name."""
    step = find_step(goal.interview_plan, interview.plan_step if interview else None)
    by_id = {str(r.stable_id): r for r in requirements}
    covered = [by_id[c] for c in (step or {}).get("covers") or [] if c in by_id]
    return [r.name for r in covered if not lint_requirement(f"{r.name}. {r.description}")]


_WHY = {
    "supported": None,
    "partially_supported": "The resume partly shows it.",
    "adjacent": "The resume shows something close to it.",
    "contradicted": "Going by the resume, they don't meet it.",
    "absent": "The resume says they haven't done it.",
}
_SILENT = "The resume doesn't settle it."


def question_for(name: str, state: str | None) -> dict[str, str]:
    ask = (
        f"What have you done that comes closest to this: {name}?" if state in ("contradicted", "absent")
        else f"Can you walk me through a time you did this yourself: {name}? What did you decide, and what happened?"
    )
    return {"about": name, "ask": ask, "why": _WHY.get(state or "", _SILENT) or _SILENT}


async def questions_to_ask(repo: TenantRepository, app, goal, *, interview: Interview | None = None) -> list[dict[str, str]]:
    """Up to three questions about what is still open for this person: this
    round's own requirements first, then must-haves, then the rest."""
    reqs, same_as = await current_with_aliases(repo, goal)
    latest = await repo.get_latest_evaluation(app.id)
    states = resume_states(await repo.get_judgments(app.id, evaluation_id=latest.id if latest else None), same_as)
    rated_well: set[str] = set()
    for f in (await repo.session.execute(
        select(InterviewFeedback).where(InterviewFeedback.application_id == app.id, InterviewFeedback.status == "submitted",
                                        InterviewFeedback.organization_id == repo.organization_id))).scalars():
        rated_well |= {same_as.get(str(r.get("requirement_id")), "") for r in f.ratings if (r.get("rating") or 0) >= GOOD_RATING}
    step = find_step(goal.interview_plan, interview.plan_step if interview else None)
    covers = set((step or {}).get("covers") or [])
    still_open = [
        r for r in reqs
        if states.get(str(r.id)) != "supported" and str(r.id) not in rated_well
        and not lint_requirement(f"{r.name}. {r.description}")  # never put a protected detail in someone's mouth
    ]
    still_open.sort(key=lambda r: (str(r.stable_id) not in covers, r.importance != "must_have"))
    return [question_for(r.name, states.get(str(r.id))) for r in still_open[:MAX_QUESTIONS]]
