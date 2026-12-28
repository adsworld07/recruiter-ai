"""Recruiter control (G-05): decisions with reasons, overrides, 72 h undo, and
the "needs you" attention list. Every route is authenticated and scoped to the
caller's organization."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from recruiter_ai.domain.enums import AttentionStatus
from recruiter_ai.domain.interviews import format_slot
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import Interview
from recruiter_ai.domain.next_step import ACTION_LABELS
from recruiter_ai.domain.recruiter_decisions import (
    KINDS_NOT_RESOLVED_BY_DECISION,
    OUTCOMES,
    MissedEvidence,
    describe,
    record_decision,
    standing_action,
    undo_decision,
    withdraw_rejection_after_undo,
)
from recruiter_ai.domain.repositories import DomainError, NotFoundError
from recruiter_ai.http.deps import ArqDep, DbDep, PrincipalDep, RepoDep

router = APIRouter(prefix="/v1", tags=["recruiter-control"])


class MissedIn(BaseModel):
    requirement_id: UUID | None = None
    note: str = Field(min_length=1, max_length=2000)


class DecisionIn(BaseModel):
    action: Literal["advance", "hold", "reject", "offer_made", "offer_accepted", "offer_declined", "withdrew", "hired"]
    # Required except for offer made, offer accepted and hired (the domain enforces it).
    reason: str = Field(default="", max_length=2000)
    # "What did the Twin miss?" (optional, used when overriding the Twin).
    missed: list[MissedIn] = Field(default_factory=list, max_length=20)


class ResolveIn(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


def _label(principal) -> str:
    return principal.name or principal.email


@router.get("/applications/{application_id}/decisions")
async def list_decisions(application_id: UUID, db: DbDep, repo: RepoDep) -> list[dict[str, Any]]:
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")
    rows = (
        await db.execute(
            repo.scoped(
                select(Decision).where(Decision.application_id == application_id).order_by(Decision.created_at.desc()),
                Decision.organization_id,
            )
        )
    ).scalars().all()
    return [describe(d, is_current=d.id == app.current_decision_id) for d in rows]


@router.post("/applications/{application_id}/decisions", status_code=201)
async def create_decision(
    application_id: UUID, payload: DecisionIn, db: DbDep, repo: RepoDep, principal: PrincipalDep
) -> dict[str, Any]:
    decision = await record_decision(
        db,
        repo,
        application_id=application_id,
        action=payload.action,
        reason=payload.reason,
        user_id=principal.user_id,
        user_label=_label(principal),
        missed=[MissedEvidence(requirement_id=m.requirement_id, note=m.note) for m in payload.missed],
    )
    notice = None
    if payload.action != "reject":
        # A changed mind withdraws an unsent rejection email (D26).
        notice = await withdraw_rejection_after_undo(db, repo, application_id=application_id, user_id=principal.user_id)
    if payload.action == "offer_made" and (booked := await _still_booked(db, repo, application_id)):
        notice = f"{notice} {booked}" if notice else booked
    await db.commit()
    return {**describe(decision, is_current=True), "notice": notice}


async def _still_booked(db, repo, application_id: UUID) -> str | None:
    """An offer doesn't cancel an interview that hasn't happened yet: say so, in one sentence."""
    now = datetime.now(UTC)
    rows = (await db.execute(repo.scoped(
        select(Interview).where(Interview.application_id == application_id, Interview.status == "confirmed",
                                Interview.confirmed_start > now).order_by(Interview.confirmed_start),
        Interview.organization_id))).scalars().all()
    if not rows:
        return None
    first = rows[0]
    return (f"Their interview on {format_slot(first.confirmed_start, first.timezone, first.duration_minutes)} is still booked. "
            "Cancel it under Interviews if it isn't needed.")


class BulkDecisionIn(BaseModel):
    application_ids: list[UUID] = Field(min_length=1, max_length=200)
    # Outcomes (offer, hired, withdrew) are recorded one person at a time.
    action: Literal["advance", "hold", "reject"]
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/hiring-goals/{hiring_goal_id}/decisions")
async def decide_several(
    hiring_goal_id: UUID, payload: BulkDecisionIn, db: DbDep, repo: RepoDep, principal: PrincipalDep
) -> dict[str, Any]:
    """The same decision for several people (B-05). Each gets their own record and
    their own undo; anyone it can't decide is named with the reason."""
    if await repo.get_hiring_goal(hiring_goal_id) is None:
        raise NotFoundError("Hiring goal not found")
    if len(payload.reason.strip()) < 3:
        raise HTTPException(status_code=422, detail="A short reason is required for every recruiter decision.")
    ids = list(dict.fromkeys(payload.application_ids))
    people = {
        app.id: (app, name, decision)
        for app, name, decision in (
            await db.execute(
                select(CandidateApplication, Candidate.name, Decision)
                .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
                .outerjoin(Decision, Decision.id == CandidateApplication.current_decision_id)
                .where(CandidateApplication.organization_id == repo.organization_id,
                       CandidateApplication.hiring_goal_id == hiring_goal_id, CandidateApplication.id.in_(ids))
            )
        ).all()
    }
    decided, skipped = [], []
    for app_id in ids:
        app, name, current = people.get(app_id, (None, None, None))
        row = {"application_id": str(app_id), "candidate_name": name or "Unnamed candidate"}
        standing = standing_action(current)
        reason = None
        if app is None:
            reason = "Not on this role."
        elif app.stage == "sourced":
            reason = "They haven't applied yet."
        elif standing in OUTCOMES:
            reason = f"An outcome is recorded ({ACTION_LABELS[standing].lower()}). Change it on their page."
        if reason is None:
            try:
                async with db.begin_nested():
                    d = await record_decision(
                        db, repo, application_id=app_id, action=payload.action, reason=payload.reason,
                        user_id=principal.user_id, user_label=_label(principal))
                    if payload.action != "reject":
                        await withdraw_rejection_after_undo(db, repo, application_id=app_id, user_id=principal.user_id)
                decided.append({**row, "decision_id": str(d.id)})
                continue
            except DomainError as exc:
                reason = exc.message
        skipped.append({**row, "reason": reason})
    await db.commit()
    return {"decided": decided, "skipped": skipped}


@router.post("/applications/{application_id}/decisions/{decision_id}/undo")
async def undo(
    application_id: UUID, decision_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep
) -> dict[str, Any]:
    target = await db.get(Decision, decision_id)
    was_reject = target is not None and target.next_action == "recruiter_reject"
    restored = await undo_decision(
        db, repo, application_id=application_id, decision_id=decision_id,
        user_id=principal.user_id, user_label=_label(principal),
    )
    notice = None
    if was_reject:
        notice = await withdraw_rejection_after_undo(db, repo, application_id=application_id, user_id=principal.user_id)
    await db.commit()
    app = await repo.get_application(application_id)
    return {
        "current_decision": describe(restored, is_current=True) if app.current_decision_id else None,
        "message": "Decision undone." + (f" {notice}" if notice else ""),
        "notice": notice,
    }


@router.get("/attention")
async def list_attention(db: DbDep, repo: RepoDep, hiring_goal_id: UUID | None = None) -> list[dict[str, Any]]:
    """Open items that need a recruiter, newest first."""
    stmt = select(AttentionItem, CandidateApplication, Candidate, HiringGoal).join(
        CandidateApplication, CandidateApplication.id == AttentionItem.application_id
    ).join(Candidate, Candidate.id == CandidateApplication.candidate_id).join(
        HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id
    ).where(AttentionItem.status == AttentionStatus.OPEN.value)
    if hiring_goal_id is not None:
        stmt = stmt.where(AttentionItem.hiring_goal_id == hiring_goal_id)
    rows = (await db.execute(repo.scoped(stmt.order_by(AttentionItem.created_at.desc()), AttentionItem.organization_id))).all()
    # The uploaded file name identifies someone whose name could not be read.
    from recruiter_ai.domain.models.evidence import ResumeArtifact

    files: dict[UUID, str | None] = {}
    app_ids = list({app.id for _, app, _, _ in rows})
    if app_ids:
        for app_id, file_name in (
            await db.execute(
                repo.scoped(
                    select(ResumeArtifact.application_id, ResumeArtifact.file_name)
                    .where(ResumeArtifact.application_id.in_(app_ids))
                    .order_by(ResumeArtifact.created_at.desc()),
                    ResumeArtifact.organization_id,
                )
            )
        ).all():
            files.setdefault(app_id, file_name)
    return [
        {
            "id": str(item.id),
            "kind": (item.context or {}).get("kind") or item.reason,
            "title": (item.context or {}).get("title") or item.reason,
            "description": (item.context or {}).get("description"),
            "application_id": str(app.id),
            "hiring_goal_id": str(goal.id),
            "role_title": goal.title,
            "candidate_name": cand.name,
            "resume_filename": files.get(app.id),
            "created_at": item.created_at.isoformat() if item.created_at else None,
            # Screening approvals are settled by approve/decline, not here.
            "resolvable_here": (item.context or {}).get("kind") not in KINDS_NOT_RESOLVED_BY_DECISION,
        }
        for item, app, cand, goal in rows
    ]


@router.post("/attention/{item_id}/resolve")
async def resolve_attention(item_id: UUID, payload: ResolveIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, str]:
    item = (
        await db.execute(
            repo.scoped(select(AttentionItem).where(AttentionItem.id == item_id).with_for_update(), AttentionItem.organization_id)
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("Attention item not found")
    if item.status != AttentionStatus.OPEN.value:
        raise HTTPException(status_code=409, detail="This item is already resolved.")
    if (item.context or {}).get("kind") in KINDS_NOT_RESOLVED_BY_DECISION:
        raise HTTPException(status_code=409, detail="Approve or decline the screening question instead.")
    item.status = AttentionStatus.RESOLVED.value
    item.context = {
        **(item.context or {}),
        "resolved_by_user_id": str(principal.user_id),
        "resolved_at": datetime.now(UTC).isoformat(),
        "resolution": payload.note.strip(),
    }
    await db.commit()
    return {"id": str(item.id), "status": item.status}


# ---------------------------------------------------------------- G-28


@router.get("/hiring-goals/{hiring_goal_id}/re-evaluation")
async def re_evaluation_summary(hiring_goal_id: UUID, db: DbDep, repo: RepoDep) -> dict[str, Any]:
    from recruiter_ai.domain.staleness import stale_assessments

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    stale = await stale_assessments(db, repo, goal)
    return {
        "current_requirements_version": goal.requirements_version,
        "stale_count": len(stale),
        "application_ids": [str(s.application_id) for s in stale],
    }


@router.post("/hiring-goals/{hiring_goal_id}/re-evaluation")
async def start_re_evaluation(
    hiring_goal_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep, arq_pool: ArqDep
) -> dict[str, Any]:
    """Recruiter-triggered: re-run the Twin for candidates assessed against older
    criteria (G-28). Never automatic (D13). Reuses the parsed resume."""
    from uuid import uuid4

    from recruiter_ai.domain.enums import ProcessingJobStage, ProcessingJobStatus
    from recruiter_ai.domain.models.candidate import CandidateProcessingJob
    from recruiter_ai.domain.models.evidence import ResumeArtifact
    from recruiter_ai.domain.models.twin_run import TimelineEvent
    from recruiter_ai.domain.staleness import busy_application_ids, release_unapproved_screening, stale_assessments
    from recruiter_ai.infra.jobs import commit_then_enqueue

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    stale = await stale_assessments(db, repo, goal)
    await release_unapproved_screening(
        db, repo, [s.application_id for s in stale], actor_user_id=principal.user_id, actor_label=_label(principal)
    )
    busy = await busy_application_ids(db, repo, [s.application_id for s in stale])
    queued, skipped = [], []
    for item in stale:
        if item.application_id in busy:
            skipped.append({"application_id": str(item.application_id), "reason": "already in progress or waiting"})
            continue
        artifact = (
            await db.execute(
                repo.scoped(
                    select(ResumeArtifact)
                    .where(ResumeArtifact.application_id == item.application_id, ResumeArtifact.parse_status == "success")
                    .order_by(ResumeArtifact.created_at.desc()),
                    ResumeArtifact.organization_id,
                )
            )
        ).scalars().first()
        if artifact is None:
            skipped.append({"application_id": str(item.application_id), "reason": "no readable resume"})
            continue
        job = CandidateProcessingJob(
            id=uuid4(),
            organization_id=repo.organization_id,
            hiring_goal_id=goal.id,
            application_id=item.application_id,
            resume_artifact_id=artifact.id,
            status=ProcessingJobStatus.QUEUED.value,
            current_stage=ProcessingJobStage.RECEIVED.value,
        )
        db.add(job)
        db.add(TimelineEvent(
            organization_id=repo.organization_id,
            application_id=item.application_id,
            twin_run_id=None,
            title="Re-evaluation Requested",
            why=f"{_label(principal)} asked me to read them again against the current criteria (version {goal.requirements_version}).",
            event_data={"requested_by_user_id": str(principal.user_id), "from_version": item.evaluated_version},
            sort_key=int(datetime.now(UTC).timestamp()),
            actor="recruiter",
        ))
        await db.flush()
        queued.append(job.id)
    await commit_then_enqueue(db, arq_pool, queued)
    return {"queued": len(queued), "skipped": skipped}
