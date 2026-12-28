"""What the Twin notices about roles (B-13, B-18), what it has agreed to do
unasked, and what it did (B-15)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import distinct, func, select

from recruiter_ai.domain import role_signals
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import RequirementJudgment
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import InterviewFeedback, RoleReviewLink, RoleReviewResponse
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.repositories import NotFoundError, TenantRepository
from recruiter_ai.domain.role_editing import current_criteria, newest_per_criterion
from recruiter_ai.domain.working_agreements import AgreementsIn, as_rows
from recruiter_ai.http.deps import DbDep, PrincipalDep, RepoDep
from recruiter_ai.http.routes.team import AdminDep
from recruiter_ai.intelligence.explanation import readable

router = APIRouter(prefix="/v1", tags=["role-signals"])


@router.get("/role-signals")
async def get_role_signals(repo: RepoDep, hiring_goal_id: UUID | None = None) -> dict[str, Any]:
    """{role id: {health, suggestion}}, only for roles with something to say."""
    found = await role_signals.for_roles(repo, hiring_goal_id)
    return {str(g): {"health": s.health, "suggestion": s.suggestion} for g, s in found.items() if s.health or s.suggestion}


class AnswerIn(BaseModel):
    accept: bool


@router.post("/hiring-goals/{hiring_goal_id}/suggestions/{requirement_id}")
async def answer_suggestion(hiring_goal_id: UUID, requirement_id: UUID, payload: AnswerIn, repo: RepoDep, principal: PrincipalDep) -> dict[str, bool]:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None or not await role_signals.answer(repo, goal, requirement_id, accept=payload.accept, user_id=principal.user_id):
        raise NotFoundError("Requirement not found")
    await repo.session.flush()
    return {"changed": payload.accept}


@router.get("/settings/working-agreements")
async def get_agreements(db: DbDep, principal: PrincipalDep) -> list[dict[str, Any]]:
    return as_rows(await db.get(Organization, principal.organization_id))


@router.put("/settings/working-agreements")
async def put_agreements(payload: AgreementsIn, db: DbDep, admin: AdminDep) -> list[dict[str, Any]]:
    org = await db.get(Organization, admin.organization_id, with_for_update=True)
    org.working_agreements = {**(org.working_agreements or {}), **payload.model_dump(exclude_none=True)}
    await db.flush()
    return as_rows(org)


@router.get("/done-by-twin")
async def done_by_twin(db: DbDep, repo: RepoDep, hiring_goal_id: UUID | None = None, days: int = Query(7, ge=1, le=90)) -> list[dict[str, Any]]:
    """What the Twin did unasked, newest first. Read from the record, never estimated."""
    E = TimelineEvent
    stmt = (
        select(E, Candidate.name, HiringGoal.id, HiringGoal.title)
        .join(CandidateApplication, CandidateApplication.id == E.application_id)
        .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .join(HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id)
        .where(E.organization_id == repo.organization_id, E.event_data["automatic"].as_boolean().is_(True),
               E.created_at > datetime.now(UTC) - timedelta(days=days), Candidate.pii_cleared_at.is_(None))
        .order_by(E.created_at.desc()).limit(50))
    if hiring_goal_id:
        stmt = stmt.where(HiringGoal.id == hiring_goal_id)
    return [{"id": str(e.id), "title": e.title, "text": readable(e.why), "at": e.created_at.isoformat(), "actor": e.actor,
             "application_id": str(e.application_id),
             "candidate_name": name, "hiring_goal_id": str(gid), "role_title": title} for e, name, gid, title in (await db.execute(stmt)).all()]


# What the Twin did since the recruiter last looked: each kind is a set of
# timeline titles the Twin itself writes. Counted, never estimated; people are
# counted once per kind however many times the Twin touched them.
SINCE_KINDS: dict[str, tuple[tuple[str, ...], bool]] = {
    # kind: (titles, written by a Twin run (True) or by an agreed automatic task (False))
    "read": (("Role Fit Assessed",), True),
    "questions": (("Screening Question Prepared",), True),
    "answers": (("Screening Complete", "Screening Answer Inconclusive"), True),
    "feedback": (("Feedback Requested", "Feedback Reminder"), False),
    "rejection_drafts": (("Rejection Email Prepared",), False),
}
SINCE_LIMIT = timedelta(days=90)


# A must-have counts as met only when the resume shows it (the list's "Meets 4 of 4").
SHOWN_STATES = ("confirmed", "supported", "direct")
REPLIES_SHOWN = 3
# Timeline titles written when a candidate answers an interview invitation.
INTERVIEW_REPLIES = {"Interview Confirmed": "chose_time", "Candidate Asked for Other Times": "other_times"}


async def _meets_every_must_have(repo: TenantRepository, app_ids: list[UUID]) -> int:
    """Of these people, how many the Twin's current judgments show meeting every
    must-have of their role as it reads now. Counted from the judgments; a role
    with no must-haves counts nobody."""
    if not app_ids:
        return 0
    apps = (await repo.session.execute(repo.scoped(
        select(CandidateApplication).where(CandidateApplication.id.in_(app_ids)), CandidateApplication.organization_id))).scalars().all()
    by_goal: dict[UUID, list[UUID]] = {}
    for a in apps:
        by_goal.setdefault(a.hiring_goal_id, []).append(a.id)
    met = 0
    for goal_id, ids in by_goal.items():
        goal = await repo.get_hiring_goal(goal_id)
        reqs, speaks_for = await current_criteria(repo, goal) if goal else ([], {})
        must = {r.stable_id for r in reqs if r.importance == "must_have"}
        if not must:
            continue
        judgments = (await repo.session.execute(repo.scoped(
            select(RequirementJudgment).where(RequirementJudgment.application_id.in_(ids))
            .order_by(RequirementJudgment.created_at.desc()), RequirementJudgment.organization_id))).scalars().all()
        for app_id in ids:
            newest = newest_per_criterion([j for j in judgments if j.application_id == app_id], speaks_for)
            shown = {speaks_for[j.requirement_id] for j in newest if j.state in SHOWN_STATES}
            met += must <= shown
    return met


@router.get("/twin-since")
async def twin_since(db: DbDep, repo: RepoDep, since: datetime, hiring_goal_id: UUID | None = None) -> dict[str, Any]:
    """How many people the Twin read, asked about, heard back from, chased
    feedback for, or drafted a rejection for since `since`; of those read, how
    many meet every must-have; which clients answered, which candidates
    answered an interview invitation, and which interviewers sent feedback. All zeros means
    nothing happened, and the screen says nothing."""
    now = datetime.now(UTC)
    if since.tzinfo is None:
        raise HTTPException(422, "since needs a timezone")
    if since > now:
        raise HTTPException(422, "since is in the future")
    # A very old visit counts the last 90 days, and says so.
    floor = now - SINCE_LIMIT
    clamped = since < floor
    start = floor if clamped else since
    E = TimelineEvent
    counts: dict[str, int] = {}
    read_ids: list[UUID] = []
    for kind, (titles, by_run) in SINCE_KINDS.items():
        people = (
            select(distinct(E.application_id))
            .join(CandidateApplication, CandidateApplication.id == E.application_id)
            .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
            .where(E.organization_id == repo.organization_id, E.title.in_(titles), E.created_at > start,
                   Candidate.pii_cleared_at.is_(None))
        )
        by_twin = E.twin_run_id.is_not(None) if by_run else E.event_data["automatic"].as_boolean().is_(True)
        people = people.where(by_twin)
        if hiring_goal_id:
            people = people.where(CandidateApplication.hiring_goal_id == hiring_goal_id)
        ids = list((await db.execute(people)).scalars().all())
        counts[kind] = len(ids)
        if kind == "read":
            read_ids = ids
    # Of the people read since then, who meets every must-have now. Part of
    # "read", so it is never added to the total.
    counts["meets_all"] = await _meets_every_must_have(repo, read_ids)

    # What clients said, newest first: one answer per person per link.
    R, L = RoleReviewResponse, RoleReviewLink
    said = (
        select(R.verdict, R.application_id, L.reviewer_name, Candidate.name)
        .join(L, L.id == R.link_id)
        .join(CandidateApplication, CandidateApplication.id == R.application_id)
        .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .where(R.organization_id == repo.organization_id, R.updated_at > start, Candidate.pii_cleared_at.is_(None))
        .order_by(R.updated_at.desc())
    )
    if hiring_goal_id:
        said = said.where(L.hiring_goal_id == hiring_goal_id)
    replies = (await db.execute(said)).all()
    counts["client_replies"] = len(replies)

    # How candidates answered an interview invitation: the newest answer each.
    answered = (
        select(E.application_id, E.title, Candidate.name)
        .join(CandidateApplication, CandidateApplication.id == E.application_id)
        .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .where(E.organization_id == repo.organization_id, E.title.in_(INTERVIEW_REPLIES), E.actor == "candidate",
               E.created_at > start, Candidate.pii_cleared_at.is_(None))
        .order_by(E.created_at.desc(), E.id)
    )
    if hiring_goal_id:
        answered = answered.where(CandidateApplication.hiring_goal_id == hiring_goal_id)
    newest: dict[UUID, tuple[str, str | None]] = {}
    for app_id, title, name in (await db.execute(answered)).all():
        newest.setdefault(app_id, (INTERVIEW_REPLIES[title], name))
    counts["interview_replies"] = len(newest)

    # What interviewers sent through their own link; what the team wrote down itself is not news.
    F = InterviewFeedback
    sent = (
        select(F.application_id, F.interviewer_name, Candidate.name)
        .join(CandidateApplication, CandidateApplication.id == F.application_id)
        .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .where(F.organization_id == repo.organization_id, F.source == "external_link", F.status == "submitted",
               F.submitted_at > start, Candidate.pii_cleared_at.is_(None))
        .order_by(F.submitted_at.desc())
    )
    if hiring_goal_id:
        sent = sent.where(F.hiring_goal_id == hiring_goal_id)
    feedback = (await db.execute(sent)).all()
    counts["interviewer_feedback"] = len(feedback)
    total = sum(n for k, n in counts.items() if k != "meets_all")
    return {
        "since": start.isoformat(), "clamped": clamped, "counts": counts, "total": total,
        "client_replies": [{"verdict": v, "application_id": str(a), "reviewer": who, "candidate_name": name}
                           for v, a, who, name in replies[:REPLIES_SHOWN]],
        "interview_replies": [{"answer": answer, "application_id": str(a), "candidate_name": name}
                              for a, (answer, name) in list(newest.items())[:REPLIES_SHOWN]],
        "interviewer_feedback": [{"interviewer": who, "application_id": str(a), "candidate_name": name}
                                 for a, who, name in feedback[:REPLIES_SHOWN]],
    }
