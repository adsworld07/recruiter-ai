"""Public job endpoints — no authentication required.

These endpoints are candidate-facing. They NEVER expose:
- HiringGoal internal ID
- organization ID
- requirements
- candidate data
- evidence
- decisions
- Twin runs
- screening state
- internal UUIDs
"""

import logging

from typing import Any

from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from recruiter_ai.infra import ratelimit
from recruiter_ai.infra.uploads import read_resume_upload
from recruiter_ai.infra.jobs import commit_then_enqueue
from recruiter_ai.domain.public_jobs import (
    PublicJobNotPublishedError,
    get_public_job_by_slug,
    submit_public_application,
)
from recruiter_ai.domain.clients import client_words, employer
from recruiter_ai.domain.enums import PublicJobStatus
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.repositories import NotFoundError
from recruiter_ai.http.deps import ArqDep, DbDep, SettingsDep

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/public", tags=["public"])


class PublicJobView(BaseModel):
    """Candidate-safe representation. No internal IDs, no requirements."""

    slug: str
    public_title: str
    public_description: str
    location: str | None
    work_mode: str | None
    pay: str | None = None
    employment_type: str | None
    is_closed: bool
    application_form: list[dict] | None = None
    # G-15: the candidate must know who receives their data.
    organization_name: str | None = None
    # Where the job is: the client's name or "our client", otherwise the workspace.
    company_name: str | None = None
    # Who is hiring for that client. None when the workspace hires for itself.
    hiring_through: str | None = None
    # D31: schema.org/JobPosting for Google for Jobs and Indeed; None when closed.
    structured_data: dict | None = None


@router.get("/jobs/{slug}")
async def get_public_job(slug: str, db: DbDep, settings: SettingsDep) -> PublicJobView:
    from recruiter_ai.sourcing import distribution

    pj = await get_public_job_by_slug(db, slug)
    if pj is None:
        raise NotFoundError("Job not found")
    if pj.status == PublicJobStatus.DRAFT.value:
        raise PublicJobNotPublishedError()
    org = await _organization(db, pj.organization_id)
    open_for_applications = pj.status == PublicJobStatus.PUBLISHED.value and (org is None or org.suspended_at is None)

    org = await _organization(db, pj.organization_id)
    goal = await db.get(HiringGoal, pj.hiring_goal_id)
    org_name, client = org.name if org else None, client_words(goal)
    return PublicJobView(
        slug=pj.slug,
        public_title=pj.public_title,
        public_description=pj.public_description,
        location=pj.location,
        work_mode=pj.work_mode,
        pay=pj.pay,
        employment_type=pj.employment_type,
        # D30: a workspace Recruiter AI has paused takes no applications.
        is_closed=pj.status == PublicJobStatus.CLOSED.value or (org is not None and org.suspended_at is not None),
        application_form=pj.application_form,
        organization_name=org_name,
        company_name=client or org_name,
        hiring_through=org_name if client else None,
        structured_data=(
            distribution.job_posting_jsonld(
                job=pj, organization_name=org_name, app_url=settings.app_url, company=employer(goal, org_name),
                confidential=bool(client and goal and not goal.client_named))
            if open_for_applications else None
        ),
    )


class InvitationView(BaseModel):
    """What the apply form needs to know about an invitation link (D35)."""

    resume_on_file: bool
    resume_file_name: str | None = None
    resume_added_at: str | None = None


@router.get("/jobs/{slug}/invitation/{token}")
async def get_invitation_view(slug: str, token: str, request: Request, db: DbDep) -> InvitationView:
    """Whether this invitation's holder may apply with the resume they sent
    before. Answers only `resume_on_file: false` for any link that is unknown,
    for another job, already used, or not from "People you know", so a guessed
    token learns nothing."""
    from recruiter_ai.domain.models.candidate import CandidateApplication
    from recruiter_ai.sourcing.invitations import invitation_for_token, is_held, resume_on_file

    await ratelimit.enforce(request, ratelimit.INVITE_LOOKUP_PER_IP, ratelimit.client_ip(request))
    nothing = InvitationView(resume_on_file=False)
    pj = await get_public_job_by_slug(db, slug)
    msg = await invitation_for_token(db, token) if pj is not None else None
    if msg is None or msg.hiring_goal_id != pj.hiring_goal_id or msg.organization_id != pj.organization_id:
        return nothing
    app = await db.get(CandidateApplication, msg.application_id)
    if app is None or not is_held(app):
        return nothing
    art = await resume_on_file(db, app)
    if art is None:
        return nothing
    return InvitationView(
        resume_on_file=True,
        resume_file_name=art.file_name,
        resume_added_at=art.created_at.date().isoformat() if art.created_at else None,
    )


async def _organization(db, organization_id):
    from recruiter_ai.domain.models.organization import Organization

    return await db.get(Organization, organization_id)


@router.post("/jobs/{slug}/apply", status_code=201)
async def apply_to_public_job(
    slug: str,
    request: Request,
    db: DbDep,
    arq_pool: ArqDep,
    name: str = Form(...),
    email: str = Form(...),
    # Optional only through an invitation from "People you know" (D35).
    resume: UploadFile | None = File(None),
    phone: str | None = Form(None),
    linkedin_url: str | None = Form(None),
    answers: str | None = Form(None),
    # D31: the site that sent the applicant (`?src=` on the job link).
    src: str | None = Form(None),
    # D32: the token from an invitation to apply; completes the invited person's application.
    invite: str | None = Form(None),
    # G-13 bot protection: a field hidden from people. Real applicants leave it
    # empty; form-filling bots tend to fill every field.
    website: str | None = Form(None),
) -> dict[str, str]:
    """Public application endpoint.

    Returns ONLY a candidate-safe confirmation message.
    No internal IDs are exposed.

    The operation is ASYNCHRONOUS — Gemini is never called synchronously.
    The resume enters the existing CandidateProcessingJob → Twin pipeline.
    """
    await ratelimit.enforce(request, ratelimit.APPLY_PER_IP, ratelimit.client_ip(request))
    await ratelimit.enforce(request, ratelimit.APPLY_PER_EMAIL, f"{slug}:{email}")
    if website and website.strip():
        # Same response as success, so a bot learns nothing; nothing is stored.
        logger.warning("public_apply_honeypot_triggered slug=%s", slug)
        return {"message": "Application received."}

    # D30: a workspace Recruiter AI has paused takes no applications (before the upload is read).
    pj = await get_public_job_by_slug(db, slug)
    if pj is not None:
        org = await _organization(db, pj.organization_id)
        if org is not None and org.suspended_at is not None:
            from recruiter_ai.domain.repositories import DomainError

            raise DomainError("job_not_accepting", "This job is not accepting applications.", 409)

    # G-13: size-capped read, type decided by content.
    file_bytes = mime = filename = None
    if resume is not None and resume.filename:
        validated = await read_resume_upload(resume)
        file_bytes, mime, filename = validated.content, validated.mime_type, validated.filename

    parsed_answers = None
    if answers:
        import json
        try:
            parsed_answers = json.loads(answers)
        except Exception:
            parsed_answers = {"raw": answers}

    await submit_public_application(
        db,
        slug=slug,
        name=name,
        email=email,
        resume_bytes=file_bytes,
        mime_type=mime,
        file_name=filename,
        phone=phone,
        linkedin_url=linkedin_url,
        custom_answers=parsed_answers,
        channel=src,
        invite=invite,
    )

    # G-08: commit first, then queue (previously queued before the commit).
    pending = list(getattr(db, "_pending_arq_jobs", []))
    if hasattr(db, "_pending_arq_jobs"):
        db._pending_arq_jobs.clear()  # type: ignore[attr-defined]
    messages = getattr(db, "_pending_messages", [])
    await commit_then_enqueue(db, arq_pool, pending)
    for message_id in messages:  # B-08; one that can't be queued is picked up by `send_due_reminders`
        try:
            await arq_pool.enqueue_job("send_candidate_message", message_id, _job_id=f"candidate-message:{message_id}")
        except Exception:
            logger.exception("acknowledgement_enqueue_failed message=%s", message_id)

    return {"message": "Application received."}


@router.get("/job-feeds/{token}.xml")
async def linkedin_job_feed(token: str, db: DbDep, settings: SettingsDep) -> Response:
    """S3 (D21): the workspace's published, open roles in LinkedIn's job-feed
    format. The token is random and an admin can turn the feed off."""
    from sqlalchemy import select

    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.public_job import PublicJob
    from recruiter_ai.sourcing import job_feed

    if not token or len(token) < 20:
        raise NotFoundError("Feed not found")
    org = (await db.execute(select(Organization).where(Organization.job_feed_token == token))).scalar_one_or_none()
    if org is None or org.suspended_at is not None:
        raise NotFoundError("Feed not found")
    jobs = list(
        (
            await db.execute(
                select(PublicJob)
                .where(PublicJob.organization_id == org.id, PublicJob.status == PublicJobStatus.PUBLISHED.value)
                .order_by(PublicJob.published_at.desc())
            )
        ).scalars()
    )
    body = job_feed.build(
        organization_name=org.name, linkedin_company_id=org.linkedin_company_id, app_url=settings.app_url, jobs=jobs,
        companies=await _named_clients(db, jobs),
    )
    return Response(content=body, media_type="application/xml", headers={"Cache-Control": "public, max-age=900"})


async def _named_clients(db: DbDep, jobs: list[Any]) -> dict[str, str]:
    """{job slug: client}, only for roles whose recruiter chose to name the client."""
    rows = (await db.execute(select(HiringGoal.id, HiringGoal.client_name).where(
        HiringGoal.id.in_([j.hiring_goal_id for j in jobs]), HiringGoal.client_named, HiringGoal.client_name.is_not(None)))).all()
    by_goal = {goal_id: name for goal_id, name in rows}
    return {j.slug: by_goal[j.hiring_goal_id] for j in jobs if j.hiring_goal_id in by_goal}


async def _feed_org_and_jobs(db, token: str):
    from sqlalchemy import select

    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.public_job import PublicJob

    if not token or len(token) < 20:
        raise NotFoundError("Feed not found")
    org = (await db.execute(select(Organization).where(Organization.job_feed_token == token))).scalar_one_or_none()
    if org is None or org.suspended_at is not None:
        raise NotFoundError("Feed not found")
    jobs = list(
        (
            await db.execute(
                select(PublicJob)
                .where(PublicJob.organization_id == org.id, PublicJob.status == PublicJobStatus.PUBLISHED.value)
                .order_by(PublicJob.published_at.desc())
            )
        ).scalars()
    )
    return org, jobs


@router.get("/job-feeds/{token}/indeed.xml")
async def indeed_job_feed(token: str, db: DbDep, settings: SettingsDep) -> Response:
    """D31: the same open roles in Indeed's XML format. Indeed and most job
    aggregators accept it. Same token as the LinkedIn feed."""
    from recruiter_ai.sourcing import distribution

    org, jobs = await _feed_org_and_jobs(db, token)
    body = distribution.indeed_feed(
        organization_name=org.name, app_url=settings.app_url, jobs=jobs, companies=await _named_clients(db, jobs))
    return Response(content=body, media_type="application/xml", headers={"Cache-Control": "public, max-age=900"})


@router.get("/jobs-sitemap")
async def jobs_sitemap(db: DbDep) -> list[dict[str, str]]:
    """D31: every open job, so the web app's /sitemap.xml lets search engines
    (and Google for Jobs) find new postings. Public data only."""
    from sqlalchemy import select

    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.public_job import PublicJob

    rows = (
        await db.execute(
            select(PublicJob.slug, PublicJob.updated_at)
            .join(Organization, Organization.id == PublicJob.organization_id)
            .where(PublicJob.status == PublicJobStatus.PUBLISHED.value, Organization.suspended_at.is_(None))
            .order_by(PublicJob.updated_at.desc())
            .limit(45000)
        )
    ).all()
    return [{"slug": slug, "updated_at": updated.isoformat()} for slug, updated in rows]
