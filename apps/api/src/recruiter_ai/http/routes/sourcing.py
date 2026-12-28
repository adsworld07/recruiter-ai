"""External sourcing API routes.

Provides endpoints for generating sourcing plans, launching sourcing runs,
listing runs, and retrieving run progress.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update

from recruiter_ai.domain.reading_jobs import newest_job
from recruiter_ai.infra.uploads import DOCX_MIME, sniff_resume_type
from recruiter_ai.infra.jobs import commit_then_enqueue
from recruiter_ai.domain.candidates import email_hash, normalize_email
from recruiter_ai.domain.enums import (
    ApplicationStage,
    EligibilityStatus,
    ProcessingJobStage,
    ProcessingJobStatus,
    WaitingFor,
)
from recruiter_ai.domain.models.candidate import (
    Candidate,
    CandidateApplication,
    CandidateProcessingJob,
)
from recruiter_ai.domain.models.evidence import CandidateEvidence, ResumeArtifact
from recruiter_ai.domain.models.sourcing import SourcingCandidateLink, SourcingRun
from recruiter_ai.http.deps import ArqDep, DbDep, PrincipalDep, RepoDep
from recruiter_ai.infra.settings import get_settings
from recruiter_ai.infra.storage import check_storage_health, store_file
from recruiter_ai.sourcing import SourcingContext, get_sourcing_registry
from recruiter_ai.sourcing.telemetry import (
    log_import_attempt,
    log_import_duplicate,
    log_import_failed,
    log_import_idempotent_replay,
    log_import_success,
    log_job_enqueued,
    log_job_retried,
    log_sourcing_run_created,
    log_sourcing_run_status,
)

router = APIRouter(prefix="/v1/hiring-goals/{hiring_goal_id}/sourcing", tags=["sourcing"])
ops_router = APIRouter(prefix="/v1/sourcing/operations", tags=["sourcing-operations"])


# ── Schemas ─────────────────────────────────────────────────────────────

class SourcingPilotMetricsOut(BaseModel):
    hiring_goal_id: UUID
    organization_id: UUID
    total_runs: int
    active_runs: int
    completed_runs: int
    total_imports_attempted: int
    total_candidates_imported: int
    duplicates_detected: int
    duplicate_detection_rate: float
    jobs_enqueued: int
    jobs_completed: int
    jobs_failed: int
    jobs_running: int
    evaluation_completion_rate: float
    processing_failure_rate: float
    retries_attempted: int
    retries_succeeded: int
    retry_success_rate: float
    avg_queue_delay_seconds: float
    avg_processing_time_seconds: float
    avg_evidence_count_per_evaluation: float
    candidates_with_evidence_rate: float
    stalled_jobs_recovered: int
    generated_at: str


# ── Schemas ─────────────────────────────────────────────────────────────

class CandidateImportOut(BaseModel):
    import_id: UUID
    candidate_id: UUID
    application_id: UUID
    sourcing_run_id: UUID
    source_platform: str
    status: str
    is_existing_candidate: bool
    is_duplicate_resume: bool
    job_id: str | None = None
    message: str
    # D32: added without a resume and waiting for them to apply; nothing is read yet.
    held: bool = False


class PlanPreviewRequest(BaseModel):
    sources: list[str] | None = None
    target_count: int = 20


class SourcingQueryOut(BaseModel):
    platform: str
    platform_name: str
    query_string: str
    boolean_expression: str
    target_url: str
    search_tips: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)


class SourcingPlanOut(BaseModel):
    hiring_goal_id: UUID
    role_title: str
    target_count: int
    sources: list[str]
    queries: list[SourcingQueryOut]
    instructions: list[str]


class CreateSourcingRunRequest(BaseModel):
    sources: list[str] = Field(default_factory=lambda: ["linkedin", "naukri", "github"])
    target_count: int = 20


class SourcingRunOut(BaseModel):
    id: UUID
    organization_id: UUID
    hiring_goal_id: UUID
    created_by: UUID
    status: str
    sources: list[str]
    target_count: int
    plan_snapshot: dict[str, Any]
    queries: dict[str, Any]
    imported_count: int
    evaluated_count: int
    created_at: str
    updated_at: str
    completed_at: str | None = None


class SourcingCandidateLinkOut(BaseModel):
    id: UUID
    candidate_id: UUID
    application_id: UUID
    source_platform: str
    external_profile_url: str | None = None
    created_at: str


class SourcingCandidateDetailOut(BaseModel):
    id: UUID
    candidate_id: UUID
    application_id: UUID
    candidate_name: str
    source_platform: str
    external_profile_url: str | None = None
    processing_status: str
    stage: str
    stage_label: str
    judgment: str | None = None
    lane: str | None = None
    error_message: str | None = None
    created_at: str


class SourcingRunDetailOut(SourcingRunOut):
    candidate_links: list[SourcingCandidateLinkOut] = Field(default_factory=list)
    candidate_details: list[SourcingCandidateDetailOut] = Field(default_factory=list)
    completed_evaluations: int = 0
    processing_count: int = 0
    failed_count: int = 0


class UpdateRunStatusRequest(BaseModel):
    status: str


def _serialize_run(run: SourcingRun) -> SourcingRunOut:
    return SourcingRunOut(
        id=run.id,
        organization_id=run.organization_id,
        hiring_goal_id=run.hiring_goal_id,
        created_by=run.created_by,
        status=run.status,
        sources=list(run.sources or []),
        target_count=run.target_count,
        plan_snapshot=dict(run.plan_snapshot or {}),
        queries=dict(run.queries or {}),
        imported_count=run.imported_count,
        evaluated_count=run.evaluated_count,
        created_at=run.created_at.isoformat(),
        updated_at=run.updated_at.isoformat(),
        completed_at=run.completed_at.isoformat() if run.completed_at else None,
    )


# ── Helpers ─────────────────────────────────────────────────────────────

async def _build_plan(repo: RepoDep, hiring_goal_id: UUID, sources: list[str] | None, target_count: int) -> tuple[str, list[SourcingQueryOut], list[str]]:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hiring goal not found")

    ideal_candidate = await repo.get_ideal_candidate(hiring_goal_id)
    characteristics = []
    if ideal_candidate:
        characteristics = list(await repo.list_candidate_characteristics(ideal_candidate.id))

    must_haves = [c.name for c in characteristics if c.importance == "must_have"]
    preferred = [c.name for c in characteristics if c.importance in ("preferred", "nice_to_have")]

    sourcing_ctx = SourcingContext(
        role_title=goal.title,
        must_have_skills=must_haves,
        preferred_skills=preferred,
        target_count=target_count,
    )

    registry = get_sourcing_registry()
    selected_sources = sources or ["linkedin", "naukri", "github"]
    generated = registry.generate_plan(sourcing_ctx, sources=selected_sources)

    queries = [
        SourcingQueryOut(
            platform=gq.platform,
            platform_name=gq.platform_name,
            query_string=gq.query_string,
            boolean_expression=gq.boolean_expression,
            target_url=gq.target_url,
            search_tips=gq.search_tips,
            capabilities=gq.capabilities,
        )
        for gq in generated
    ]

    instructions = [
        "Click on any platform search link to open pre-filtered candidate results.",
        "Add the people you choose with their resume, on the role page or in the Chrome extension.",
        "Everyone added with a resume is read against this role's requirements.",
    ]

    return goal.title, queries, instructions


# ── Endpoints ───────────────────────────────────────────────────────────

@router.post("/plan", response_model=SourcingPlanOut)
async def preview_sourcing_plan(
    hiring_goal_id: UUID,
    payload: PlanPreviewRequest,
    principal: PrincipalDep,
    repo: RepoDep,
) -> SourcingPlanOut:
    """Generate a dynamic sourcing plan without persisting a run."""
    role_title, queries, instructions = await _build_plan(
        repo, hiring_goal_id, payload.sources, payload.target_count
    )
    return SourcingPlanOut(
        hiring_goal_id=hiring_goal_id,
        role_title=role_title,
        target_count=payload.target_count,
        sources=payload.sources or [q.platform for q in queries],
        queries=queries,
        instructions=instructions,
    )


@router.post("/runs", response_model=SourcingRunOut, status_code=status.HTTP_201_CREATED)
async def create_sourcing_run(
    hiring_goal_id: UUID,
    payload: CreateSourcingRunRequest,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
) -> SourcingRunOut:
    """Create and start an external sourcing session for a hiring goal."""
    role_title, queries, instructions = await _build_plan(
        repo, hiring_goal_id, payload.sources, payload.target_count
    )

    plan_snapshot = {
        "role_title": role_title,
        "sources": payload.sources,
        "target_count": payload.target_count,
        "instructions": instructions,
    }
    queries_dict = {
        q.platform: q.model_dump()
        for q in queries
    }

    sourcing_run = SourcingRun(
        organization_id=principal.organization_id,
        hiring_goal_id=hiring_goal_id,
        created_by=principal.user_id,
        status="active",
        sources=payload.sources,
        target_count=payload.target_count,
        plan_snapshot=plan_snapshot,
        queries=queries_dict,
        imported_count=0,
        evaluated_count=0,
    )

    saved_run = await repo.create_sourcing_run(sourcing_run)
    await db.commit()
    await db.refresh(saved_run)
    log_sourcing_run_created(
        run_id=saved_run.id,
        goal_id=hiring_goal_id,
        org_id=principal.organization_id,
        user_id=principal.user_id,
        sources=payload.sources,
        target_count=payload.target_count,
    )
    return _serialize_run(saved_run)


@router.get("/runs", response_model=list[SourcingRunOut])
async def list_sourcing_runs(
    hiring_goal_id: UUID,
    principal: PrincipalDep,
    repo: RepoDep,
) -> list[SourcingRunOut]:
    """List all sourcing runs for a hiring goal."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hiring goal not found")

    runs = await repo.list_sourcing_runs(hiring_goal_id)
    return [_serialize_run(r) for r in runs]


@router.get("/runs/{run_id}", response_model=SourcingRunDetailOut)
async def get_sourcing_run(
    hiring_goal_id: UUID,
    run_id: UUID,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
) -> SourcingRunDetailOut:
    """Get details of a specific sourcing run including linked candidates, authoritative progress, and job status."""
    run = await repo.get_sourcing_run(run_id)
    if not run or run.hiring_goal_id != hiring_goal_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sourcing run not found")

    links = await repo.list_sourcing_candidate_links(run_id)
    serialized_links = [
        SourcingCandidateLinkOut(
            id=l.id,
            candidate_id=l.candidate_id,
            application_id=l.application_id,
            source_platform=l.source_platform,
            external_profile_url=l.external_profile_url,
            created_at=l.created_at.isoformat(),
        )
        for l in links
    ]

    # Compute authoritative candidate progress from DB
    app_ids = [l.application_id for l in links]
    cand_ids = [l.candidate_id for l in links]

    c_map = {}
    if cand_ids:
        cands = await repo.list_candidates_by_ids(cand_ids)
        c_map = {c.id: c for c in cands}

    app_map = {}
    if app_ids:
        apps_res = await db.execute(
            select(CandidateApplication).where(CandidateApplication.id.in_(app_ids))
        )
        app_map = {a.id: a for a in apps_res.scalars().all()}

    job_map = {}
    if app_ids:
        jobs_res = await db.execute(
            select(CandidateProcessingJob)
            .where(
                CandidateProcessingJob.application_id.in_(app_ids),
                CandidateProcessingJob.organization_id == repo.organization_id,
            )
            .order_by(CandidateProcessingJob.created_at.desc())
        )
        for j in jobs_res.scalars().all():
            if j.application_id not in job_map:
                job_map[j.application_id] = j

    d_ids = [a.current_decision_id for a in app_map.values() if a.current_decision_id]
    d_map = {}
    if d_ids:
        decisions = await repo.list_decisions_by_ids(d_ids)
        d_map = {d.id: d for d in decisions}

    candidate_details = []
    completed_evals = 0
    processing_cnt = 0
    failed_cnt = 0

    for l in links:
        c = c_map.get(l.candidate_id)
        a = app_map.get(l.application_id)
        j = job_map.get(l.application_id)
        d = d_map.get(a.current_decision_id) if (a and a.current_decision_id) else None

        job_status = j.status if j else ("completed" if d else "imported")
        if job_status == "completed" or d is not None:
            completed_evals += 1
            status_display = "completed"
        elif job_status in ("queued", "running", "retry_wait"):
            processing_cnt += 1
            status_display = "processing"
        elif job_status == "failed":
            failed_cnt += 1
            status_display = "failed"
        else:
            status_display = "imported"

        stage_val = a.stage if a else "applied"
        candidate_details.append(
            SourcingCandidateDetailOut(
                id=l.id,
                candidate_id=l.candidate_id,
                application_id=l.application_id,
                candidate_name=c.name if (c and c.name) else "Candidate",
                source_platform=l.source_platform,
                external_profile_url=l.external_profile_url,
                processing_status=status_display,
                stage=stage_val,
                stage_label=stage_val.replace("_", " ").title(),
                judgment=d.decision_type if d else None,
                lane=d.lane if d else (a.current_lane if a else None),
                error_message=j.last_error_detail if (j and j.status == "failed") else None,
                created_at=l.created_at.isoformat(),
            )
        )

    base_out = _serialize_run(run)
    dumped = base_out.model_dump()
    dumped.update({
        "candidate_links": serialized_links,
        "candidate_details": candidate_details,
        "imported_count": len(links),
        "completed_evaluations": completed_evals,
        "processing_count": processing_cnt,
        "failed_count": failed_cnt,
    })
    return SourcingRunDetailOut(**dumped)


@router.patch("/runs/{run_id}/status", response_model=SourcingRunOut)
async def update_sourcing_run_status(
    hiring_goal_id: UUID,
    run_id: UUID,
    payload: UpdateRunStatusRequest,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
) -> SourcingRunOut:
    """Update status of a sourcing run (enforcing valid lifecycle transitions)."""
    valid_statuses = {"draft", "active", "completed", "failed", "cancelled"}
    if payload.status not in valid_statuses:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid status. Must be one of: {sorted(valid_statuses)}",
        )

    run = await repo.get_sourcing_run(run_id)
    if not run or run.hiring_goal_id != hiring_goal_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sourcing run not found")

    valid_transitions = {
        "draft": {"active", "cancelled"},
        "active": {"completed", "cancelled", "failed"},
        "completed": set(),  # terminal state
        "cancelled": set(),  # terminal state
        "failed": {"active"},  # allow reactivation / recovery
    }
    allowed = valid_transitions.get(run.status, set())
    if payload.status != run.status and payload.status not in allowed:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot transition sourcing run from '{run.status}' to '{payload.status}'. Allowed: {sorted(allowed) if allowed else 'None (terminal state)'}",
        )

    old_status = run.status
    run.status = payload.status
    run.updated_at = datetime.now(UTC)
    if payload.status == "completed":
        run.completed_at = datetime.now(UTC)

    await db.commit()
    await db.refresh(run)
    log_sourcing_run_status(
        run_id=run.id,
        goal_id=hiring_goal_id,
        org_id=principal.organization_id,
        old_status=old_status,
        new_status=payload.status,
    )
    return _serialize_run(run)


# ── Candidate Import Endpoint ───────────────────────────────────────────

@router.post(
    "/runs/{run_id}/import",
    response_model=CandidateImportOut,
    status_code=status.HTTP_201_CREATED,
)
async def import_candidate_from_sourcing(
    hiring_goal_id: UUID,
    run_id: UUID,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
    arq_pool: ArqDep,
    source_platform: str = Form(...),
    candidate_name: str | None = Form(None),
    candidate_email: str | None = Form(None),
    candidate_phone: str | None = Form(None),
    profile_url: str | None = Form(None),
    external_profile_url: str | None = Form(None),
    current_title: str | None = Form(None),
    current_company: str | None = Form(None),
    location: str | None = Form(None),
    skills: str | None = Form(None),
    summary: str | None = Form(None),
    idempotency_key: str | None = Form(None),
    resume_file: UploadFile | None = File(None),
) -> CandidateImportOut:
    """Import a candidate discovered on an external platform into Recruiter AI.

    Validates tenant & goal ownership, deduplicates candidate records, attaches
    optional resume document, links candidate to the sourcing run, and enqueues
    background evaluation.
    """
    jobs_to_enqueue: list[UUID] = []  # G-08: queued after commit
    profile_url = profile_url or external_profile_url

    has_res = bool(resume_file and resume_file.filename)
    has_idem = bool(idempotency_key and idempotency_key.strip())
    log_import_attempt(
        run_id=run_id,
        goal_id=hiring_goal_id,
        org_id=principal.organization_id,
        source_platform=source_platform.lower().strip() if source_platform else "unknown",
        has_resume=has_res,
        has_idempotency_key=has_idem,
    )

    # 1. Validate platform
    source_platform_norm = source_platform.lower().strip()
    valid_platforms = {"linkedin", "naukri", "github", "custom"}
    if source_platform_norm not in valid_platforms:
        log_import_failed(
            run_id=run_id,
            goal_id=hiring_goal_id,
            org_id=principal.organization_id,
            source_platform=source_platform_norm,
            status_code=422,
            error_code="INVALID_PLATFORM",
            reason=f"Invalid source platform '{source_platform}'. Supported: {sorted(valid_platforms)}",
        )
        raise HTTPException(
            status_code=422,
            detail=f"Invalid source platform '{source_platform}'. Supported: {sorted(valid_platforms)}",
        )

    # 2. Validate profile_url format if supplied
    if profile_url:
        clean_url = profile_url.strip()
        if not (clean_url.startswith("http://") or clean_url.startswith("https://")):
            raise HTTPException(
                status_code=422,
                detail="profile_url must be a valid HTTP or HTTPS URL",
            )
        profile_url = clean_url

    # 3. Validate goal & run access under principal's tenant
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hiring goal not found")

    run = await repo.get_sourcing_run(run_id)
    if not run or run.hiring_goal_id != hiring_goal_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sourcing run not found")

    if run.status in ("completed", "cancelled"):
        log_import_failed(
            run_id=run_id,
            goal_id=hiring_goal_id,
            org_id=principal.organization_id,
            source_platform=source_platform_norm,
            status_code=409,
            error_code="INACTIVE_RUN",
            reason=f"Cannot import candidates into a {run.status} sourcing run.",
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot import candidates into a {run.status} sourcing run.",
        )

    # 4. Check idempotency key if supplied (network timeout/retry protection)
    if idempotency_key and idempotency_key.strip():
        clean_idem = idempotency_key.strip()
        existing_link_res = await db.execute(
            select(SourcingCandidateLink).where(
                SourcingCandidateLink.organization_id == repo.organization_id,
                SourcingCandidateLink.idempotency_key == clean_idem,
            )
        )
        existing_link = existing_link_res.scalar_one_or_none()
        # A retry key replays only within the same search. The same person added
        # to a different search is a new import: replaying the first search's
        # result there would report "added" for a search they were never added to.
        if existing_link is not None:
            linked_app = await db.get(CandidateApplication, existing_link.application_id)
            if linked_app is None or linked_app.hiring_goal_id != hiring_goal_id:
                existing_link = None
                idempotency_key = None  # the key is taken (unique per workspace); keep the new link without it
        if existing_link is not None:
            existing_job = await newest_job(db, existing_link.application_id, organization_id=repo.organization_id)
            log_import_idempotent_replay(
                run_id=run_id,
                goal_id=hiring_goal_id,
                org_id=principal.organization_id,
                application_id=existing_link.application_id,
                idempotency_key=clean_idem,
            )
            return CandidateImportOut(
                import_id=existing_link.id,
                candidate_id=existing_link.candidate_id,
                application_id=existing_link.application_id,
                sourcing_run_id=existing_link.sourcing_run_id,
                source_platform=existing_link.source_platform,
                status="processing" if existing_job else "imported",
                is_existing_candidate=True,
                is_duplicate_resume=False,
                job_id=str(existing_job.id) if existing_job else None,
                message="Idempotent replay: candidate already imported for this request key.",
            )

    # 5. Validate resume file if provided (size limit & magic bytes content inspection)
    file_bytes: bytes | None = None
    mime: str | None = None
    is_duplicate_resume = False

    if resume_file is not None and resume_file.filename:
        max_size = 10 * 1024 * 1024  # 10 MB limit
        # G-13: never buffer more than one byte past the cap.
        file_bytes = await resume_file.read(max_size + 1)
        if len(file_bytes) > max_size:
            log_import_failed(
                run_id=run_id,
                goal_id=hiring_goal_id,
                org_id=principal.organization_id,
                source_platform=source_platform_norm,
                status_code=413,
                error_code="PAYLOAD_TOO_LARGE",
                reason="Resume file exceeds 10MB size limit",
            )
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Resume file exceeds 10MB size limit",
            )

        filename_lower = resume_file.filename.lower()
        if filename_lower.endswith(".pdf"):
            mime = "application/pdf"
            if not file_bytes.startswith(b"%PDF-"):
                log_import_failed(
                    run_id=run_id,
                    goal_id=hiring_goal_id,
                    org_id=principal.organization_id,
                    source_platform=source_platform_norm,
                    status_code=415,
                    error_code="UNSUPPORTED_MEDIA_TYPE",
                    reason="Invalid PDF file: content does not match PDF binary signature (%PDF-)",
                )
                raise HTTPException(
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    detail="Invalid PDF file: content does not match PDF binary signature (%PDF-)",
                )
        elif filename_lower.endswith(".docx"):
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            # G-13: a real DOCX is a ZIP containing word/document.xml.
            if sniff_resume_type(file_bytes) != DOCX_MIME:
                log_import_failed(
                    run_id=run_id,
                    goal_id=hiring_goal_id,
                    org_id=principal.organization_id,
                    source_platform=source_platform_norm,
                    status_code=415,
                    error_code="UNSUPPORTED_MEDIA_TYPE",
                    reason="Invalid DOCX file: content does not match OpenXML/ZIP binary signature (PK)",
                )
                raise HTTPException(
                    status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    detail="Invalid DOCX file: content does not match OpenXML/ZIP binary signature (PK)",
                )
        else:
            log_import_failed(
                run_id=run_id,
                goal_id=hiring_goal_id,
                org_id=principal.organization_id,
                source_platform=source_platform_norm,
                status_code=415,
                error_code="UNSUPPORTED_MEDIA_TYPE",
                reason="Unsupported file format. Only PDF (.pdf) and DOCX (.docx) files are supported.",
            )
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported file format. Only PDF (.pdf) and DOCX (.docx) files are supported.",
            )

    # 6. Extract structured candidate profile
    parsed_skills: list[str] = []
    if skills:
        cleaned_skills = skills.strip()
        if cleaned_skills.startswith("["):
            try:
                parsed = json.loads(cleaned_skills)
                if isinstance(parsed, list):
                    parsed_skills = [str(s).strip() for s in parsed if str(s).strip()]
            except Exception:
                parsed_skills = [s.strip() for s in cleaned_skills.split(",") if s.strip()]
        else:
            parsed_skills = [s.strip() for s in cleaned_skills.split(",") if s.strip()]

    normalized_profile: dict[str, Any] = {
        "title": current_title,
        "company": current_company,
        "location": location,
        "skills": parsed_skills,
        "summary": summary,
        "external_url": profile_url,
        "source_platform": source_platform_norm,
        "phone": candidate_phone,
    }

    now = datetime.now(UTC)
    is_existing_candidate = False
    candidate: Candidate | None = None

    # 7. Entity deduplication (email matching if provided, or exact profile_url in tenant)
    if candidate_email:
        email_clean = normalize_email(candidate_email)
        hashed = email_hash(email_clean)
        existing_candidate = await repo.get_candidate_by_email_hash(hashed)
        if existing_candidate is not None:
            candidate = existing_candidate
            is_existing_candidate = True
            if candidate_name and not candidate.name:
                candidate.name = candidate_name
            merged = dict(candidate.normalized_profile or {})
            merged.update(normalized_profile)
            candidate.normalized_profile = merged
            candidate.updated_at = now
            db.add(candidate)
        else:
            candidate = Candidate(
                organization_id=repo.organization_id,
                email_hash=hashed,
                email=email_clean,
                name=candidate_name,
                source=f"sourcing:{source_platform_norm}",
                normalized_profile=normalized_profile,
                created_at=now,
                updated_at=now,
            )
            db.add(candidate)
            await db.flush()
    elif profile_url:
        # Check if an existing candidate in this tenant has this profile_url
        link_match = (
            await db.execute(
                select(SourcingCandidateLink).where(
                    SourcingCandidateLink.organization_id == repo.organization_id,
                    SourcingCandidateLink.external_profile_url == profile_url,
                ).limit(1)
            )
        ).scalar_one_or_none()
        if link_match is not None:
            matched_cand = await db.get(Candidate, link_match.candidate_id)
            if matched_cand is not None:
                candidate = matched_cand
                is_existing_candidate = True
                if candidate_name and not candidate.name:
                    candidate.name = candidate_name
                merged = dict(candidate.normalized_profile or {})
                merged.update(normalized_profile)
                candidate.normalized_profile = merged
                candidate.updated_at = now
                db.add(candidate)

        if candidate is None:
            candidate = Candidate(
                organization_id=repo.organization_id,
                email_hash=None,
                email=None,
                name=candidate_name,
                source=f"sourcing:{source_platform_norm}",
                normalized_profile=normalized_profile,
                created_at=now,
                updated_at=now,
            )
            db.add(candidate)
            await db.flush()
    else:
        candidate = Candidate(
            organization_id=repo.organization_id,
            email_hash=None,
            email=None,
            name=candidate_name,
            source=f"sourcing:{source_platform_norm}",
            normalized_profile=normalized_profile,
            created_at=now,
            updated_at=now,
        )
        db.add(candidate)
        await db.flush()

    # 8. Goal application check & linkage
    # D32: someone found on LinkedIn or Naukri and added without their resume is
    # held until they apply; nothing reads or judges them.
    from recruiter_ai.sourcing.invitations import event as timeline_event, is_held, should_hold

    hold_new = should_hold(source_platform_norm, has_resume=file_bytes is not None)
    prior_app = await repo.get_application_for_goal(candidate.id, hiring_goal_id)
    already_on_goal = prior_app is not None
    if already_on_goal:
        application = prior_app
    else:
        application = CandidateApplication(
            organization_id=repo.organization_id,
            candidate_id=candidate.id,
            hiring_goal_id=hiring_goal_id,
            source=f"sourcing:{source_platform_norm}",
            stage=(ApplicationStage.SOURCED.value if hold_new else ApplicationStage.APPLIED.value),
            eligibility_status=EligibilityStatus.PENDING.value,
            waiting_for=WaitingFor.NONE.value,
            created_at=now,
            updated_at=now,
        )
        db.add(application)
        await db.flush()

    # 9. Sourcing run candidate link
    link = await repo.get_sourcing_candidate_link_by_app(application.id)
    if link is None:
        link = SourcingCandidateLink(
            organization_id=repo.organization_id,
            sourcing_run_id=run.id,
            candidate_id=candidate.id,
            application_id=application.id,
            source_platform=source_platform_norm,
            external_profile_url=profile_url,
            idempotency_key=idempotency_key.strip() if idempotency_key else None,
            created_at=now,
        )
        await repo.create_sourcing_candidate_link(link)
        # Atomic counter increment to prevent lost updates under concurrency
        await db.execute(
            update(SourcingRun)
            .where(SourcingRun.id == run.id)
            .values(
                imported_count=SourcingRun.imported_count + 1,
                updated_at=now,
            )
        )

    # 9. Resume processing & evaluation enqueue (Milestone 2C)
    job_id: str | None = None
    status_str = "already_exists" if (already_on_goal and not file_bytes) else "imported"

    if file_bytes is not None:
        content_sha256 = hashlib.sha256(file_bytes).hexdigest()
        existing_sha = await repo.session.execute(
            text("""
                SELECT 1
                FROM resume_artifacts ra
                JOIN candidate_applications ca ON ra.application_id = ca.id
                WHERE ra.content_sha256 = :sha
                  AND ca.hiring_goal_id = :goal_id
                  AND ra.organization_id = :org_id
            """),
            {
                "sha": content_sha256,
                "goal_id": hiring_goal_id,
                "org_id": repo.organization_id,
            },
        )
        if existing_sha.scalar() is not None:
            is_duplicate_resume = True
            status_str = "imported"
        else:
            s3_key = await store_file(content_sha256, file_bytes, organization_id=repo.organization_id)
            artifact = ResumeArtifact(
                id=uuid4(),
                organization_id=repo.organization_id,
                candidate_id=candidate.id,
                application_id=application.id,
                s3_key=s3_key,
                content_sha256=content_sha256,
                file_name=resume_file.filename if resume_file else "resume.pdf",
                mime_type=mime or "application/pdf",
                parse_status="pending",
            )
            db.add(artifact)
            await db.flush()

            job = CandidateProcessingJob(
                id=uuid4(),
                organization_id=repo.organization_id,
                hiring_goal_id=hiring_goal_id,
                application_id=application.id,
                resume_artifact_id=artifact.id,
                status=ProcessingJobStatus.QUEUED.value,
                current_stage=ProcessingJobStage.RECEIVED.value,
            )
            db.add(job)
            await db.flush()

            # G-08: queued after the request commits (see below).
            jobs_to_enqueue.append(job.id)
            job_id = str(job.id)
            status_str = "processing"
            if is_held(application):
                # The recruiter attached the candidate's own resume: read it now.
                application.stage = ApplicationStage.APPLIED.value
            log_job_enqueued(
                job_id=job.id,
                application_id=application.id,
                goal_id=hiring_goal_id,
                org_id=repo.organization_id,
            )

    elif is_held(application):
        if not already_on_goal:
            db.add(timeline_event(
                application,
                f"Added from {source_platform_norm.capitalize()}",
                "Added without a resume. Not read or judged: they haven't applied. "
                "Invite them to apply; I'll read their application when it arrives.",
                {"source_platform": source_platform_norm},
                actor="recruiter",
            ))
    elif not is_duplicate_resume:
        # S2 (G-22, D20): no resume attached. Read the imported profile, labelled
        # as self-reported, through the same pipeline instead of never reading it.
        from recruiter_ai.sourcing.profile_document import queue_for_reading

        queued = await queue_for_reading(
            db, repo, candidate=candidate, application=application, hiring_goal_id=hiring_goal_id,
            source=source_platform_norm,
        )
        if queued is not None:
            status_str, profile_job_id = queued
            jobs_to_enqueue.append(profile_job_id)
            job_id = str(profile_job_id)
            log_job_enqueued(
                job_id=profile_job_id,
                application_id=application.id,
                goal_id=hiring_goal_id,
                org_id=repo.organization_id,
            )

    # G-08: commit first, then queue the processing job (if one was created).
    await commit_then_enqueue(db, arq_pool, jobs_to_enqueue)

    if is_existing_candidate or is_duplicate_resume:
        log_import_duplicate(
            run_id=run.id,
            goal_id=hiring_goal_id,
            org_id=principal.organization_id,
            candidate_id=candidate.id,
            application_id=application.id,
            is_existing_candidate=is_existing_candidate,
            is_duplicate_resume=is_duplicate_resume,
            reason="Candidate or resume hash already recorded in pipeline",
        )

    log_import_success(
        run_id=run.id,
        goal_id=hiring_goal_id,
        org_id=principal.organization_id,
        candidate_id=candidate.id,
        application_id=application.id,
        import_id=link.id,
        status=status_str,
        job_id=job_id,
        is_existing_candidate=is_existing_candidate,
        is_duplicate_resume=is_duplicate_resume,
    )

    return CandidateImportOut(
        import_id=link.id,
        candidate_id=candidate.id,
        application_id=application.id,
        sourcing_run_id=run.id,
        source_platform=source_platform_norm,
        status=status_str,
        is_existing_candidate=is_existing_candidate,
        is_duplicate_resume=is_duplicate_resume,
        job_id=job_id,
        message="Candidate imported and processing enqueued."
        if job_id
        else (
            "Added. Not read yet: they haven't applied. Invite them to apply."
            if is_held(application)
            else "Candidate imported successfully."
        ),
        held=is_held(application),
    )


@router.post(
    "/runs/{run_id}/candidates/{application_id}/retry",
    response_model=dict[str, Any],
)
async def retry_failed_candidate_processing(
    hiring_goal_id: UUID,
    run_id: UUID,
    application_id: UUID,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
    arq_pool: ArqDep,
) -> dict[str, Any]:
    """Retry background processing for a candidate that failed during sourcing import."""
    run = await repo.get_sourcing_run(run_id)
    if not run or run.hiring_goal_id != hiring_goal_id:
        raise HTTPException(status_code=404, detail="Sourcing run not found")

    link = await repo.get_sourcing_candidate_link_by_app(application_id)
    if not link or link.sourcing_run_id != run_id:
        raise HTTPException(status_code=404, detail="Candidate link not found on this run")

    # Find latest processing job
    job = (
        await db.execute(
            select(CandidateProcessingJob)
            .where(
                CandidateProcessingJob.application_id == application_id,
                CandidateProcessingJob.organization_id == repo.organization_id,
            )
            .order_by(CandidateProcessingJob.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if not job:
        raise HTTPException(status_code=404, detail="No processing job found for this application")

    if job.status == ProcessingJobStatus.CANCELLED.value:
        # Cancelled only when the person was erased: there is nothing left to read (F1).
        raise HTTPException(status_code=409, detail="This reading was cancelled because the person's data was erased.")

    if job.status == ProcessingJobStatus.COMPLETED.value:
        raise HTTPException(status_code=409, detail="Processing job has already completed successfully")

    # Reset job state and re-enqueue
    job.status = ProcessingJobStatus.QUEUED.value
    job.current_stage = ProcessingJobStage.RECEIVED.value
    job.last_error_code = None
    job.last_error_detail = None
    job.attempts = 0
    job.updated_at = datetime.now(UTC)
    db.add(job)

    # G-08: commit first, then queue (previously queued before the commit).
    retried_job_id = job.id
    await commit_then_enqueue(db, arq_pool, [retried_job_id])

    log_job_retried(
        new_job_id=job.id,
        previous_job_id=job.id,
        application_id=application_id,
        goal_id=hiring_goal_id,
        org_id=principal.organization_id,
    )

    return {
        "application_id": str(application_id),
        "job_id": str(job.id),
        "status": "queued",
        "message": "Candidate processing job re-enqueued successfully.",
    }


# ── Pilot Observability & Operational Diagnostics Endpoints ─────────────

@router.get("/metrics", response_model=SourcingPilotMetricsOut)
async def get_sourcing_pilot_metrics(
    hiring_goal_id: UUID,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
) -> SourcingPilotMetricsOut:
    """Retrieve operational pilot telemetry and performance metrics for a hiring goal."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hiring goal not found")

    # 1. Sourcing Runs
    runs_res = await db.execute(
        select(SourcingRun).where(
            SourcingRun.hiring_goal_id == hiring_goal_id,
            SourcingRun.organization_id == repo.organization_id,
        )
    )
    runs = list(runs_res.scalars().all())
    total_runs = len(runs)
    active_runs = sum(1 for r in runs if r.status == "active")
    completed_runs = sum(1 for r in runs if r.status == "completed")

    # 2. Candidate Links
    run_ids = [r.id for r in runs]
    links: list[SourcingCandidateLink] = []
    if run_ids:
        links_res = await db.execute(
            select(SourcingCandidateLink).where(
                SourcingCandidateLink.sourcing_run_id.in_(run_ids),
                SourcingCandidateLink.organization_id == repo.organization_id,
            )
        )
        links = list(links_res.scalars().all())

    total_candidates_imported = len(links)

    # 3. Processing Jobs
    jobs_res = await db.execute(
        select(CandidateProcessingJob).where(
            CandidateProcessingJob.hiring_goal_id == hiring_goal_id,
            CandidateProcessingJob.organization_id == repo.organization_id,
        )
    )
    jobs = list(jobs_res.scalars().all())

    jobs_enqueued = len(jobs)
    jobs_completed = sum(1 for j in jobs if j.status == ProcessingJobStatus.COMPLETED.value)
    jobs_failed = sum(1 for j in jobs if j.status == ProcessingJobStatus.FAILED.value)
    jobs_running = sum(1 for j in jobs if j.status == ProcessingJobStatus.RUNNING.value)

    retries_attempted = sum(1 for j in jobs if j.attempts > 1)
    retries_succeeded = sum(
        1 for j in jobs if j.attempts > 1 and j.status == ProcessingJobStatus.COMPLETED.value
    )
    retry_success_rate = (
        round(retries_succeeded / retries_attempted, 4) if retries_attempted > 0 else 1.0
    )

    stalled_jobs_recovered = sum(1 for j in jobs if j.last_error_code == "LEASE_EXPIRED")

    # Evaluation & failure rates
    evaluation_completion_rate = (
        round(jobs_completed / jobs_enqueued, 4) if jobs_enqueued > 0 else 0.0
    )
    processing_failure_rate = (
        round(jobs_failed / jobs_enqueued, 4) if jobs_enqueued > 0 else 0.0
    )

    # Latencies
    queue_delays = [
        (j.started_at - j.created_at).total_seconds()
        for j in jobs
        if j.started_at and j.created_at and j.started_at >= j.created_at
    ]
    avg_queue_delay = round(sum(queue_delays) / len(queue_delays), 2) if queue_delays else 0.0

    processing_times = [
        (j.completed_at - j.started_at).total_seconds()
        for j in jobs
        if j.completed_at and j.started_at and j.completed_at >= j.started_at
    ]
    avg_proc_time = round(sum(processing_times) / len(processing_times), 2) if processing_times else 0.0

    # Duplicates count
    duplicates_detected = sum(
        1 for r in runs if r.imported_count < len([l for l in links if l.sourcing_run_id == r.id])
    )
    total_imports_attempted = total_candidates_imported
    duplicate_detection_rate = (
        round(duplicates_detected / total_imports_attempted, 4) if total_imports_attempted > 0 else 0.0
    )

    # Evidence Quality
    app_ids = [l.application_id for l in links]
    evidence_counts: list[int] = []
    if app_ids:
        ev_res = await db.execute(
            select(CandidateEvidence.application_id, func.count(CandidateEvidence.id))
            .where(
                CandidateEvidence.application_id.in_(app_ids),
                CandidateEvidence.organization_id == repo.organization_id,
            )
            .group_by(CandidateEvidence.application_id)
        )
        evidence_counts = [count for _, count in ev_res.all()]

    avg_evidence_count = round(sum(evidence_counts) / len(evidence_counts), 2) if evidence_counts else 0.0
    candidates_with_evidence = sum(1 for c in evidence_counts if c > 0)
    candidates_with_evidence_rate = (
        round(candidates_with_evidence / len(app_ids), 4) if app_ids else 0.0
    )

    return SourcingPilotMetricsOut(
        hiring_goal_id=hiring_goal_id,
        organization_id=repo.organization_id,
        total_runs=total_runs,
        active_runs=active_runs,
        completed_runs=completed_runs,
        total_imports_attempted=total_imports_attempted,
        total_candidates_imported=total_candidates_imported,
        duplicates_detected=duplicates_detected,
        duplicate_detection_rate=duplicate_detection_rate,
        jobs_enqueued=jobs_enqueued,
        jobs_completed=jobs_completed,
        jobs_failed=jobs_failed,
        jobs_running=jobs_running,
        evaluation_completion_rate=evaluation_completion_rate,
        processing_failure_rate=processing_failure_rate,
        retries_attempted=retries_attempted,
        retries_succeeded=retries_succeeded,
        retry_success_rate=retry_success_rate,
        avg_queue_delay_seconds=avg_queue_delay,
        avg_processing_time_seconds=avg_proc_time,
        avg_evidence_count_per_evaluation=avg_evidence_count,
        candidates_with_evidence_rate=candidates_with_evidence_rate,
        stalled_jobs_recovered=stalled_jobs_recovered,
        generated_at=datetime.now(UTC).isoformat(),
    )


@ops_router.get("/diagnostics")
async def get_sourcing_operations_diagnostics(
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
    arq_pool: ArqDep,
) -> dict[str, Any]:
    """Operational diagnostic view for troubleshooting stuck candidates, worker leases, and system health."""
    now = datetime.now(UTC)

    # 1. Component Health Summary
    settings = get_settings()
    storage_healthy = check_storage_health(settings)

    redis_healthy = False
    worker_heartbeat: str | None = None
    try:
        await arq_pool.ping()
        redis_healthy = True
        raw_hb = await arq_pool.get("arq:queue:health-check")
        worker_heartbeat = raw_hb.decode() if isinstance(raw_hb, bytes) else (str(raw_hb) if raw_hb else None)
    except Exception:
        pass

    # 2. Stuck / In-Flight Jobs (Organization Scoped)
    running_jobs_res = await db.execute(
        select(CandidateProcessingJob).where(
            CandidateProcessingJob.organization_id == repo.organization_id,
            CandidateProcessingJob.status == ProcessingJobStatus.RUNNING.value,
        )
    )
    running_jobs = list(running_jobs_res.scalars().all())

    stalled_candidates = []
    for j in running_jobs:
        is_lease_expired = j.lease_expires_at is not None and j.lease_expires_at < now
        stalled_candidates.append({
            "job_id": str(j.id),
            "application_id": str(j.application_id),
            "hiring_goal_id": str(j.hiring_goal_id),
            "current_stage": j.current_stage,
            "started_at": j.started_at.isoformat() if j.started_at else None,
            "heartbeat_at": j.heartbeat_at.isoformat() if j.heartbeat_at else None,
            "lease_expires_at": j.lease_expires_at.isoformat() if j.lease_expires_at else None,
            "is_lease_expired": is_lease_expired,
            "recommended_action": "Automatic recovery in progress" if is_lease_expired else "Worker active",
        })

    # 3. Failed Jobs in last 24h
    cutoff_24h = now - timedelta(hours=24)
    failed_jobs_res = await db.execute(
        select(CandidateProcessingJob).where(
            CandidateProcessingJob.organization_id == repo.organization_id,
            CandidateProcessingJob.status == ProcessingJobStatus.FAILED.value,
            CandidateProcessingJob.updated_at >= cutoff_24h,
        ).order_by(CandidateProcessingJob.updated_at.desc()).limit(20)
    )
    failed_jobs = list(failed_jobs_res.scalars().all())

    recent_failures = [
        {
            "job_id": str(j.id),
            "application_id": str(j.application_id),
            "hiring_goal_id": str(j.hiring_goal_id),
            "stage": j.current_stage,
            "last_error_code": j.last_error_code,
            "last_error_detail": j.last_error_detail,
            "failed_at": j.completed_at.isoformat() if j.completed_at else j.updated_at.isoformat(),
            # Generic retry path; valid for every candidate (the previous string
            # pointed at a sourcing route shape that does not exist).
            "retry_endpoint": f"/v1/hiring-goals/{j.hiring_goal_id}/applications/{j.application_id}/retry-processing",
        }
        for j in failed_jobs
    ]

    return {
        "status": "operational" if (storage_healthy and redis_healthy) else "degraded",
        "timestamp": now.isoformat(),
        "infrastructure": {
            "database": "connected",
            "redis": "connected" if redis_healthy else "unreachable",
            "storage_backend": settings.storage_backend,
            "storage_healthy": storage_healthy,
            "worker_active": bool(worker_heartbeat),
            "worker_status_summary": worker_heartbeat,
        },
        "pipeline_state": {
            "active_running_jobs_count": len(running_jobs),
            "potentially_stalled_count": sum(1 for c in stalled_candidates if c["is_lease_expired"]),
            "recent_failed_jobs_count": len(failed_jobs),
        },
        "stalled_candidates": stalled_candidates,
        "recent_failed_candidates": recent_failures,
        "operator_runbook": {
            "diagnosing_stuck_candidates": (
                "1. If is_lease_expired is true, the worker crashed or restarted. "
                "The recovery cron runs every 15 seconds. It queues a first read again once; otherwise it marks "
                "the job FAILED with code LEASE_EXPIRED.\n"
                "2. Once marked FAILED, trigger the retry endpoint to safely re-enqueue candidate processing.\n"
                "3. If last_error_code is UNSUPPORTED_MEDIA_TYPE, the resume file was corrupted; request a clean PDF/DOCX.\n"
                "4. If last_error_code is 429 or RATE_LIMIT, Gemini API limits were reached; wait and retry."
            ),
        },
    }

