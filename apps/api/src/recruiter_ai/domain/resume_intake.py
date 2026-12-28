"""A resume file becomes an application and a reading job: the same path whether
it was uploaded or arrived by email (B-16)."""

from __future__ import annotations

import hashlib
from uuid import UUID, uuid4

from sqlalchemy import Row, select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.candidates import CreateCandidateInput, create_candidate_application
from recruiter_ai.domain.enums import CandidateSource, ProcessingJobStage, ProcessingJobStatus
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.infra.storage import store_file
from recruiter_ai.infra.uploads import ValidatedResume


async def already_on_role(db: AsyncSession, repo: TenantRepository, *, hiring_goal_id: UUID, sha: str) -> Row[tuple[str | None]] | None:
    """(name,) of the person this exact file belongs to in the role; the name is None until it is read."""
    return (await db.execute(
        select(Candidate.name).join(ResumeArtifact, ResumeArtifact.candidate_id == Candidate.id)
        .join(CandidateApplication, CandidateApplication.id == ResumeArtifact.application_id)
        .where(ResumeArtifact.content_sha256 == sha, CandidateApplication.hiring_goal_id == hiring_goal_id,
               ResumeArtifact.organization_id == repo.organization_id).limit(1))).first()


async def add_resume(
    db: AsyncSession, repo: TenantRepository, *, hiring_goal_id: UUID, resume: ValidatedResume,
    source: CandidateSource = CandidateSource.MANUAL,
) -> UUID | None:
    """The reading job's id, or None when this exact file is already in the role.
    The caller commits, then queues the job."""
    sha = hashlib.sha256(resume.content).hexdigest()
    if await already_on_role(db, repo, hiring_goal_id=hiring_goal_id, sha=sha) is not None:
        return None
    made = await create_candidate_application(
        db, repo, hiring_goal_id=hiring_goal_id, data=CreateCandidateInput(name=None, source=source))
    artifact = ResumeArtifact(
        id=uuid4(), organization_id=repo.organization_id, candidate_id=made.candidate_id, application_id=made.application_id,
        s3_key=await store_file(sha, resume.content, organization_id=repo.organization_id), content_sha256=sha,
        file_name=resume.filename, mime_type=resume.mime_type, parse_status="pending")
    db.add(artifact)
    await db.flush()
    job = CandidateProcessingJob(
        id=uuid4(), organization_id=repo.organization_id, hiring_goal_id=hiring_goal_id, application_id=made.application_id,
        resume_artifact_id=artifact.id, status=ProcessingJobStatus.QUEUED.value, current_stage=ProcessingJobStage.RECEIVED.value)
    db.add(job)
    await db.flush()
    return job.id
