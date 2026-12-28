import hashlib
import re
from collections import Counter
from typing import Any
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, text

from recruiter_ai.domain.reading_jobs import newest_job, wake_for_answer
from recruiter_ai.intelligence import interview_evidence
from recruiter_ai.intelligence.fairness import phone_numbers
from recruiter_ai.infra.uploads import MAX_BULK_FILES, UploadRejected, read_resume_upload
from recruiter_ai.domain import compensation
from recruiter_ai.domain.duplicates import same_person
from recruiter_ai.domain.recruiter_decisions import describe as describe_decision
from recruiter_ai.infra.jobs import commit_then_enqueue
from recruiter_ai.domain.candidates import CreateCandidateInput, create_candidate_application
from recruiter_ai.domain.models.evidence import RequirementJudgment, ResumeArtifact
from recruiter_ai.domain.shown_evidence import supporting
from recruiter_ai.intelligence.explanation import credit_answers, readable
from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.resume_intake import add_resume, already_on_role
from recruiter_ai.domain.enums import ProcessingJobStatus, ProcessingJobStage
from recruiter_ai.domain.next_step import load_standings
from recruiter_ai.domain.repositories import DomainError, NotFoundError
from recruiter_ai.domain.role_editing import current_criteria
from recruiter_ai.http.deps import DbDep, LlmDep, PrincipalDep, RepoDep, ArqDep
from recruiter_ai.http.routes.team import AdminDep
from recruiter_ai.intelligence.attention import create_unknown_function_attention
from recruiter_ai.intelligence.resume import extract_text_from_docx, extract_text_from_pdf
from recruiter_ai.infra.storage import store_file
from recruiter_ai.agents.investigation import InvestigationAgent, InvestigationReport
from datetime import UTC, datetime

router = APIRouter(prefix="/v1", tags=["candidates"])
# G-33: test-only endpoints. Mounted by `create_app` only when APP_ENV is
# development or test; never in production.
test_router = APIRouter(prefix="/v1", tags=["test-only"])


class ApplicationOut(BaseModel):
    candidate_id: UUID
    application_id: UUID
    hiring_goal_id: UUID
    eligibility_status: str
    stage: str
    stage_label: str | None = None
    shortlisting_status: str | None = None
    shortlisting_label: str | None = None
    investigation_status: str | None = None
    waiting_for: str
    current_lane: str | None = None
    name: str | None
    email: str | None
    phone: str | None = None
    linkedin_url: str | None = None
    custom_answers: dict[str, Any] | None = None
    source: str
    pii_cleared: bool
    created_at: str
    sourcing_run_id: UUID | None = None
    source_platform: str | None = None
    external_profile_url: str | None = None
    processing_status: str | None = None
    processing_error: str | None = None
    # How the newest resume was read ("success", "unreadable", ...), so the
    # candidate page can say it could not be read instead of "still reading".
    resume_status: str | None = None
    resume_filename: str | None = None
    # F-02: the Twin's view and the recruiter's decision, never merged into one
    # label; B-01: where they are and what is next (domain/next_step.py).
    twin_lane: str | None = None
    twin_judgment: str | None = None
    recruiter_decision: dict[str, Any] | None = None
    next_step: dict[str, Any] | None = None
    pay: dict[str, Any] | None = None
    # Other entries that look like this person (domain/duplicates.py). Never merged.
    same_person: list[dict[str, Any]] = Field(default_factory=list)


def _not_accepting(status: str, *, code: str) -> DomainError:
    if status == "closed":
        return DomainError(code, "This role is closed, so it no longer takes new candidates.", 409)
    return DomainError(code, "Confirm the hiring requirements and publish the role before adding candidates.", 409)


@router.post("/hiring-goals/{hiring_goal_id}/candidates", status_code=201)
async def add_candidate(
    hiring_goal_id: UUID,
    payload: CreateCandidateInput,
    db: DbDep,
    repo: RepoDep,
) -> dict[str, str]:
    from fastapi import HTTPException
    from recruiter_ai.domain.enums import HiringGoalStatus
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal and goal.status not in (HiringGoalStatus.EVALUATION_CONFIRMED.value, HiringGoalStatus.PUBLISHED.value):
        raise _not_accepting(goal.status, code="GOAL_NOT_ACTIVE")
    created = await create_candidate_application(db, repo, hiring_goal_id=hiring_goal_id, data=payload)
    return {
        "candidate_id": str(created.candidate_id),
        "application_id": str(created.application_id),
        "eligibility_status": created.eligibility_status.value,
    }


@router.post("/hiring-goals/{hiring_goal_id}/bulk-resume", status_code=201)
async def bulk_upload_resumes(
    hiring_goal_id: UUID,
    db: DbDep,
    repo: RepoDep,
    arq_pool: ArqDep,
    files: list[UploadFile] = File(...),
) -> dict[str, Any]:
    job_ids = []
    
    # Pre-fetch goal to ensure it exists
    from fastapi import HTTPException
    from recruiter_ai.domain.enums import HiringGoalStatus
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise NotFoundError("Goal not found")
    if goal.status != HiringGoalStatus.PUBLISHED.value:
        raise _not_accepting(goal.status, code="GOAL_NOT_PUBLISHED")
        
    # G-13: bounded batch; every file is size-capped and type-checked by content.
    if len(files) > MAX_BULK_FILES:
        raise HTTPException(
            status_code=422,
            detail=f"Upload at most {MAX_BULK_FILES} resumes at a time.",
        )
    rejected: list[dict[str, str]] = []
    duplicates: list[dict[str, str | None]] = []
    for file in files:
        if not file.filename:
            continue
        try:
            validated = await read_resume_upload(file)
        except UploadRejected as exc:
            # Reported back instead of silently skipped.
            rejected.append({"filename": file.filename, "code": exc.code, "message": exc.message})
            continue
        job_id = await add_resume(db, repo, hiring_goal_id=hiring_goal_id, resume=validated)
        if job_id is not None:
            job_ids.append(str(job_id))
        else:
            held = await already_on_role(db, repo, hiring_goal_id=hiring_goal_id, sha=hashlib.sha256(validated.content).hexdigest())
            duplicates.append({"filename": file.filename, "candidate_name": held[0] if held else None})

    # G-08: queue only after the commit.
    await commit_then_enqueue(db, arq_pool, [UUID(j) for j in job_ids])
    return {"job_ids": job_ids, "rejected": rejected, "duplicates": duplicates}


class CandidateBrief(BaseModel):
    name: str | None
    function: str | None
    email: str | None = None
    source: str | None = None
    phone: str | None = None
    linkedin_url: str | None = None
    custom_answers: dict[str, Any] | None = None
    profile: dict[str, Any] | None = None
    # Current pay, expected pay and notice period, as stated; None: not stated.
    pay: dict[str, Any] | None = None

class CriterionAssessmentOut(BaseModel):
    characteristic_id: str | None = None
    name: str
    assessment: str
    is_core: bool = True

class ApplicationListOut(BaseModel):
    application_id: UUID
    hiring_goal_id: UUID | None = None
    candidate: CandidateBrief
    stage: str
    stage_label: str | None = None
    shortlisting_status: str | None = None
    shortlisting_label: str | None = None
    investigation_status: str | None = None
    judgment: str | None
    lane: str | None = None
    eligibility: str
    attention: bool
    explanation: str | None
    created_at: str
    updated_at: str
    criteria: list[CriterionAssessmentOut] = []
    sourcing_run_id: UUID | None = None
    source_platform: str | None = None
    external_profile_url: str | None = None
    processing_status: str | None = None
    processing_error: str | None = None
    # Why the recruiter is needed (the newest open attention item), so lists can
    # say "Approve the screening question" instead of a generic "needs you".
    attention_kind: str | None = None
    attention_title: str | None = None
    # The resume as read: "success", "unreadable", ... and the uploaded file
    # name, which identifies a person whose name could not be read.
    resume_status: str | None = None
    resume_filename: str | None = None
    # D32: for someone the recruiter added who hasn't applied: not_invited | draft | queued | approved_not_sent | sending | unconfirmed | sent | not_sent
    invitation_state: str | None = None
    # F-02: the Twin's view and the recruiter's decision, never merged into one
    # label; B-01: where they are and what is next (domain/next_step.py).
    twin_lane: str | None = None
    twin_judgment: str | None = None
    recruiter_decision: dict[str, Any] | None = None
    next_step: dict[str, Any] | None = None


@router.get("/hiring-goals/{hiring_goal_id}/applications")
async def list_applications(
    hiring_goal_id: UUID,
    repo: RepoDep,
    sourcing_run_id: UUID | None = None,
    source_platform: str | None = None,
    processing_status: str | None = None,
    phones: bool = False,
) -> list[ApplicationListOut]:
    """The people on a role. `phones` also reads the number written on each
    resume, for the download; the list, refreshed often, leaves it out."""
    from sqlalchemy import select
    from recruiter_ai.domain.models.evidence import RequirementJudgment
    from recruiter_ai.domain.models.sourcing import SourcingCandidateLink

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hiring goal not found")

    apps = await repo.list_applications_for_goal(hiring_goal_id)
    if not apps:
        return []

    app_ids = [a.id for a in apps]

    # Batch fetch sourcing candidate links
    links_res = await repo.session.execute(
        select(SourcingCandidateLink).where(
            SourcingCandidateLink.application_id.in_(app_ids),
            SourcingCandidateLink.organization_id == repo.organization_id,
        )
    )
    link_map = {l.application_id: l for l in links_res.scalars().all()}

    # Batch fetch candidates
    c_ids = [a.candidate_id for a in apps]
    candidates = await repo.list_candidates_by_ids(c_ids)
    c_map = {c.id: c for c in candidates}

    # Open attention items: whether, and why, each candidate needs the recruiter.
    from recruiter_ai.domain.models.attention import AttentionItem
    from recruiter_ai.domain.models.evidence import ResumeArtifact

    attention_rows = (
        await repo.session.execute(
            repo.scoped(
                select(AttentionItem)
                .where(AttentionItem.hiring_goal_id == hiring_goal_id, AttentionItem.status == "open")
                .order_by(AttentionItem.created_at.desc()),
                AttentionItem.organization_id,
            )
        )
    ).scalars().all()
    # Deterministic: an item that names its kind beats a generic one, then newest.
    attention_rows = sorted(
        attention_rows,
        key=lambda i: (bool((i.context or {}).get("kind")), i.created_at, str(i.id)),
        reverse=True,
    )
    attention_map: dict[UUID, AttentionItem] = {}
    for item in attention_rows:
        if item.application_id is not None:
            attention_map.setdefault(item.application_id, item)
    apps_with_attention = set(attention_map)

    artifact_rows = (
        await repo.session.execute(
            repo.scoped(
                select(ResumeArtifact.application_id, ResumeArtifact.parse_status, ResumeArtifact.file_name)
                .where(ResumeArtifact.application_id.in_(app_ids))
                .order_by(ResumeArtifact.created_at.desc()),
                ResumeArtifact.organization_id,
            )
        )
    ).all()
    artifact_map: dict[UUID, tuple[str | None, str | None]] = {}
    for app_id_, parse_status_, file_name_ in artifact_rows:
        artifact_map.setdefault(app_id_, (parse_status_, file_name_))

    phone_map: dict[UUID, str] = {}
    if phones:
        latest: dict[UUID, str] = {}
        for app_id_, text_ in (await repo.session.execute(repo.scoped(
            select(ResumeArtifact.application_id, ResumeArtifact.extracted_text)
            .where(ResumeArtifact.application_id.in_(app_ids)).order_by(ResumeArtifact.created_at.desc()),
            ResumeArtifact.organization_id,
        ))).all():
            latest.setdefault(app_id_, text_ or "")
        phone_map = {k: found[0] for k, text_ in latest.items() if (found := phone_numbers(text_))}

    # D32: where each held person's invitation to apply stands.
    from recruiter_ai.domain import candidate_messages as _cm
    from recruiter_ai.domain.models.journey import CandidateMessage as _Msg

    held_ids = [a.id for a in apps if a.stage == "sourced"]
    invitation_map: dict[UUID, str] = {}
    if held_ids:
        inv_rows = (
            await repo.session.execute(
                select(_Msg).where(
                    _Msg.application_id.in_(held_ids),
                    _Msg.organization_id == repo.organization_id,
                    _Msg.kind == _cm.MessageKind.APPLY_INVITATION.value,
                    _Msg.status != _cm.MessageStatus.CANCELLED.value,
                )
            )
        ).scalars().all()
        invitation_map = {m.application_id: _cm.delivery_state(m) for m in inv_rows}

    # Batch fetch decisions
    d_ids = [a.current_decision_id for a in apps if a.current_decision_id]
    decisions = await repo.list_decisions_by_ids(d_ids)
    d_map = {d.id: d for d in decisions}

    # Batch fetch jobs, investigations, and screening sessions for authoritative workflow stages
    from recruiter_ai.domain.models.investigation import Investigation, ScreeningSession
    from recruiter_ai.domain.workflow_stage import determine_application_workflow_stage

    jobs_res = await repo.session.execute(
        select(CandidateProcessingJob)
        .where(
            CandidateProcessingJob.application_id.in_(app_ids),
            CandidateProcessingJob.organization_id == repo.organization_id,
        )
        .order_by(CandidateProcessingJob.created_at.desc())
    )
    job_map = {}
    for j in jobs_res.scalars().all():
        if j.application_id not in job_map:
            job_map[j.application_id] = j

    invs_res = await repo.session.execute(
        select(Investigation)
        .where(
            Investigation.application_id.in_(app_ids),
            Investigation.organization_id == repo.organization_id,
        )
        .order_by(Investigation.created_at.desc())
    )
    inv_map = {}
    for inv in invs_res.scalars().all():
        if inv.application_id not in inv_map:
            inv_map[inv.application_id] = inv

    ss_res = await repo.session.execute(
        select(ScreeningSession)
        .where(
            ScreeningSession.application_id.in_(app_ids),
            ScreeningSession.organization_id == repo.organization_id,
        )
        .order_by(ScreeningSession.created_at.desc())
    )
    ss_map = {}
    for ss in ss_res.scalars().all():
        if ss.application_id not in ss_map:
            ss_map[ss.application_id] = ss

    goal = await repo.get_hiring_goal(hiring_goal_id)
    app_criteria_map: dict[UUID, list[CriterionAssessmentOut]] = {a.id: [] for a in apps}
    reqs, still_says = await current_criteria(repo, goal) if goal else ([], {})
    if app_ids and reqs:
        rows = await repo.session.execute(
            repo.scoped(
                select(RequirementJudgment)
                .where(RequirementJudgment.application_id.in_(app_ids))
                .order_by(RequirementJudgment.created_at.desc()),
                RequirementJudgment.organization_id,
            )
        )
        judged: dict[tuple[UUID, UUID], RequirementJudgment] = {}
        for j in rows.scalars():
            if (stable := still_says.get(j.requirement_id)) is not None:
                judged.setdefault((j.application_id, stable), j)
        for a in apps:
            app_criteria_map[a.id] = [
                CriterionAssessmentOut(
                    characteristic_id=str(req.compiled_from_characteristic_stable_id or req.id), name=req.name,
                    assessment=assessment_label(judged[a.id, req.stable_id].state) if (a.id, req.stable_id) in judged else "Unknown",
                    is_core=req.importance == "must_have",
                )
                for req in reqs
            ]

    standings = await load_standings(repo, list(apps))

    results = []
    for a in apps:
        c = c_map.get(a.candidate_id)
        d = d_map.get(a.current_decision_id) if a.current_decision_id else None
        
        func = None
        if d and d.function_state:
            func = d.function_state.get("candidate_function")

        stage_info = determine_application_workflow_stage(
            app=a,
            has_open_attention=(a.id in apps_with_attention),
            latest_job=job_map.get(a.id),
            latest_inv=inv_map.get(a.id),
            latest_screening=ss_map.get(a.id),
            latest_decision=d,
        )
            
        cand_prof = c.normalized_profile if (c and c.normalized_profile) else {}
        link = link_map.get(a.id)
        latest_job = job_map.get(a.id)

        s_run_id = link.sourcing_run_id if link else None
        s_platform = link.source_platform if link else (
            a.source.split("sourcing:")[1] if (a.source and a.source.startswith("sourcing:")) else (
                c.source.split("sourcing:")[1] if (c and c.source and c.source.startswith("sourcing:")) else None
            )
        )
        ext_url = link.external_profile_url if link else (
            cand_prof.get("external_profile_url") or cand_prof.get("linkedin_url")
        )
        proc_status = (
            latest_job.status.value if (latest_job and hasattr(latest_job.status, "value"))
            else (latest_job.status if latest_job else None)
        )
        proc_error = (
            latest_job.last_error_detail
            if (latest_job and (proc_status == ProcessingJobStatus.FAILED.value
                                or latest_job.last_error_code == "DAILY_AI_LIMIT"))
            else None
        )

        # Filters
        if sourcing_run_id and s_run_id != sourcing_run_id:
            continue
        if source_platform and (s_platform or "").lower() != source_platform.lower():
            continue
        if processing_status and (proc_status or "").lower() != processing_status.lower():
            continue

        results.append(ApplicationListOut(
            application_id=a.id,
            hiring_goal_id=a.hiring_goal_id,
            candidate=CandidateBrief(
                name=(c.name if c else None) or None,
                function=func,
                email=c.email if c else None,
                source=c.source if c else None,
                phone=cand_prof.get("phone") or (phone_map.get(a.id) if c is None or c.pii_cleared_at is None else None),
                linkedin_url=cand_prof.get("linkedin_url"),
                custom_answers=cand_prof.get("custom_answers"),
                profile=cand_prof if cand_prof else None,
                pay=compensation.view(c.pay if c else None),
            ),
            stage=a.stage,
            stage_label=stage_info.stage_label,
            shortlisting_status=stage_info.shortlisting_status,
            shortlisting_label=stage_info.shortlisting_label,
            investigation_status=stage_info.investigation_status,
            judgment=d.decision_type if d else None,
            lane=d.lane if d else a.current_lane,
            eligibility=a.eligibility_status,
            attention=(a.id in apps_with_attention),
            explanation=readable(d.reason) if d else None,
            created_at=a.created_at.isoformat(),
            updated_at=a.updated_at.isoformat(),
            criteria=app_criteria_map.get(a.id, []),
            sourcing_run_id=s_run_id,
            source_platform=s_platform,
            external_profile_url=ext_url,
            processing_status=proc_status,
            processing_error=proc_error,
            attention_kind=_attention_kind(attention_map.get(a.id)),
            attention_title=_attention_title(attention_map.get(a.id)),
            resume_status=artifact_map.get(a.id, (None, None))[0],
            resume_filename=artifact_map.get(a.id, (None, None))[1],
            invitation_state=(invitation_map.get(a.id, "not_invited") if a.stage == "sourced" else None),
            **standings[a.id].as_fields(),
        ))
    return results


def _attention_kind(item) -> str | None:
    if item is None:
        return None
    return str((item.context or {}).get("kind") or item.reason)


def _attention_title(item) -> str | None:
    if item is None:
        return None
    return str((item.context or {}).get("title") or item.reason)


@router.get("/applications/{application_id}")
async def get_application(application_id: UUID, repo: RepoDep) -> ApplicationOut:
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")
    candidate = await repo.get_candidate(app.candidate_id)
    if candidate is None:
        raise NotFoundError("Candidate not found")

    from sqlalchemy import select
    from recruiter_ai.domain.models.investigation import Investigation, ScreeningSession
    from recruiter_ai.domain.workflow_stage import determine_application_workflow_stage

    open_att = await repo.list_open_attention(application_id)
    has_open_attention = len(open_att) > 0

    latest_job_res = await repo.session.execute(
        select(CandidateProcessingJob)
        .where(
            CandidateProcessingJob.application_id == application_id,
            CandidateProcessingJob.organization_id == repo.organization_id,
        )
        .order_by(CandidateProcessingJob.created_at.desc())
        .limit(1)
    )
    latest_job = latest_job_res.scalars().first()

    latest_inv_res = await repo.session.execute(
        select(Investigation)
        .where(
            Investigation.application_id == application_id,
            Investigation.organization_id == repo.organization_id,
        )
        .order_by(Investigation.created_at.desc())
        .limit(1)
    )
    latest_inv = latest_inv_res.scalars().first()

    latest_ss_res = await repo.session.execute(
        select(ScreeningSession)
        .where(
            ScreeningSession.application_id == application_id,
            ScreeningSession.organization_id == repo.organization_id,
        )
        .order_by(ScreeningSession.created_at.desc())
        .limit(1)
    )
    latest_ss = latest_ss_res.scalars().first()

    # The standing decision, not the newest row: an undone decision is history.
    latest_decision = await repo.get_current_decision(application_id)

    stage_info = determine_application_workflow_stage(
        app=app,
        has_open_attention=has_open_attention,
        latest_job=latest_job,
        latest_inv=latest_inv,
        latest_screening=latest_ss,
        latest_decision=latest_decision,
    )

    cand_prof = candidate.normalized_profile or {}
    from recruiter_ai.domain.models.sourcing import SourcingCandidateLink
    s_link_res = await repo.session.execute(
        select(SourcingCandidateLink).where(
            SourcingCandidateLink.application_id == application_id,
            SourcingCandidateLink.organization_id == repo.organization_id,
        )
    )
    s_link = s_link_res.scalars().first()
    s_run_id = s_link.sourcing_run_id if s_link else None
    s_platform = s_link.source_platform if s_link else (
        app.source.split("sourcing:")[1] if (app.source and app.source.startswith("sourcing:")) else (
            candidate.source.split("sourcing:")[1] if (candidate.source and candidate.source.startswith("sourcing:")) else None
        )
    )
    ext_url = s_link.external_profile_url if s_link else (
        cand_prof.get("external_profile_url") or cand_prof.get("linkedin_url")
    )
    proc_status = (
        latest_job.status.value if (latest_job and hasattr(latest_job.status, "value"))
        else (latest_job.status if latest_job else None)
    )
    proc_error = (
        latest_job.last_error_detail
        if (latest_job and (proc_status == ProcessingJobStatus.FAILED.value
                            or latest_job.last_error_code == "DAILY_AI_LIMIT"))
        else None
    )

    resume_row = (
        await repo.session.execute(
            repo.scoped(
                select(ResumeArtifact.parse_status, ResumeArtifact.extracted_text, ResumeArtifact.file_name)
                .where(ResumeArtifact.application_id == application_id)
                .order_by(ResumeArtifact.created_at.desc())
                .limit(1),
                ResumeArtifact.organization_id,
            )
        )
    ).first()
    resume_status, resume_text, resume_file = resume_row or (None, None, None)
    phones = phone_numbers(resume_text or "") if candidate.pii_cleared_at is None else []

    return ApplicationOut(
        candidate_id=candidate.id,
        application_id=app.id,
        hiring_goal_id=app.hiring_goal_id,
        eligibility_status=app.eligibility_status,
        stage=app.stage,
        stage_label=stage_info.stage_label,
        shortlisting_status=stage_info.shortlisting_status,
        shortlisting_label=stage_info.shortlisting_label,
        investigation_status=stage_info.investigation_status,
        waiting_for=app.waiting_for,
        current_lane=app.current_lane,
        name=candidate.name,
        email=candidate.email,
        phone=cand_prof.get("phone") or (phones[0] if phones else None),
        linkedin_url=cand_prof.get("linkedin_url"),
        custom_answers=cand_prof.get("custom_answers"),
        source=candidate.source,
        pii_cleared=candidate.pii_cleared_at is not None,
        created_at=app.created_at.isoformat(),
        sourcing_run_id=s_run_id,
        source_platform=s_platform,
        external_profile_url=ext_url,
        processing_status=proc_status,
        processing_error=proc_error,
        resume_status=resume_status,
        resume_filename=resume_file,
        pay=compensation.view(candidate.pay),
        same_person=await same_person(repo.session, repo.organization_id, candidate, app.hiring_goal_id),
        **(await load_standings(repo, [app]))[app.id].as_fields(),
    )



class PayIn(BaseModel):
    """Only the fields sent are changed; an empty one is cleared."""

    current_ctc: str | None = Field(default=None, max_length=compensation.MAX_LENGTH)
    expected_ctc: str | None = Field(default=None, max_length=compensation.MAX_LENGTH)
    notice_period: str | None = Field(default=None, max_length=compensation.MAX_LENGTH)


@router.put("/applications/{application_id}/pay")
async def set_pay(application_id: UUID, payload: PayIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    """What the recruiter knows about pay and notice period. Never part of a match."""
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")
    candidate = await repo.get_candidate(app.candidate_id)
    if candidate is None or candidate.pii_cleared_at is not None:
        raise DomainError("erased", "This candidate's data was erased.", 409)
    candidate.pay = compensation.merge(candidate.pay, compensation.stated_by(
        "recruiter", payload.model_dump(exclude_unset=True), user_id=principal.user_id))
    candidate.updated_at = datetime.now(UTC)
    await db.commit()
    return compensation.view(candidate.pay)


@router.get("/candidates/{candidate_id}")
async def get_candidate(candidate_id: UUID, repo: RepoDep) -> dict[str, str | None | bool]:
    candidate = await repo.get_candidate(candidate_id)
    if candidate is None:
        raise NotFoundError("Candidate not found")
    return {
        "id": str(candidate.id),
        "name": candidate.name,
        "email": candidate.email,
        "source": candidate.source,
        "pii_cleared": candidate.pii_cleared_at is not None,
    }


# G-15 (D5: India, DPDP Act): a person's right to a copy of their data and to
# its erasure. Admin only: both act on a person across every search.


@router.get("/candidates/{candidate_id}/export")
async def export_candidate_data(candidate_id: UUID, db: DbDep, admin: AdminDep) -> Response:
    from recruiter_ai.domain.erasure import CandidateNotFound, export_candidate

    try:
        data = await export_candidate(db, organization_id=admin.organization_id, candidate_id=candidate_id)
    except CandidateNotFound:
        raise NotFoundError("Candidate not found")
    import json

    return Response(
        content=json.dumps(data, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="candidate-{candidate_id}.json"'},
    )


class EraseCandidateBody(BaseModel):
    confirm: bool = False
    request_reference: str | None = None  # e.g. the candidate's email thread or ticket id


@router.post("/candidates/{candidate_id}/erase")
async def erase_candidate_data(candidate_id: UUID, body: EraseCandidateBody, db: DbDep, admin: AdminDep) -> dict[str, Any]:
    from recruiter_ai.domain.erasure import CandidateNotFound, erase_candidate
    from recruiter_ai.domain.erasure_log import NotWrittenDown
    from recruiter_ai.infra.storage import delete_file

    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Erasure cannot be undone. Send confirm: true to erase this person's data.",
        )
    try:
        result = await erase_candidate(
            db,
            organization_id=admin.organization_id,
            candidate_id=candidate_id,
            actor_user_id=admin.user_id,
            delete_file=delete_file,
        )
    except CandidateNotFound:
        raise NotFoundError("Candidate not found")
    except NotWrittenDown:
        raise HTTPException(
            status_code=503, detail="Nothing was erased: file storage did not answer. Try again in a few minutes.") from None
    await db.commit()
    return {
        "candidate_id": str(candidate_id),
        "already_erased": result.already_erased,
        "applications": result.applications,
        "files_deleted": result.files_deleted,
        "emails_stopped": result.emails_stopped,
        "jobs_cancelled": result.jobs_cancelled,
        "request_reference": body.request_reference,
    }


class UnknownFunctionBody(BaseModel):
    detail: str | None = None


@router.post("/applications/{application_id}/unknown-function")
async def mark_unknown_function(
    application_id: UUID,
    payload: UnknownFunctionBody,
    db: DbDep,
    repo: RepoDep,
) -> dict[str, str]:
    """Foundation hook: function-unknown creates AttentionItem, never assumes compatibility."""
    application = await repo.get_application(application_id)
    if application is None:
        raise NotFoundError("Application not found")
    item = await create_unknown_function_attention(
        db,
        repo,
        hiring_goal_id=application.hiring_goal_id,
        application_id=application.id,
        detail=payload.detail,
    )
    return {"attention_item_id": str(item.id), "status": item.status}


class EmailIn(BaseModel):
    email: EmailStr


@router.put("/applications/{application_id}/email")
async def correct_candidate_email(application_id: UUID, payload: EmailIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    """Correct a candidate's email (after a bounce or a typo). Sends nothing:
    anything unsent goes back to a draft that needs approval for the new address."""
    from recruiter_ai.domain.candidate_contact import correct_email

    result = await correct_email(db, repo, application_id, str(payload.email), user_id=principal.user_id,
                                 by=principal.name or principal.email)
    await db.commit()
    return result


class NameIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)


@router.put("/applications/{application_id}/name")
async def set_candidate_name(application_id: UUID, payload: NameIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    """Say who someone is when their file didn't (a scan, a photo). The name is
    never evidence: nothing is read or judged again."""
    from recruiter_ai.domain.models.candidate import Candidate
    from recruiter_ai.domain.models.twin_run import TimelineEvent

    name = " ".join(payload.name.split())
    if not name:
        raise HTTPException(status_code=422, detail="Type their name.")
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")
    await _not_erased(db, application_id)
    candidate = await db.get(Candidate, app.candidate_id)
    if (candidate.name or "") == name:
        return {"name": name, "changed": False}
    had = bool((candidate.name or "").strip())
    candidate.name = name
    db.add(TimelineEvent(
        organization_id=repo.organization_id, application_id=app.id, twin_run_id=None,
        title="Name Corrected" if had else "Name Added", why=f"{principal.name or principal.email} typed it in.",
        event_data={"by_user_id": str(principal.user_id)}, sort_key=150, actor="recruiter",
    ))
    await db.commit()
    return {"name": name, "changed": True}


async def _not_erased(db, application_id: UUID) -> None:
    """Nothing new is stored about, or read for, someone whose data was erased (F1)."""
    from recruiter_ai.domain.erasure_guard import PersonErased, hold_person

    try:
        await hold_person(db, application_id=application_id)
    except PersonErased:
        raise HTTPException(status_code=409, detail="This person's data was erased. If they apply again, add them as a new candidate.") from None


@router.post("/applications/{application_id}/resume")
async def upload_resume(
    application_id: UUID,
    db: DbDep,
    repo: RepoDep,
    arq_pool: ArqDep,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")

    # G-13: size-capped read, type decided by content (was: a bare ValueError -> 500).
    validated = await read_resume_upload(file)
    await _not_erased(db, application_id)
    file_bytes, mime = validated.content, validated.mime_type

    content_sha256 = hashlib.sha256(file_bytes).hexdigest()

    # Check if this exact file is already uploaded for this application
    existing_job = await newest_job(db, app.id, organization_id=repo.organization_id, content_sha256=content_sha256)

    if existing_job:
        return {
            "application_id": str(app.id),
            "processing_job_id": str(existing_job.id),
            "status": existing_job.status,
            "already_here": True,
        }

    s3_key = await store_file(content_sha256, file_bytes, organization_id=repo.organization_id)

    artifact = ResumeArtifact(
        id=uuid4(),
        organization_id=repo.organization_id,
        candidate_id=app.candidate_id,
        application_id=app.id,
        s3_key=s3_key,
        content_sha256=content_sha256,
        file_name=file.filename,
        mime_type=mime,
        parse_status="pending",
        extracted_text=None,
        parse_version=None,
    )
    db.add(artifact)
    await db.flush()

    if app.stage == "sourced":
        # D32: the recruiter supplied their resume, so the hold ends and it is read now.
        from recruiter_ai.sourcing.invitations import event as _timeline_event

        app.stage = "applied"
        db.add(_timeline_event(app, "Resume Added", "You added their resume. I'm reading it now.", {}, actor="recruiter"))

    job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=repo.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        resume_artifact_id=artifact.id,
        status=ProcessingJobStatus.QUEUED.value,
        current_stage=ProcessingJobStage.RECEIVED.value,
    )
    db.add(job)
    # A readable document now exists: the "upload a resume" requests are settled.
    from recruiter_ai.domain.models.attention import AttentionItem

    for item in (
        await db.execute(
            repo.scoped(
                select(AttentionItem).where(
                    AttentionItem.application_id == app.id,
                    AttentionItem.status == "open",
                    AttentionItem.reason.in_(("nothing_to_read", "unreadable_resume")),
                ),
                AttentionItem.organization_id,
            )
        )
    ).scalars():
        item.status = "resolved"
        item.resolved_at = datetime.now(UTC)
    app.waiting_for = "none"
    await db.flush()
    app_id_str, job_id, job_status = str(app.id), job.id, job.status

    # G-08: queue only after the commit.
    await commit_then_enqueue(db, arq_pool, [job_id])

    return {
        "application_id": app_id_str,
        "processing_job_id": str(job_id),
        "status": job_status,
        "already_here": False,
    }


@router.get("/processing-jobs/{job_id}")
async def get_processing_job(job_id: UUID, db: DbDep, repo: RepoDep) -> dict[str, Any]:
    # G-07: authenticated and tenant-scoped; another organization's job is a 404.
    from sqlalchemy import select

    result = await db.execute(
        repo.scoped(
            select(CandidateProcessingJob).where(CandidateProcessingJob.id == job_id),
            CandidateProcessingJob.organization_id,
        )
    )
    job = result.scalars().first()
    if not job:
        raise NotFoundError("Job not found")
    return {
        "id": str(job.id),
        "status": job.status,
        "current_stage": job.current_stage,
        "attempts": job.attempts,
        "application_id": str(job.application_id)
    }


class ResumeMetadataOut(BaseModel):
    has_resume: bool
    filename: str | None = None
    mime_type: str | None = None
    file_size: int | None = None
    content_sha256: str | None = None
    created_at: str | None = None
    preview_type: str | None = None  # "pdf" | "docx" | "text" | "unsupported" | "missing_file"
    docx_html: str | None = None
    # S2: a self-reported profile document (plain text written by Recruiter AI).
    text_content: str | None = None


@router.get("/applications/{application_id}/resume", response_model=ResumeMetadataOut)
async def get_application_resume(application_id: UUID, repo: RepoDep) -> ResumeMetadataOut:
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")

    artifact = await repo.get_resume_artifact(application_id)
    if artifact is None:
        return ResumeMetadataOut(has_resume=False)

    candidate = await repo.get_candidate(app.candidate_id)
    candidate_name = candidate.name if candidate and candidate.name else "candidate"
    clean_name = re.sub(r"[^\w\s-]", "", candidate_name).strip().replace(" ", "_")

    ext = "bin"
    mime = artifact.mime_type or ""
    if "pdf" in mime or (artifact.file_name or "").lower().endswith(".pdf"):
        ext = "pdf"
    elif "wordprocessingml" in mime or (artifact.file_name or "").lower().endswith(".docx"):
        ext = "docx"
    elif "msword" in mime or (artifact.file_name or "").lower().endswith(".doc"):
        ext = "doc"

    filename = artifact.file_name or f"{clean_name}_Resume.{ext}"

    from recruiter_ai.infra.storage import read_file
    try:
        file_bytes = read_file(artifact.s3_key)
    except (FileNotFoundError, OSError):
        return ResumeMetadataOut(
            has_resume=True,
            filename=filename,
            mime_type=artifact.mime_type,
            file_size=None,
            content_sha256=artifact.content_sha256,
            created_at=artifact.created_at.isoformat() if artifact.created_at else None,
            preview_type="missing_file",
        )

    file_size = len(file_bytes)
    preview_type = "unsupported"
    docx_html = None
    text_content = None

    if "pdf" in mime or filename.lower().endswith(".pdf"):
        preview_type = "pdf"
    elif ("wordprocessingml" in mime or filename.lower().endswith(".docx")) and not filename.lower().endswith(".doc"):
        try:
            from recruiter_ai.intelligence.file_reader import docx_to_html

            docx_html = await docx_to_html(file_bytes)  # F2: never opened inside the API
            preview_type = "docx"
        except Exception:
            preview_type = "unsupported"
    elif mime == "text/plain":
        preview_type = "text"
        text_content = file_bytes.decode("utf-8", errors="replace")
    else:
        preview_type = "unsupported"

    return ResumeMetadataOut(
        has_resume=True,
        filename=filename,
        mime_type=artifact.mime_type,
        file_size=file_size,
        content_sha256=artifact.content_sha256,
        created_at=artifact.created_at.isoformat() if artifact.created_at else None,
        preview_type=preview_type,
        docx_html=docx_html,
        text_content=text_content,
    )


@router.get("/applications/{application_id}/resume/file")
async def get_application_resume_file(
    application_id: UUID,
    repo: RepoDep,
    download: bool = False,
) -> Response:
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")

    artifact = await repo.get_resume_artifact(application_id)
    if artifact is None:
        raise NotFoundError("Resume not found")

    candidate = await repo.get_candidate(app.candidate_id)
    candidate_name = candidate.name if candidate and candidate.name else "candidate"
    clean_name = re.sub(r"[^\w\s-]", "", candidate_name).strip().replace(" ", "_")

    ext = "bin"
    mime = artifact.mime_type or "application/octet-stream"
    if "pdf" in mime or (artifact.file_name or "").lower().endswith(".pdf"):
        ext = "pdf"
    elif "wordprocessingml" in mime or (artifact.file_name or "").lower().endswith(".docx"):
        ext = "docx"
    elif "msword" in mime or (artifact.file_name or "").lower().endswith(".doc"):
        ext = "doc"

    filename = artifact.file_name or f"{clean_name}_Resume.{ext}"

    from recruiter_ai.infra.storage import read_file
    try:
        file_bytes = read_file(artifact.s3_key)
    except (FileNotFoundError, OSError):
        raise NotFoundError("The resume file is missing. Upload it again.") from None

    disposition = "attachment" if download else "inline"
    safe_filename = quote(filename)

    headers = {
        "Content-Disposition": f'{disposition}; filename="{filename}"; filename*=UTF-8\'\'{safe_filename}',
        "Cache-Control": "private, no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return Response(content=file_bytes, media_type=mime, headers=headers)



@router.get("/applications/{application_id}/story")
async def get_story(application_id: UUID, repo: RepoDep) -> dict[str, Any]:
    """Everything known about this person per requirement, with its source (B-09)."""
    from recruiter_ai.domain import candidate_story

    app = await repo.get_application(application_id)
    if not app:
        raise NotFoundError("Application not found")
    return await candidate_story.build(repo, app, await repo.get_hiring_goal(app.hiring_goal_id))


@router.get("/hiring-goals/{hiring_goal_id}/compare")
async def compare_people(hiring_goal_id: UUID, repo: RepoDep, ids: list[UUID] = Query(min_length=2, max_length=4)) -> dict[str, Any]:
    """Two to four people side by side. It never says who to choose."""
    from recruiter_ai.domain import candidate_story

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=422, detail="Choose different people to compare.")
    people = await candidate_story.side_by_side(repo, goal, ids)
    if people is None:
        raise NotFoundError("Application not found")
    return {"people": people}


@router.get("/applications/{application_id}/evidence")
async def list_evidence(application_id: UUID, repo: RepoDep) -> list[dict[str, Any]]:
    app = await repo.get_application(application_id)
    if not app:
        raise NotFoundError("Application not found")
    evidence = await repo.list_evidence(application_id)
    return [
        {
            "id": str(e.id),
            "requirement_id": str(e.requirement_id) if e.requirement_id else None,
            "verbatim_text": e.verbatim_text,
            "state": e.state,
            "verified": e.verified,
        }
        for e in evidence
    ]


def assessment_label(state: str) -> str:
    if state in ("confirmed", "supported", "direct"):
        return "Strong evidence"
    if state in ("adjacent", "partially_supported"):
        return "Related evidence"
    if state in ("unknown", "absent", "not_assessable"):
        return "Unknown"
    return state or "Unknown"


def _count(n: int) -> str:
    return f"{n} requirement{'' if n == 1 else 's'}"


@router.get("/applications/{application_id}/judgment")
async def get_judgment(application_id: UUID, repo: RepoDep) -> dict[str, Any]:
    # The newest row only locates the role and version to read; everything this
    # route reports comes from the decision that stands now (an undo clears it).
    decision = await repo.get_latest_decision(application_id)
    current = await repo.get_current_decision(application_id)
    # G-05: the Twin's assessment text stays attributed to the Twin even after a
    # recruiter decides; the recruiter's call is returned separately below.
    twin_decision = await repo.get_latest_twin_decision(application_id)
    if twin_decision is None and current is not None and not current.created_by.startswith("recruiter:"):
        twin_decision = current
    
    if decision:
        hiring_goal_id = decision.hiring_goal_id
    else:
        evaluation = await repo.get_latest_evaluation(application_id)
        if evaluation:
            hiring_goal_id = evaluation.hiring_goal_id
        else:
            raise NotFoundError("No decision or evaluation found")

    judgments = await repo.get_judgments(application_id)
    
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise NotFoundError("Goal not found")
        
    ideal_candidate = await repo.get_ideal_candidate(goal.id)
    reqs, still_says = await current_criteria(repo, goal)
    judged: dict[UUID, RequirementJudgment] = {}
    for j in judgments:  # newest first
        if (stable := still_says.get(j.requirement_id)) is not None:
            judged.setdefault(stable, j)

    core_assessments = []
    good_to_have_assessments = []
    counts = Counter()
    from_answers: set[str] = set()
    # Nothing judged yet: an empty list, not a wall of "Unknown".
    for req in reqs if judgments else []:
        j = judged.get(req.stable_id)
        evidence_out: list[dict[str, str]] = []
        cited = supporting(await repo.list_evidence_for_requirement(application_id, j.requirement_id), j.state, j.evidence_ids or ()) if j else []
        if cited and all(e.source_type == "screening" for e in cited):
            from_answers.add(req.name)
        for e in cited:
            if len(evidence_out) < 3 and e.verbatim_text not in [x["text"] for x in evidence_out]:
                # G1: every line says where it came from (resume, interview, an interviewer's note, an answer).
                evidence_out.append({"id": str(e.id), "text": e.verbatim_text, "source": interview_evidence.source_label(
                    e.source_type, interviewer=(e.source_locator or {}).get("interviewer"))})
        disagree = [c for c in (j.contradictions or []) if isinstance(c, dict) and c.get("type") == interview_evidence.SOURCES_DISAGREE] if j else []
        if disagree:
            # G1 (D77): the sources disagree. Both quotes, each with its source; neither is the verdict.
            evidence_out = [{"id": c.get("evidence_id"), "text": c.get("text"),
                             "source": interview_evidence.source_label(c.get("source"), interviewer=c.get("interviewer"))}
                            for c in disagree]
        assessment = "Sources disagree" if disagree else assessment_label(j.state) if j else "Unknown"
        counts[assessment] += 1
        dto = {
            "characteristic_id": str(req.compiled_from_characteristic_stable_id or req.id),
            "name": req.name,
            "description": req.description,
            "assessment": assessment,
            "evidence": evidence_out,
            "is_core": req.importance == "must_have",
        }
        (core_assessments if dto["is_core"] else good_to_have_assessments).append(dto)
    strong_count, related_count = counts["Strong evidence"], counts["Related evidence"]
    unknown_count = counts["Unknown"]

    # generate a derived summary that distinguishes characteristic-level evidence from overall eligibility
    summary_parts = []
    if current:
        eligibility_status = current.eligibility_status
    else:
        # No Decision recorded yet: fall back to the application's own status.
        # Loaded through the tenant-scoped repository (G-25).
        application = await repo.get_application(application_id)
        eligibility_status = application.eligibility_status if application else None
    decision_reason = credit_answers(readable(twin_decision.reason), from_answers) if twin_decision else None

    # Only the recruiter has decided and nothing was read: say nothing, rather than pass off
    # the recruiter's private reason as what the Twin thinks.
    unread = current is not None and twin_decision is None and not judged
    if unread:
        pass
    elif eligibility_status == "ineligible":
        # The Twin's view and why. Whether they go forward is the recruiter's call.
        summary_parts.append(decision_reason or "Not a match on the evidence.")
        summary_parts.append("The decision is yours.")
    elif eligibility_status == "pending":
        if strong_count > 0:
            summary_parts.append(f"The candidate provides strong evidence for {_count(strong_count)}.")
        # The status badge already says it is undecided; the sentence says why.
        summary_parts.append(decision_reason or "Not decided yet.")
    else:
        if strong_count > 0:
            summary_parts.append(f"The candidate provides strong evidence for {_count(strong_count)}.")
        if decision_reason:
            # Same as the pending and ineligible branches: say why, not only how many.
            summary_parts.append(decision_reason)
        if related_count > 0:
            summary_parts.append(f"There is related evidence for {_count(related_count)}.")
        if unknown_count > 0:
            summary_parts.append(f"The resume does not establish prior experience for {_count(unknown_count)}.")
    
    if not summary_parts and not unread:
        summary_parts.append("Candidate evaluation completed.")
        
    f_state = twin_decision.function_state if twin_decision and twin_decision.function_state else {}

    
    return {
        "candidate": {
            "id": str(application_id),
        },
        "evaluation": {
            "ideal_candidate_id": str(ideal_candidate.id) if ideal_candidate else None,
            "ideal_candidate_version": ideal_candidate.version if ideal_candidate else None,
        },
        "summary": {
            # One paragraph: a model note may carry stray line breaks.
            "text": " ".join(" ".join(summary_parts).split()) or None,
            "at": twin_decision.created_at.isoformat() if twin_decision else None,
        },
        "core": core_assessments,
        "good_to_have": good_to_have_assessments,
        
        # Keep old stuff for backwards compatibility temporarily if needed
        "id": str(current.id) if current else None,
        "recruiter_decision": (
            describe_decision(current, is_current=True)
            if current is not None and current.created_by.startswith("recruiter:")
            else None
        ),
        "decision_type": current.decision_type if current else None,
        "lane": current.lane if current else None,
        "eligibility_status": current.eligibility_status if current else None,
        "reason": readable(current.reason) if current else None,
        "function_state": f_state,
        "next_action": current.next_action if current else None,
    }



@router.get("/applications/{application_id}/timeline")
async def get_timeline(application_id: UUID, repo: RepoDep) -> list[dict[str, Any]]:
    app = await repo.get_application(application_id)
    if not app:
        raise NotFoundError("Application not found")
    events = await repo.list_timeline(application_id)
    return [
        {
            "id": str(e.id),
            "title": e.title,
            "why": readable(e.why),
            # Who did it: twin, recruiter, client, candidate or system; null on older rows nobody can prove.
            "actor": e.actor,
            "sort_key": e.sort_key,
            "created_at": e.created_at.isoformat(),
        }
        for e in events
    ]


@router.get("/applications/{application_id}/investigation-report", response_model=InvestigationReport)
async def get_investigation_report(
    application_id: UUID,
    db: DbDep,
    repo: RepoDep,
    llm: LlmDep,
) -> InvestigationReport:
    agent = InvestigationAgent(llm)
    return await agent.build_investigation_report(db, repo, application_id)


class MockScreeningResponseInput(BaseModel):
    response_text: str

@test_router.post("/test/applications/{application_id}/screening-response", status_code=201)
async def mock_candidate_response(
    application_id: UUID,
    payload: MockScreeningResponseInput,
    db: DbDep,
    repo: RepoDep,
    arq_pool: ArqDep,
) -> dict[str, str]:
    from sqlalchemy import select
    from recruiter_ai.domain.models.investigation import Investigation, CandidateScreeningResponse
    from recruiter_ai.domain.enums import InvestigationStatus, ProcessingJobStage, ProcessingJobStatus
    
    res_inv = await db.execute(
        repo.scoped(
            select(Investigation).where(
                Investigation.application_id == application_id,
                Investigation.status == InvestigationStatus.WAITING.value
            ).order_by(Investigation.created_at.desc()),
            Investigation.organization_id
        )
    )
    inv = res_inv.scalars().first()
    if not inv:
        raise NotFoundError("No waiting investigation found for this application.")

    from recruiter_ai.domain.models.investigation import ScreeningSession, ScreeningQuestion, ScreeningResponse
    from recruiter_ai.domain.enums import ScreeningSessionStatus

    res_session = await db.execute(
        repo.scoped(
            select(ScreeningSession).where(
                ScreeningSession.application_id == application_id,
                ScreeningSession.status == ScreeningSessionStatus.WAITING.value
            ).order_by(ScreeningSession.created_at.desc()),
            ScreeningSession.organization_id
        )
    )
    screening_session = res_session.scalars().first()
    if not screening_session:
        raise NotFoundError("No waiting screening session found for this application.")

    res_q = await db.execute(
        repo.scoped(
            select(ScreeningQuestion).where(
                ScreeningQuestion.screening_session_id == screening_session.id
            ).order_by(ScreeningQuestion.question_index.asc()),
            ScreeningQuestion.organization_id
        )
    )
    screening_q = res_q.scalars().first()
    if not screening_q:
        raise NotFoundError("No screening question found for this session.")

    resp = ScreeningResponse(
        id=uuid4(),
        organization_id=repo.organization_id,
        screening_question_id=screening_q.id,
        screening_session_id=screening_session.id,
        application_id=application_id,
        response_text=payload.response_text,
    )
    db.add(resp)
    screening_session.status = ScreeningSessionStatus.ACTIVE.value
    
    job = await wake_for_answer(db, application_id)
    if job:
        await commit_then_enqueue(db, arq_pool, [job.id])
    else:
        await db.commit()
        
    return {"status": "ok", "message": "Candidate response injected and processing queued."}


@router.post("/hiring-goals/{hiring_goal_id}/applications/{application_id}/retry-processing")
async def retry_application_processing(
    hiring_goal_id: UUID,
    application_id: UUID,
    db: DbDep,
    repo: RepoDep,
    arq_pool: ArqDep,
) -> dict[str, Any]:
    from fastapi import HTTPException
    from recruiter_ai.domain.models.candidate import CandidateProcessingJob
    from recruiter_ai.domain.enums import ProcessingJobStatus, ProcessingJobStage
    from sqlalchemy import select

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise NotFoundError("Hiring goal not found")

    app = await repo.get_application(application_id)
    if not app or app.hiring_goal_id != hiring_goal_id:
        raise NotFoundError("Application not found for this hiring goal")
    await _not_erased(db, application_id)

    # Fetch latest job
    latest_job_res = await db.execute(
        select(CandidateProcessingJob)
        .where(
            CandidateProcessingJob.application_id == application_id,
            CandidateProcessingJob.organization_id == repo.organization_id,
        )
        .order_by(CandidateProcessingJob.created_at.desc())
    )
    latest_job = latest_job_res.scalars().first()

    if latest_job and latest_job.status in (ProcessingJobStatus.QUEUED.value, ProcessingJobStatus.RUNNING.value):
        raise HTTPException(
            status_code=409,
            detail="Candidate is already processing.",
        )

    # Resume artifact if exists
    resume_artifact_id = latest_job.resume_artifact_id if latest_job else None
    if not resume_artifact_id:
        art_res = await db.execute(
            select(ResumeArtifact)
            .where(
                ResumeArtifact.application_id == application_id,
                ResumeArtifact.organization_id == repo.organization_id,
            )
            .order_by(ResumeArtifact.created_at.desc())
        )
        art = art_res.scalars().first()
        if art:
            resume_artifact_id = art.id

    attempts = (latest_job.attempts + 1) if (latest_job and latest_job.attempts is not None) else 1
    # A recruiter's retry starts a fresh retry budget: carrying the exhausted
    # count over meant one more provider hiccup failed the retry outright.
    from recruiter_ai.domain.enums import AttentionStatus
    from recruiter_ai.domain.models.attention import AttentionItem
    open_failures = (await db.execute(
        select(AttentionItem).where(
            AttentionItem.application_id == application_id,
            AttentionItem.organization_id == repo.organization_id,
            AttentionItem.status == AttentionStatus.OPEN.value,
            AttentionItem.reason == "processing_failed",
        )
    )).scalars().all()
    for item in open_failures:
        item.status = AttentionStatus.RESOLVED.value
        item.resolved_at = datetime.now(UTC)
    new_job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=repo.organization_id,
        hiring_goal_id=hiring_goal_id,
        application_id=application_id,
        resume_artifact_id=resume_artifact_id,
        status=ProcessingJobStatus.QUEUED.value,
        current_stage=ProcessingJobStage.RECEIVED.value,
        attempts=0,
    )
    db.add(new_job)
    await db.flush()
    new_job_id = new_job.id
    await commit_then_enqueue(db, arq_pool, [new_job_id])

    return {
        "status": "queued",
        "job_id": str(new_job_id),
        "retry_count": attempts,
        "application_id": str(application_id),
    }

