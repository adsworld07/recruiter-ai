"""G-08: background jobs are queued only after the database commit, queue
failures are recovered, and duplicate deliveries never run concurrently."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.recovery import requeue_stale_queued_jobs
from recruiter_ai.infra.jobs import ENQUEUE_GRACE, commit_then_enqueue

from tests.conftest import register_user


async def _application(client, session_factory, org: str) -> UUID:
    await register_user(client, email=f"r@{org}.example.com", organization_name=org)
    goal_id = UUID((await client.post("/v1/hiring-goals", json={"title": "Role", "description_raw": "R."})).json()["id"])
    async with session_factory() as session:
        (await session.get(HiringGoal, goal_id)).status = "published"
        await session.commit()
    res = await client.post(f"/v1/hiring-goals/{goal_id}/candidates", json={"name": "Synthetic", "email": "s@example.com"})
    return UUID(res.json()["application_id"])


def _pdf() -> bytes:
    return b"%PDF-1.4\n% synthetic test file, not a real resume\n"


async def test_job_row_is_committed_before_it_is_queued(app, client, session_factory) -> None:
    app_id = await _application(client, session_factory, "commitorder")
    seen_in_db: list[bool] = []

    async def enqueue_job(name, job_id, **kwargs):
        # A worker reading the job at enqueue time must find it (separate session).
        async with session_factory() as session:
            seen_in_db.append(await session.get(CandidateProcessingJob, job_id) is not None)

    app.state.arq_pool = MagicMock()
    app.state.arq_pool.enqueue_job = AsyncMock(side_effect=enqueue_job)
    res = await client.post(f"/v1/applications/{app_id}/resume", files={"file": ("cv.pdf", _pdf(), "application/pdf")})
    assert res.status_code == 200, res.text
    assert seen_in_db == [True]


async def test_queue_failure_leaves_a_recoverable_job(app, client, session_factory) -> None:
    app_id = await _application(client, session_factory, "queuedown")
    app.state.arq_pool = AsyncMock()
    app.state.arq_pool.enqueue_job.side_effect = ConnectionError("redis down")
    res = await client.post(f"/v1/applications/{app_id}/resume", files={"file": ("cv.pdf", _pdf(), "application/pdf")})
    assert res.status_code == 200, res.text
    job_id = UUID(res.json()["processing_job_id"])

    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, job_id)
        assert job.status == "queued" and job.next_retry_at is not None
        deadline = job.next_retry_at

    pool = AsyncMock()
    # Within the grace window nothing is re-queued.
    assert await requeue_stale_queued_jobs(session_factory, pool, reference_time=deadline - timedelta(seconds=1)) == []
    # After it, the job is re-queued exactly once per window.
    later = deadline + timedelta(seconds=1)
    assert await requeue_stale_queued_jobs(session_factory, pool, reference_time=later) == [job_id]
    assert await requeue_stale_queued_jobs(session_factory, pool, reference_time=later) == []
    pool.enqueue_job.assert_awaited_once_with("process_candidate", job_id)


async def test_legacy_queued_rows_without_deadline_are_recovered(client, session_factory) -> None:
    app_id = await _application(client, session_factory, "legacyqueued")
    from recruiter_ai.domain.models.evidence import ResumeArtifact

    async with session_factory() as session:
        from recruiter_ai.domain.models.candidate import CandidateApplication

        a = await session.get(CandidateApplication, app_id)
        art = ResumeArtifact(
            id=uuid4(), organization_id=a.organization_id, candidate_id=a.candidate_id, application_id=a.id,
            s3_key="x", content_sha256="2" * 64, file_name="cv.pdf", mime_type="application/pdf", parse_status="pending",
        )
        session.add(art)
        await session.flush()
        job = CandidateProcessingJob(
            id=uuid4(), organization_id=a.organization_id, hiring_goal_id=a.hiring_goal_id, application_id=a.id,
            resume_artifact_id=art.id, status="queued", current_stage="received",
        )
        session.add(job)
        await session.commit()
        created = job.created_at
    pool = AsyncMock()
    assert await requeue_stale_queued_jobs(session_factory, pool, reference_time=created + ENQUEUE_GRACE / 2) == []
    assert await requeue_stale_queued_jobs(session_factory, pool, reference_time=created + ENQUEUE_GRACE * 2) == [job.id]


async def test_failed_commit_queues_nothing() -> None:
    db = MagicMock()
    db.execute = AsyncMock()
    db.commit = AsyncMock(side_effect=RuntimeError("commit failed"))
    pool = AsyncMock()
    with pytest.raises(RuntimeError):
        await commit_then_enqueue(db, pool, [uuid4()])
    pool.enqueue_job.assert_not_called()


async def test_duplicate_delivery_does_not_run_a_job_with_a_live_lease(client, session_factory) -> None:
    from recruiter_ai.twin.runtime import process_candidate_job

    app_id = await _application(client, session_factory, "duplicate")
    from recruiter_ai.domain.models.candidate import CandidateApplication
    from recruiter_ai.domain.models.evidence import ResumeArtifact

    async with session_factory() as session:
        a = await session.get(CandidateApplication, app_id)
        art = ResumeArtifact(
            id=uuid4(), organization_id=a.organization_id, candidate_id=a.candidate_id, application_id=a.id,
            s3_key="x", content_sha256="3" * 64, file_name="cv.pdf", mime_type="application/pdf", parse_status="pending",
        )
        session.add(art)
        await session.flush()
        job = CandidateProcessingJob(
            id=uuid4(), organization_id=a.organization_id, hiring_goal_id=a.hiring_goal_id, application_id=a.id,
            resume_artifact_id=art.id, status="running", current_stage="received", attempts=1,
            lease_expires_at=datetime.now(UTC) + timedelta(minutes=3),
        )
        session.add(job)
        await session.commit()
        job_id = job.id

    llm = MagicMock()
    await process_candidate_job(session_factory, llm, MagicMock(), job_id)
    async with session_factory() as session:
        after = (await session.execute(select(CandidateProcessingJob).where(CandidateProcessingJob.id == job_id))).scalar_one()
    assert after.status == "running" and after.attempts == 1  # untouched
    assert not llm.method_calls
