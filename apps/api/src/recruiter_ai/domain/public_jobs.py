"""Public Job domain service.

ARCHITECTURAL INVARIANT:
    HiringGoal = authoritative hiring intent
    PublicJob   = candidate-facing publication surface
    CandidateApplication = candidate intake
    Twin pipeline = candidate understanding/evaluation

PublicJob.public_* fields are presentation/publication data only.
PublicJob can never become the source of hiring requirements.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain import clients
from recruiter_ai.domain.reading_jobs import newest_job
from recruiter_ai.domain.candidates import (
    CreateCandidateInput,
    create_candidate_application,
    email_hash,
    normalize_email,
)
from recruiter_ai.domain.enums import (
    CandidateSource,
    HiringGoalStatus,
    ProcessingJobStage,
    ProcessingJobStatus,
    PublicJobStatus,
)
from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.domain.repositories import (
    ConflictError,
    DomainError,
    NotFoundError,
    TenantRepository,
)
from recruiter_ai.infra.storage import store_file

# ── Slug generation ──────────────────────────────────────────────


def new_slug(text: str) -> str:
    """Generate a human-readable slug from text, appending a random suffix."""
    slug = text.strip().lower()
    slug = re.sub(r"[^a-z0-9\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug).strip("-")
    slug = slug[:80]
    suffix = secrets.token_hex(3)  # 6-char random suffix
    return f"{slug}-{suffix}" if slug else suffix


def _generate_public_token() -> str:
    """Generate a non-guessable token for internal lookup."""
    return secrets.token_urlsafe(32)


# ── Input schemas ────────────────────────────────────────────────


class CreatePublicJobInput(BaseModel):
    public_title: str = Field(min_length=1, max_length=300)
    public_description: str = Field(min_length=1)
    location: str | None = None
    work_mode: str | None = None
    employment_type: str | None = None
    pay: str | None = Field(default=None, max_length=120)
    application_form: list[dict] | None = None


class UpdatePublicJobInput(BaseModel):
    public_title: str | None = None
    public_description: str | None = None
    location: str | None = None
    work_mode: str | None = None
    employment_type: str | None = None
    pay: str | None = Field(default=None, max_length=120)
    application_form: list[dict] | None = None


JOB_FACTS = ("location", "work_mode", "employment_type", "pay")


class PublicApplicationInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr


# ── Domain errors ────────────────────────────────────────────────


class GoalNotActiveError(DomainError):
    def __init__(self) -> None:
        super().__init__(
            "goal_not_active",
            "HiringGoal must be active before publishing a public job.",
            409,
        )


class PublicJobClosedError(DomainError):
    def __init__(self) -> None:
        super().__init__(
            "public_job_closed",
            "This position is no longer accepting applications.",
            410,
        )


class PublicJobNotPublishedError(DomainError):
    def __init__(self) -> None:
        super().__init__(
            "public_job_not_published",
            "This job listing is not currently available.",
            404,
        )


# ── Public Job CRUD ──────────────────────────────────────────────


async def create_public_job(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    hiring_goal_id: UUID,
    data: CreatePublicJobInput,
) -> PublicJob:
    """Create a draft PublicJob for an active HiringGoal."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    if goal.status in (HiringGoalStatus.CLOSED.value, HiringGoalStatus.ACHIEVED.value):
        raise GoalNotActiveError()

    # Check if a public job already exists for this goal
    existing = await repo.get_public_job_for_goal(hiring_goal_id)
    if existing is not None:
        raise ConflictError("A public job already exists for this hiring goal")

    now = datetime.now(UTC)
    job = PublicJob(
        organization_id=repo.organization_id,
        hiring_goal_id=hiring_goal_id,
        slug=new_slug(clients.private_title(data.public_title, goal)),
        public_token=_generate_public_token(),
        public_title=clients.private_title(data.public_title, goal),
        public_description=clients.private(data.public_description, goal),
        location=data.location,
        work_mode=data.work_mode,
        employment_type=data.employment_type,
        pay=data.pay,
        application_form=data.application_form,
        status=PublicJobStatus.DRAFT.value,
        created_at=now,
        updated_at=now,
    )
    session.add(job)
    await session.flush()
    return job


async def publish_public_job(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    hiring_goal_id: UUID,
) -> PublicJob:
    """Publish a PublicJob. HiringGoal must be active."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    if goal.status in (HiringGoalStatus.CLOSED.value, HiringGoalStatus.ACHIEVED.value):
        raise GoalNotActiveError()

    pj = await repo.get_public_job_for_goal(hiring_goal_id)
    if pj is None:
        raise NotFoundError("No public job found for this hiring goal")
    if pj.status == PublicJobStatus.CLOSED.value:
        raise PublicJobClosedError()

    now = datetime.now(UTC)
    pj.status = PublicJobStatus.PUBLISHED.value
    pj.published_at = now
    pj.updated_at = now
    await session.flush()
    return pj


async def update_public_job(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    hiring_goal_id: UUID,
    data: UpdatePublicJobInput,
) -> PublicJob:
    """Update candidate-facing publication fields. Never modifies requirements.
    Slug is stable after creation — changing title does NOT change slug.
    Closed PublicJob is immutable.
    """
    pj = await repo.get_public_job_for_goal(hiring_goal_id)
    if pj is None:
        raise NotFoundError("No public job found for this hiring goal")
    if pj.status == PublicJobStatus.CLOSED.value:
        raise PublicJobClosedError()

    goal = await repo.get_hiring_goal(hiring_goal_id)
    given = data.model_fields_set
    for name in ("public_title", "public_description"):
        value = getattr(data, name)
        if value is None:
            continue
        if not value.strip():
            raise DomainError("required", "The job page needs a title and a description.", 422)
        setattr(pj, name, clients.private_title(value.strip(), goal) if name == "public_title" else clients.private(value, goal))
    # Sent and empty means cleared; not sent means unchanged (F-08).
    for name in JOB_FACTS:
        if name in given:
            setattr(pj, name, (getattr(data, name) or "").strip() or None)
    if data.application_form is not None:
        pj.application_form = data.application_form
    # Slug is NEVER changed — shared links remain valid

    pj.updated_at = datetime.now(UTC)
    await session.flush()
    return pj


async def close_public_job(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    hiring_goal_id: UUID,
) -> PublicJob:
    """Close a PublicJob. Existing applications remain intact."""
    pj = await repo.get_public_job_for_goal(hiring_goal_id)
    if pj is None:
        raise NotFoundError("No public job found for this hiring goal")

    now = datetime.now(UTC)
    pj.status = PublicJobStatus.CLOSED.value
    pj.closed_at = now
    pj.updated_at = now
    await session.flush()
    return pj


# ── Hiring Goal close (also closes PublicJob) ────────────────────


async def close_hiring_goal(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    hiring_goal_id: UUID,
) -> HiringGoal:
    """Close a HiringGoal and auto-close its PublicJob if one exists.
    Existing applications and screening sessions remain intact.
    No data deletion.
    """
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")

    now = datetime.now(UTC)
    goal.status = HiringGoalStatus.CLOSED.value
    goal.closed_at = now
    goal.updated_at = now

    # Auto-close PublicJob if exists
    pj = await repo.get_public_job_for_goal(hiring_goal_id)
    if pj is not None and pj.status != PublicJobStatus.CLOSED.value:
        pj.status = PublicJobStatus.CLOSED.value
        pj.closed_at = now
        pj.updated_at = now

    await session.flush()
    return goal


# ── Public lookup (unscoped — used by public endpoints) ──────────


async def get_public_job_by_slug(
    session: AsyncSession,
    slug: str,
) -> PublicJob | None:
    """Unscoped lookup for public endpoints. No tenant filtering."""
    result = await session.execute(
        select(PublicJob).where(PublicJob.slug == slug)
    )
    return result.scalar_one_or_none()


# ── Public application submission ────────────────────────────────


MAX_RESUME_SIZE = 10 * 1024 * 1024  # 10 MB
ALLOWED_MIME_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


async def submit_public_application(
    session: AsyncSession,
    *,
    slug: str,
    name: str,
    email: str,
    resume_bytes: bytes | None,
    mime_type: str | None,
    file_name: str | None = None,
    phone: str | None = None,
    linkedin_url: str | None = None,
    custom_answers: dict[str, Any] | None = None,
    channel: str | None = None,
    invite: str | None = None,
) -> None:
    """Submit a public application.

    Domain invariant: one active application per candidate identity per HiringGoal.
    The operation is transactional/idempotent: double-click, browser retry, and
    network retry cannot create duplicate CandidateProcessingJobs.

    This endpoint is ASYNCHRONOUS — it never calls Gemini. Twin evaluation
    happens via the existing CandidateProcessingJob → ARQ worker → Twin runtime
    pipeline.

    Returns None. The public HTTP response is a generic confirmation message
    containing no internal IDs.

    `resume_bytes` may be None only for someone invited from "People you know"
    (D35) who applies through their invitation link: the resume they sent
    before is used. Everyone else must attach one.
    """
    # 1. Validate file
    if resume_bytes is not None:
        if mime_type not in ALLOWED_MIME_TYPES:
            raise DomainError("invalid_file_type", "Only PDF and DOCX files are accepted.", 422)
        if len(resume_bytes) > MAX_RESUME_SIZE:
            raise DomainError("file_too_large", "Resume must be 10 MB or smaller.", 422)
        if len(resume_bytes) == 0:
            raise DomainError("empty_file", "The resume file is empty.", 422)

    # 2. Look up public job
    pj = await get_public_job_by_slug(session, slug)
    if pj is None:
        raise NotFoundError("Job not found")
    if pj.status == PublicJobStatus.CLOSED.value:
        raise PublicJobClosedError()
    if pj.status != PublicJobStatus.PUBLISHED.value:
        raise PublicJobNotPublishedError()

    # 3. Build a tenant-scoped repository for the owning org
    repo = TenantRepository(session, pj.organization_id)

    # 4. Create/reuse candidate and application (domain invariant enforced here)
    profile: dict[str, Any] = {}
    if phone:
        profile["phone"] = phone
    if linkedin_url:
        profile["linkedin_url"] = linkedin_url
    if custom_answers:
        profile["custom_answers"] = custom_answers

    # D32: someone the recruiter added and invited (or who simply applies
    # with the same email) completes THEIR application; no second one is made.
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.sourcing.distribution import normalize_channel
    from recruiter_ai.sourcing.invitations import (
        invitation_for_token,
        is_held,
        mark_applied,
        resume_on_file,
        set_candidate_email,
    )

    held_app = None
    via_invitation = False
    if invite:
        msg = await invitation_for_token(session, invite)
        if msg is not None and msg.hiring_goal_id == pj.hiring_goal_id and msg.organization_id == pj.organization_id:
            held_app = await session.get(CandidateApplication, msg.application_id)
            via_invitation = held_app is not None
    if held_app is None:
        same = await repo.get_candidate_by_email_hash(email_hash(normalize_email(email)))
        if same is not None:
            prior = await repo.get_application_for_goal(same.id, pj.hiring_goal_id)
            if prior is not None and is_held(prior):
                held_app = prior

    if held_app is not None and not is_held(held_app):
        return  # already applied (double submit, or a second click of the link): idempotent

    # D35: no new resume is accepted only through the invitation of someone
    # whose earlier resume is on file; it is checked before anything changes.
    reused = None
    if resume_bytes is None:
        if held_app is not None and via_invitation:
            reused = await resume_on_file(session, held_app)
        if reused is None:
            raise DomainError("resume_required", "Add your resume (PDF or DOCX).", 422)

    if held_app is not None:
        cand = await session.get(Candidate, held_app.candidate_id)
        if name and name.strip() and not cand.name:
            cand.name = name.strip()
        if not (cand.email or "").strip():
            await set_candidate_email(session, repo, cand, email)  # a clash keeps the one they were invited at
        if profile:
            merged = dict(cand.normalized_profile or {})
            merged.update(profile)
            cand.normalized_profile = merged
        cand.updated_at = datetime.now(UTC)
        from recruiter_ai.sourcing.invitations import source_platform_of

        # Credit the site they were found on when the link lost its `src`.
        channel_value = normalize_channel(channel) if channel else normalize_channel(source_platform_of(held_app))
        session.add(
            mark_applied(
                held_app, via_invitation=via_invitation, channel=channel_value, reused_resume=reused is not None
            )
        )
        application_id, candidate_id = held_app.id, cand.id
    else:
        try:
            created = await create_candidate_application(
                session,
                repo,
                hiring_goal_id=pj.hiring_goal_id,
                data=CreateCandidateInput(
                    name=name,
                    email=email,
                    source=CandidateSource.PUBLIC_APPLICATION,
                    normalized_profile=profile if profile else None,
                ),
            )
        except ConflictError:
            # Already applied — idempotent. Do not create duplicate processing.
            return

        # D31: remember which site sent this applicant.
        application = await session.get(CandidateApplication, created.application_id)
        if application is not None:
            application.channel = normalize_channel(channel)
        application_id, candidate_id = created.application_id, created.candidate_id

    # 5. Store resume (or point at the one already on file, D35)
    if reused is not None:
        content_sha256, s3_key = reused.content_sha256, reused.s3_key
        file_name, mime_type = reused.file_name, reused.mime_type
    else:
        content_sha256 = hashlib.sha256(resume_bytes).hexdigest()
        s3_key = await store_file(content_sha256, resume_bytes, organization_id=pj.organization_id)

    # 6. This exact file is already being read: a prior retry of the same request.
    # Any other earlier reading (F3) doesn't count: the new resume must be read.
    if await newest_job(session, application_id, content_sha256=content_sha256) is not None:
        return

    # 7. Create resume artifact
    artifact = ResumeArtifact(
        id=uuid4(),
        organization_id=pj.organization_id,
        candidate_id=candidate_id,
        application_id=application_id,
        s3_key=s3_key,
        content_sha256=content_sha256,
        file_name=file_name,
        mime_type=mime_type,
        # The text already read from this same file; parsing reuses it (runtime).
        extracted_text=reused.extracted_text if reused is not None else None,
        parse_status="pending",
    )
    session.add(artifact)
    await session.flush()

    # 8. Create processing job
    job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=pj.organization_id,
        hiring_goal_id=pj.hiring_goal_id,
        application_id=application_id,
        resume_artifact_id=artifact.id,
        status=ProcessingJobStatus.QUEUED.value,
        current_stage=ProcessingJobStage.RECEIVED.value,
    )
    session.add(job)
    await session.flush()

    # ARQ enqueue happens in the HTTP layer after commit, not here.
    # Store the job_id for the route to enqueue.
    # We use a simple attribute on the session state.
    if not hasattr(session, "_pending_arq_jobs"):
        session._pending_arq_jobs = []  # type: ignore[attr-defined]
    session._pending_arq_jobs.append(job.id)  # type: ignore[attr-defined]

    from recruiter_ai.domain import acknowledgements

    message_id = await acknowledgements.create_for(session, pj, application_id=application_id, candidate_id=candidate_id)
    if message_id is not None:
        session._pending_messages = [message_id]  # type: ignore[attr-defined]
