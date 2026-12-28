"""Erasure wins over work already in progress (CTO review F1).

A reading loads a resume, asks a model about it for many seconds, then writes.
If the person was erased in between, that write brought them back. So before
writing anything about a person, a transaction takes `hold_person`:

* erasure locks the same row exclusively, so it waits for a write in progress
  and then clears it, and
* a write that comes after an erasure sees it and stops.

Take the locks in this order everywhere: person, then reading job, then the
rest. Never hold them across a model call.
"""

from __future__ import annotations

from contextvars import ContextVar
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.enums import ProcessingJobStatus
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob

_STOPPED = (ProcessingJobStatus.FAILED.value, ProcessingJobStatus.CANCELLED.value)


# The claim this worker made on the job it is reading (F4). An interrupted job is
# given to another worker; the first may only have been frozen, and must not write.
my_claim: ContextVar[UUID | None] = ContextVar("my_claim", default=None)


class ReadingStopped(RuntimeError):
    """This reading may write nothing more: it was cancelled, or it ended elsewhere."""


class PersonErased(ReadingStopped):
    """The person's data was erased while this was running."""


async def hold_person(session: AsyncSession, *, candidate_id: UUID | None = None, application_id: UUID | None = None) -> None:
    """Keep an erasure out until this transaction ends; raise if it came first."""
    stmt = select(Candidate.pii_cleared_at)
    if candidate_id is not None:
        stmt = stmt.where(Candidate.id == candidate_id)
    else:
        stmt = stmt.where(Candidate.id == select(CandidateApplication.candidate_id).where(
            CandidateApplication.id == application_id).scalar_subquery())
    with session.no_autoflush:  # nothing may be written before the lock is held
        row = (await session.execute(stmt.with_for_update(read=True, key_share=True))).first()
    if row is None or row[0] is not None:
        raise PersonErased("The person was erased")


async def hold_reading(session: AsyncSession, job_id: UUID, *, moving_on: bool = False) -> CandidateProcessingJob:
    """`hold_person` for a reading job, and the job itself, not stopped meanwhile.
    Call it after the last model call and before the first write. `moving_on`: the
    job is about to change state, so it must not have finished either."""
    with session.no_autoflush:
        application_id = (await session.execute(
            select(CandidateProcessingJob.application_id).where(CandidateProcessingJob.id == job_id))).scalar_one_or_none()
        if application_id is None:
            raise ReadingStopped(f"Job {job_id} is no longer running (it is gone)")
        await hold_person(session, application_id=application_id)
        job = (await session.execute(
            select(CandidateProcessingJob).where(CandidateProcessingJob.id == job_id).with_for_update()
            .execution_options(populate_existing=True))).scalar_one()
    if job.status in _STOPPED or (moving_on and job.status == ProcessingJobStatus.COMPLETED.value):
        raise ReadingStopped(f"Job {job_id} is no longer running (status={job.status})")
    if (claim := my_claim.get()) is not None and job.claim_id != claim:
        raise ReadingStopped(f"Job {job_id} is no longer running here (another worker took it over)")
    return job


def _chat_lock(organization_id: UUID, *, shared: bool):
    lock = func.pg_advisory_xact_lock_shared if shared else func.pg_advisory_xact_lock
    return select(lock(func.hashtext(f"erasure:{organization_id}")))


async def keep_chat_out(session: AsyncSession, organization_id: UUID) -> None:
    """Erasure's side: no Twin answer is saved while the chats are being cleaned."""
    await session.execute(_chat_lock(organization_id, shared=False))


async def erased_so_far(session: AsyncSession, organization_id: UUID, *, before_saving: bool = False) -> int:
    """How many people this workspace has erased. A Twin answer is about anyone in
    the role, so it is kept only if this number did not move while it was written."""
    if before_saving:
        await session.execute(_chat_lock(organization_id, shared=True))
    return (await session.execute(select(func.count()).select_from(Candidate).where(
        Candidate.organization_id == organization_id, Candidate.pii_cleared_at.is_not(None)))).scalar_one()
