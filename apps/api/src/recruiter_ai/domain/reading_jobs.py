"""Which reading job speaks for an application (CTO review F3).

Everyone starts with one, but a retry, a new resume or changed criteria each add
another. Ask here instead of expecting exactly one.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.enums import ProcessingJobStage, ProcessingJobStatus
from recruiter_ai.domain.models.candidate import CandidateProcessingJob

IN_PROGRESS = (
    ProcessingJobStatus.QUEUED.value, ProcessingJobStatus.RUNNING.value, ProcessingJobStatus.RETRY_WAIT.value)


async def newest_job(
    session: AsyncSession, application_id: UUID, *, organization_id: UUID | None = None, content_sha256: str | None = None,
) -> CandidateProcessingJob | None:
    """The latest job; with `content_sha256`, the latest that reads that exact file."""
    stmt = select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == application_id)
    if organization_id is not None:
        stmt = stmt.where(CandidateProcessingJob.organization_id == organization_id)
    if content_sha256 is not None:
        from recruiter_ai.domain.models.evidence import ResumeArtifact

        stmt = stmt.join(ResumeArtifact, ResumeArtifact.id == CandidateProcessingJob.resume_artifact_id).where(
            ResumeArtifact.content_sha256 == content_sha256)
    return (await session.execute(stmt.order_by(
        CandidateProcessingJob.created_at.desc(), CandidateProcessingJob.id.desc()).limit(1))).scalar_one_or_none()


async def wake_for_answer(session: AsyncSession, application_id: UUID) -> CandidateProcessingJob | None:
    """A screening answer was just saved. Returns the job to queue, or None when a
    reading is in progress: that one reads the answer when it ends (the runtime
    looks before it completes), so it is not disturbed."""
    jobs = list((await session.execute(
        select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == application_id)
        .order_by(CandidateProcessingJob.created_at.desc(), CandidateProcessingJob.id.desc())
        .with_for_update().execution_options(populate_existing=True))).scalars())
    if any(j.status in IN_PROGRESS for j in jobs):
        return None
    # The newest that read the resume: the answer is judged with what it found.
    job = next((j for j in jobs if j.twin_run_id is not None and j.status != ProcessingJobStatus.CANCELLED.value), None)
    for other in jobs:
        if other is not job and other.status == ProcessingJobStatus.WAITING.value:
            other.status, other.completed_at = ProcessingJobStatus.COMPLETED.value, datetime.now(UTC)  # its wait is over
    if job is not None:
        job.status = ProcessingJobStatus.QUEUED.value
        job.current_stage = ProcessingJobStage.EVALUATING_RESPONSE.value
        job.completed_at = None
        job.last_error_code = None
        job.last_error_detail = None
        job.interruptions = 0  # this answer has not been read before (F4)
    return job
