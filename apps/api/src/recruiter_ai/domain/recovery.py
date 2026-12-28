"""Candidate processing job lease recovery and reconciliation."""

from __future__ import annotations

from recruiter_ai.domain.processing_failures import INTERRUPTED, raise_processing_failed

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from recruiter_ai.domain.enums import ProcessingJobStatus, TwinRunStatus
from recruiter_ai.domain.erasure_guard import PersonErased, hold_person
from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.models.twin_run import TwinRun
from recruiter_ai.sourcing.telemetry import log_stalled_job_recovered

logger = logging.getLogger(__name__)


# Founder decision (2026-12-23, F4): how often an interrupted first read is
# queued again by itself. After that the recruiter is asked, as before.
MAX_INTERRUPTIONS = 1


async def _is_first_read(session: AsyncSession, job: CandidateProcessingJob) -> bool:
    """True until the Twin has judged this resume, or the answer it is reading.

    D13: people already judged are never read again unasked. So a re-evaluation
    of the same file is not a first read; a new file or a new answer is."""
    from recruiter_ai.domain.models.evidence import Decision, ResumeArtifact
    from recruiter_ai.domain.models.investigation import ScreeningResponse, ScreeningSession

    sha = select(ResumeArtifact.content_sha256).where(ResumeArtifact.id == job.resume_artifact_id).scalar_subquery()
    judged_at = (await session.execute(
        select(func.max(Decision.created_at))
        .join(CandidateProcessingJob, CandidateProcessingJob.twin_run_id == Decision.twin_run_id)
        .join(ResumeArtifact, ResumeArtifact.id == CandidateProcessingJob.resume_artifact_id)
        .where(
            Decision.application_id == job.application_id,
            CandidateProcessingJob.id != job.id,
            ResumeArtifact.content_sha256 == sha,
        ))).scalar_one()
    if judged_at is None:
        return True
    return (await session.execute(
        select(ScreeningResponse.id)
        .join(ScreeningSession, ScreeningSession.id == ScreeningResponse.screening_session_id)
        .where(ScreeningSession.application_id == job.application_id, ScreeningResponse.created_at > judged_at)
        .limit(1))).first() is not None


async def _interrupted(session: AsyncSession, job: CandidateProcessingJob, now: datetime) -> None:
    """The one place that decides what becomes of a reading that was cut off. The
    caller holds the job. Every stage saves its work whole and skips what is
    already saved, so the reading goes on from the stage it was in."""
    lease = job.lease_expires_at
    job.lease_expires_at = None
    job.claim_id = None
    if job.interruptions < MAX_INTERRUPTIONS and await _is_first_read(session, job):
        job.interruptions += 1
        job.status = ProcessingJobStatus.QUEUED.value
        # Nothing went wrong with the reading, so it keeps its retries.
        job.attempts = max(0, job.attempts - 1)
        job.next_retry_at = now  # the next sweep queues it, if the queue has not
        logger.warning("candidate_reading_resumed job=%s stage=%s", job.id, job.current_stage)
    else:
        job.status = ProcessingJobStatus.FAILED.value
        job.completed_at = now
        job.last_error_code = "LEASE_EXPIRED"
        # Shown to the recruiter; the stage stays in the log and the code.
        job.last_error_detail = INTERRUPTED
        await raise_processing_failed(session, job, INTERRUPTED)
        if job.twin_run_id:
            twin_run = await session.get(TwinRun, job.twin_run_id)
            if twin_run and twin_run.status == TwinRunStatus.RUNNING.value:
                twin_run.status = TwinRunStatus.FAILED.value
                twin_run.errors = list(twin_run.errors or []) + [
                    {"error": "Worker lease expired during execution", "stage": job.current_stage}
                ]
    log_stalled_job_recovered(
        job_id=job.id,
        application_id=job.application_id,
        org_id=job.organization_id,
        stage=job.current_stage,
        lease_expires_at=lease.isoformat() if lease else None,
    )


async def _hold_if(session: AsyncSession, job_id: UUID, *conditions) -> CandidateProcessingJob | None:
    """The job, locked in the order erasure uses (person, then job), if it still
    meets the conditions and nobody else is dealing with it."""
    application_id = await session.scalar(
        select(CandidateProcessingJob.application_id).where(CandidateProcessingJob.id == job_id))
    try:
        await hold_person(session, application_id=application_id)
    except PersonErased:
        return None
    return (await session.execute(
        select(CandidateProcessingJob).where(CandidateProcessingJob.id == job_id, *conditions)
        .with_for_update(skip_locked=True).execution_options(populate_existing=True))).scalar_one_or_none()


async def release_reading(session_factory: async_sessionmaker, job_id: UUID, claim_id: UUID) -> None:
    """This worker is being stopped (a release, a restart, or its time was up):
    hand the reading back now instead of leaving it to look alive for minutes."""
    async with session_factory() as session:
        job = await _hold_if(
            session, job_id, CandidateProcessingJob.claim_id == claim_id,
            CandidateProcessingJob.status == ProcessingJobStatus.RUNNING.value)
        if job is not None:
            await _interrupted(session, job, datetime.now(UTC))
            await session.commit()


async def recover_stalled_candidate_jobs(
    session_factory: async_sessionmaker,
    *,
    reference_time: datetime | None = None,
    default_lease_timeout_minutes: int = 15,
    max_batch: int = 50,
) -> list[UUID]:
    """Find readings whose worker died without a word (its lease ran out) and
    settle each one (`_interrupted`): a first read is queued again once, anything
    else ends FAILED with LEASE_EXPIRED and is put in front of the recruiter.

    Safe to run twice at once: each job is settled in its own transaction, under
    its lock, and only if it is still stalled.
    """
    now = reference_time or datetime.now(UTC)
    cutoff_legacy = now - timedelta(minutes=default_lease_timeout_minutes)
    stalled = (
        CandidateProcessingJob.status == ProcessingJobStatus.RUNNING.value,
        or_(
            CandidateProcessingJob.lease_expires_at < now,
            CandidateProcessingJob.lease_expires_at.is_(None) & (CandidateProcessingJob.started_at < cutoff_legacy),
        ),
    )
    async with session_factory() as session:
        ids = (await session.execute(
            select(CandidateProcessingJob.id).where(*stalled)
            .order_by(CandidateProcessingJob.started_at.asc().nulls_first()).limit(max_batch))).scalars().all()
    recovered_job_ids: list[UUID] = []
    for job_id in ids:
        async with session_factory() as session:
            job = await _hold_if(session, job_id, *stalled)
            if job is None:
                continue
            await _interrupted(session, job, now)
            await session.commit()
            recovered_job_ids.append(job_id)
    if recovered_job_ids:
        logger.info("Settled %d interrupted candidate readings", len(recovered_job_ids))
    return recovered_job_ids


async def requeue_stale_queued_jobs(
    session_factory: async_sessionmaker,
    arq_pool,
    *,
    reference_time: datetime | None = None,
    max_batch: int = 50,
) -> list[UUID]:
    """Re-queue QUEUED jobs that no worker picked up (G-08), and RETRY_WAIT
    jobs whose retry the queue lost (G-09).

    A job is stale when its `next_retry_at` deadline has passed, or, for rows
    created before G-08 (no deadline), when it was created more than
    ENQUEUE_GRACE ago. The deadline is pushed forward before queueing so a job
    is re-queued at most once per grace window. Duplicate queue entries are
    safe: the runtime claims a job under a row lock.
    """
    from recruiter_ai.infra.jobs import ENQUEUE_GRACE, PROCESS_CANDIDATE

    now = reference_time or datetime.now(UTC)
    async with session_factory() as session:
        stmt = (
            select(CandidateProcessingJob)
            .where(
                or_(
                    (CandidateProcessingJob.status == ProcessingJobStatus.QUEUED.value)
                    & or_(
                        CandidateProcessingJob.next_retry_at < now,
                        (
                            CandidateProcessingJob.next_retry_at.is_(None)
                            & (CandidateProcessingJob.created_at < now - ENQUEUE_GRACE)
                        ),
                    ),
                    # G-09: a retry ARQ should already have run (deadline plus a
                    # grace window) was lost from the queue; run it again.
                    (CandidateProcessingJob.status == ProcessingJobStatus.RETRY_WAIT.value)
                    & (CandidateProcessingJob.next_retry_at < now - ENQUEUE_GRACE),
                ),
            )
            .order_by(CandidateProcessingJob.created_at.asc())
            .limit(max_batch)
            .with_for_update(skip_locked=True)
        )
        jobs = (await session.execute(stmt)).scalars().all()
        job_ids = [job.id for job in jobs]
        for job in jobs:
            job.next_retry_at = now + ENQUEUE_GRACE
        await session.commit()

    requeued: list[UUID] = []
    for job_id in job_ids:
        try:
            await arq_pool.enqueue_job(PROCESS_CANDIDATE, job_id)
            requeued.append(job_id)
            logger.warning("Re-queued stale QUEUED candidate job %s", job_id)
        except Exception:
            logger.exception("Re-queue failed for job %s; will retry after the grace window", job_id)
    return requeued


SCREENING_REPLY_WINDOW = timedelta(days=5)


async def flag_unanswered_screenings(
    session_factory: async_sessionmaker,
    *,
    reference_time: datetime | None = None,
    max_batch: int = 100,
) -> list[UUID]:
    """Raise a recruiter item when a sent screening question has had no reply
    for SCREENING_REPLY_WINDOW (Phase 3 reliability).

    The candidate is not contacted. The link stays open, so a late answer is
    still processed. At most one item per communication.
    """
    from recruiter_ai.domain.enums import AttentionPriority, AttentionStatus, CommunicationStatus, ScreeningSessionStatus
    from recruiter_ai.domain.models.attention import AttentionItem
    from recruiter_ai.domain.models.candidate import CandidateApplication
    from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication, ScreeningSession

    now = reference_time or datetime.now(UTC)
    flagged: list[UUID] = []
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(InvestigationCommunication, Investigation, ScreeningSession)
                .join(Investigation, Investigation.id == InvestigationCommunication.investigation_id)
                .join(ScreeningSession, ScreeningSession.investigation_id == Investigation.id)
                .where(
                    InvestigationCommunication.status == CommunicationStatus.SENT.value,
                    InvestigationCommunication.sent_at < now - SCREENING_REPLY_WINDOW,
                    ScreeningSession.status == ScreeningSessionStatus.WAITING.value,
                )
                .limit(max_batch)
            )
        ).all()
        for comm, inv, _session_row in rows:
            existing = (
                await session.execute(
                    select(AttentionItem).where(
                        AttentionItem.organization_id == inv.organization_id,
                        AttentionItem.application_id == inv.application_id,
                        AttentionItem.reason == "screening_unanswered",
                    )
                )
            ).scalars().all()
            if any((i.context or {}).get("communication_id") == str(comm.id) for i in existing):
                continue
            session.add(AttentionItem(
                organization_id=inv.organization_id,
                hiring_goal_id=inv.hiring_goal_id,
                application_id=inv.application_id,
                status=AttentionStatus.OPEN.value,
                priority=AttentionPriority.ATTENTION.value,
                reason="screening_unanswered",
                context={
                    "kind": "screening_unanswered",
                    "communication_id": str(comm.id),
                    "title": "Candidate has not replied",
                    "description": (
                        f"No answer to the screening question after {SCREENING_REPLY_WINDOW.days} days. "
                        "The link stays open. Decide whether to follow up yourself, hold, or move on."
                    ),
                },
            ))
            app = await session.get(CandidateApplication, inv.application_id)
            if app is not None:
                app.waiting_for = "recruiter"
            flagged.append(comm.id)
        await session.commit()
    if flagged:
        logger.info("Flagged %d unanswered screening(s)", len(flagged))
    return flagged
