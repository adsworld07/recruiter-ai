"""Enqueue candidate processing only after the database commit (G-08).

Queueing before the request transaction commits lets a fast worker read a job
that does not exist yet (it logs "not found" and returns), and a failed commit
after queueing leaves a queued job for a row that never existed. This helper
commits first, then queues. If queueing fails, the job row stays QUEUED with a
`next_retry_at` deadline, and `requeue_stale_queued_jobs` re-queues it.
Duplicate queue entries are harmless: `process_candidate_job` claims the job
under a row lock and a second runner returns immediately.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.models.candidate import CandidateProcessingJob

logger = logging.getLogger(__name__)

# A queued job not picked up within this window is re-queued by recovery.
ENQUEUE_GRACE = timedelta(minutes=5)
PROCESS_CANDIDATE = "process_candidate"


async def commit_then_enqueue(db: AsyncSession, arq_pool: Any, job_ids: Iterable[UUID]) -> list[UUID]:
    """Commit the current transaction, then queue each job. Returns the ids that failed to queue."""
    ids = list(dict.fromkeys(job_ids))
    if ids:
        await db.execute(
            update(CandidateProcessingJob)
            .where(CandidateProcessingJob.id.in_(ids))
            .values(next_retry_at=datetime.now(UTC) + ENQUEUE_GRACE)
        )
    await db.commit()
    failed: list[UUID] = []
    for job_id in ids:
        try:
            await arq_pool.enqueue_job(PROCESS_CANDIDATE, job_id)
        except Exception:
            # Not hidden: logged, and recovered by the stale-QUEUED sweep.
            logger.exception("enqueue_failed job_id=%s (will be re-queued by recovery)", job_id)
            failed.append(job_id)
    return failed
