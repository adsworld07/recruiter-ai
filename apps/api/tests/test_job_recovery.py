import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from recruiter_ai.domain.enums import ProcessingJobStatus, ProcessingJobStage, TwinRunStatus
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.twin_run import TwinRun
from recruiter_ai.domain.recovery import recover_stalled_candidate_jobs
from recruiter_ai.twin.runtime import _advance_stage


from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.user import User

# Since F4 (product decision, 2026-12-23) a first read that is cut off is queued
# again once by itself (tests/test_interrupted_reads.py). These tests are about
# what happens when that has been used up, so their jobs start from there.
ONCE_ALREADY = 1


async def create_hiring_fixture(session: AsyncSession):
    org_id = uuid4()
    org = Organization(id=org_id, name=f"Test Org {uuid4().hex[:6]}")
    session.add(org)

    user_id = uuid4()
    user = User(
        id=user_id,
        email=f"recruiter_{uuid4().hex[:6]}@example.com",
        name="Lead Recruiter",
        password_hash="mock_hash",
    )
    session.add(user)
    await session.flush()

    goal = HiringGoal(
        id=uuid4(),
        organization_id=org_id,
        created_by=user_id,
        title="Senior Reliability Engineer",
        description_raw="Expert in high-availability and distributed systems.",
        target_hires=1,
    )
    session.add(goal)

    candidate = Candidate(
        id=uuid4(),
        organization_id=org_id,
        name="Reliability Expert",
        email=f"candidate_{uuid4().hex[:6]}@recruiter-ai.example",
        source="external_sourcing",
    )
    session.add(candidate)
    await session.flush()

    app = CandidateApplication(
        id=uuid4(),
        organization_id=org_id,
        hiring_goal_id=goal.id,
        candidate_id=candidate.id,
        source="external_sourcing",
        stage="applied",
    )
    session.add(app)
    await session.flush()

    artifact = ResumeArtifact(
        id=uuid4(),
        organization_id=org_id,
        candidate_id=candidate.id,
        application_id=app.id,
        s3_key="mock_s3_key",
        content_sha256="abc123sha",
        mime_type="application/pdf",
        parse_status="pending",
    )
    session.add(artifact)

    twin_run = TwinRun(
        id=uuid4(),
        organization_id=org_id,
        hiring_goal_id=goal.id,
        application_id=app.id,
        status=TwinRunStatus.RUNNING.value,
        runtime_version="twin-runtime-v1",
        model_config_version="llm-config-v1",
        prompt_version="prompt-v1",
        context_snapshot={},
    )
    session.add(twin_run)
    await session.flush()

    return org_id, goal.id, app.id, artifact.id, twin_run.id


@pytest.mark.asyncio
async def test_active_job_with_valid_heartbeat_is_not_recovered(session: AsyncSession, session_factory: async_sessionmaker):
    org_id, goal_id, app_id, art_id, run_id = await create_hiring_fixture(session)
    now = datetime.now(UTC)

    # Job is active with a valid lease expiring in 3 minutes
    active_job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=org_id,
        hiring_goal_id=goal_id,
        application_id=app_id,
        resume_artifact_id=art_id,
        twin_run_id=run_id,
        status=ProcessingJobStatus.RUNNING.value,
        current_stage=ProcessingJobStage.UNDERSTANDING.value,
        attempts=1,
        started_at=now - timedelta(seconds=30),
        heartbeat_at=now - timedelta(seconds=10),
        lease_expires_at=now + timedelta(seconds=170),
    )
    session.add(active_job)
    await session.commit()

    # Run recovery
    recovered = await recover_stalled_candidate_jobs(session_factory, reference_time=now)
    assert active_job.id not in recovered

    # Verify job status unchanged
    refreshed = await session.get(CandidateProcessingJob, active_job.id)
    assert refreshed.status == ProcessingJobStatus.RUNNING.value
    assert refreshed.lease_expires_at is not None


@pytest.mark.asyncio
async def test_abandoned_job_is_recovered(session: AsyncSession, session_factory: async_sessionmaker):
    org_id, goal_id, app_id, art_id, run_id = await create_hiring_fixture(session)
    now = datetime.now(UTC)

    # Job was running but lease expired 2 minutes ago
    crashed_job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=org_id,
        hiring_goal_id=goal_id,
        application_id=app_id,
        resume_artifact_id=art_id,
        twin_run_id=run_id,
        status=ProcessingJobStatus.RUNNING.value,
        current_stage=ProcessingJobStage.PARSING.value,
        attempts=1,
        interruptions=ONCE_ALREADY,
        started_at=now - timedelta(minutes=5),
        heartbeat_at=now - timedelta(minutes=5),
        lease_expires_at=now - timedelta(minutes=2),
    )
    session.add(crashed_job)
    await session.commit()

    # Run recovery
    recovered = await recover_stalled_candidate_jobs(session_factory, reference_time=now)
    assert crashed_job.id in recovered

    # Verify job transitioned to FAILED with LEASE_EXPIRED code
    async with session_factory() as check_session:
        refreshed = await check_session.get(CandidateProcessingJob, crashed_job.id)
        assert refreshed.status == ProcessingJobStatus.FAILED.value
        assert refreshed.last_error_code == "LEASE_EXPIRED"
        assert "interrupted" in refreshed.last_error_detail  # recruiter-facing; the stage is in the log
        assert refreshed.completed_at is not None
        assert refreshed.lease_expires_at is None

        # Verify associated TwinRun was marked failed
        twin_run = await check_session.get(TwinRun, run_id)
        assert twin_run.status == TwinRunStatus.FAILED.value


@pytest.mark.asyncio
async def test_recovery_idempotence(session: AsyncSession, session_factory: async_sessionmaker):
    org_id, goal_id, app_id, art_id, run_id = await create_hiring_fixture(session)
    now = datetime.now(UTC)

    crashed_job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=org_id,
        hiring_goal_id=goal_id,
        application_id=app_id,
        resume_artifact_id=art_id,
        twin_run_id=run_id,
        status=ProcessingJobStatus.RUNNING.value,
        current_stage=ProcessingJobStage.PARSING.value,
        attempts=1,
        interruptions=ONCE_ALREADY,
        started_at=now - timedelta(minutes=10),
        heartbeat_at=now - timedelta(minutes=10),
        lease_expires_at=now - timedelta(minutes=5),
    )
    session.add(crashed_job)
    await session.commit()

    # First recovery run
    first_run = await recover_stalled_candidate_jobs(session_factory, reference_time=now)
    assert crashed_job.id in first_run

    # Second recovery run immediately after
    second_run = await recover_stalled_candidate_jobs(session_factory, reference_time=now)
    assert len(second_run) == 0


@pytest.mark.asyncio
async def test_concurrent_recovery_safety(session: AsyncSession, session_factory: async_sessionmaker):
    """Multiple recovery workers executing in parallel do not produce race conditions."""
    org_id, goal_id, app_id, art_id, run_id = await create_hiring_fixture(session)
    now = datetime.now(UTC)

    stalled_job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=org_id,
        hiring_goal_id=goal_id,
        application_id=app_id,
        resume_artifact_id=art_id,
        twin_run_id=run_id,
        status=ProcessingJobStatus.RUNNING.value,
        current_stage=ProcessingJobStage.VERIFYING.value,
        attempts=1,
        interruptions=ONCE_ALREADY,
        started_at=now - timedelta(minutes=8),
        heartbeat_at=now - timedelta(minutes=8),
        lease_expires_at=now - timedelta(minutes=5),
    )
    session.add(stalled_job)
    await session.commit()

    # Launch two concurrent recovery calls
    results = await asyncio.gather(
        recover_stalled_candidate_jobs(session_factory, reference_time=now),
        recover_stalled_candidate_jobs(session_factory, reference_time=now),
    )

    all_recovered = [jid for sublist in results for jid in sublist]
    # Exactly one recovery execution claimed the job
    assert all_recovered == [stalled_job.id]

    async with session_factory() as check_session:
        refreshed = await check_session.get(CandidateProcessingJob, stalled_job.id)
        assert refreshed.status == ProcessingJobStatus.FAILED.value


@pytest.mark.asyncio
async def test_zombie_worker_guard(session: AsyncSession, session_factory: async_sessionmaker):
    """A worker whose job was recovered while paused cannot overwrite the job state."""
    org_id, goal_id, app_id, art_id, run_id = await create_hiring_fixture(session)
    now = datetime.now(UTC)

    job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=org_id,
        hiring_goal_id=goal_id,
        application_id=app_id,
        resume_artifact_id=art_id,
        twin_run_id=run_id,
        status=ProcessingJobStatus.RUNNING.value,
        current_stage=ProcessingJobStage.PARSING.value,
        attempts=1,
        interruptions=ONCE_ALREADY,
        started_at=now - timedelta(minutes=5),
        heartbeat_at=now - timedelta(minutes=5),
        lease_expires_at=now - timedelta(minutes=2),
    )
    session.add(job)
    await session.commit()

    # Recovery marks it FAILED
    await recover_stalled_candidate_jobs(session_factory, reference_time=now)

    # Zombie worker wakes up and attempts to advance to PARSED
    with pytest.raises(RuntimeError) as exc_info:
        await _advance_stage(
            session_factory,
            job.id,
            ProcessingJobStage.PARSING.value,
            ProcessingJobStage.PARSED.value,
        )
    assert "no longer running" in str(exc_info.value)

    # Confirm job remains FAILED and stage was NOT advanced
    async with session_factory() as check_session:
        refreshed = await check_session.get(CandidateProcessingJob, job.id)
        assert refreshed.status == ProcessingJobStatus.FAILED.value
        assert refreshed.current_stage == ProcessingJobStage.PARSING.value


@pytest.mark.asyncio
async def test_legacy_job_without_lease_is_recovered_by_timeout(session: AsyncSession, session_factory: async_sessionmaker):
    """Pre-migration jobs without lease_expires_at are recovered if started > 15m ago."""
    org_id, goal_id, app_id, art_id, run_id = await create_hiring_fixture(session)
    now = datetime.now(UTC)

    legacy_job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=org_id,
        hiring_goal_id=goal_id,
        application_id=app_id,
        resume_artifact_id=art_id,
        twin_run_id=run_id,
        status=ProcessingJobStatus.RUNNING.value,
        current_stage=ProcessingJobStage.UNDERSTANDING.value,
        attempts=1,
        interruptions=ONCE_ALREADY,
        started_at=now - timedelta(minutes=20),
        heartbeat_at=None,
        lease_expires_at=None,
    )
    session.add(legacy_job)
    await session.commit()

    recovered = await recover_stalled_candidate_jobs(session_factory, reference_time=now)
    assert legacy_job.id in recovered

    async with session_factory() as check_session:
        refreshed = await check_session.get(CandidateProcessingJob, legacy_job.id)
        assert refreshed.status == ProcessingJobStatus.FAILED.value
        assert refreshed.last_error_code == "LEASE_EXPIRED"


@pytest.mark.asyncio
async def test_recruiter_can_retry_recovered_stalled_job(
    client,
    session: AsyncSession,
    session_factory: async_sessionmaker,
):
    """Confirm a recovered job can be retried via the API and does not duplicate candidate records."""
    from tests.conftest import register_user

    # Register recruiter
    reg = await register_user(
        client,
        email="lead_resilience@acme.example",
        name="Resilience Lead",
        organization_name="Acme Resilience",
    )
    login_res = await client.post(
        "/v1/auth/extension/login",
        json={"email": "lead_resilience@acme.example", "password": "password123"},
    )
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    # Create goal
    goal_res = await client.post(
        "/v1/hiring-goals",
        headers=headers,
        json={"title": "Site Reliability Engineer", "description_raw": "Distributed systems, Linux, Kubernetes"},
    )
    goal_id = goal_res.json()["id"]

    # Create sourcing run
    run_res = await client.post(f"/v1/hiring-goals/{goal_id}/sourcing/runs", headers=headers, json={"target_count": 5})
    run_id = run_res.json()["id"]

    # Import candidate
    import_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "github",
            "candidate_name": "Alex Sample",
            "candidate_email": "alex@example.org",
        },
        files={"resume_file": ("alan_resume.pdf", b"%PDF-1.4 Alex Sample Kernel Resume", "application/pdf")},
    )
    assert import_res.status_code == 201
    app_id = import_res.json()["application_id"]

    # Simulate job started running and worker died (expired lease)
    now = datetime.now(UTC)
    async with session_factory() as s:
        stmt = select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == app_id)
        res = await s.execute(stmt)
        job = res.scalar_one()
        job.status = ProcessingJobStatus.RUNNING.value
        job.current_stage = ProcessingJobStage.PARSING.value
        job.interruptions = ONCE_ALREADY
        job.started_at = now - timedelta(minutes=5)
        job.heartbeat_at = now - timedelta(minutes=5)
        job.lease_expires_at = now - timedelta(minutes=2)
        await s.commit()

    # Recovery runs
    recovered = await recover_stalled_candidate_jobs(session_factory, reference_time=now)
    assert job.id in recovered

    # Recruiter triggers retry via standard endpoint
    retry_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/applications/{app_id}/retry-processing",
        headers=headers,
    )
    assert retry_res.status_code == 200
    assert retry_res.json()["status"] == "queued"
    assert retry_res.json()["retry_count"] >= 1

    # The retry starts a fresh retry budget and closes the "couldn't finish
    # reading" item that recovery raised for the recruiter.
    from recruiter_ai.domain.models.attention import AttentionItem
    async with session_factory() as s:
        new_job = await s.get(CandidateProcessingJob, UUID(retry_res.json()["job_id"]))
        assert new_job.attempts == 0
        items = (await s.execute(select(AttentionItem).where(AttentionItem.reason == "processing_failed"))).scalars().all()
        assert len(items) == 1 and items[0].status == "resolved" and items[0].resolved_at is not None

    # Verify no duplicate applications or candidate records exist
    apps_res = await client.get(f"/v1/hiring-goals/{goal_id}/applications", headers=headers)
    assert len(apps_res.json()) == 1
