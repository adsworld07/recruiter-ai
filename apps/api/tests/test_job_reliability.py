"""T10 (G-09): retries are typed and per delivery, leases are renewed during
long stages, lost retries are recovered, and a throttling storm does not turn
into permanent failures."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
from arq import Retry
from docx import Document
from sqlalchemy import select

from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.user import User
from recruiter_ai.domain.recovery import requeue_stale_queued_jobs
from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
from recruiter_ai.infra.storage import store_file
from recruiter_ai.llm.gateway import TransientProviderError, build_gateway, is_transient_error
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.twin.runtime import MAX_JOB_ATTEMPTS, _keep_lease, process_candidate_job, retry_delay_seconds


def test_errors_are_classified_by_type_not_text() -> None:
    class Http(Exception):
        def __init__(self, code):
            super().__init__("boom")
            self.status_code = code

    chained = RuntimeError("wrapper")
    chained.__cause__ = Http(429)
    assert is_transient_error(TransientProviderError("x", 429))
    assert is_transient_error(httpx.ReadTimeout("slow"))
    assert is_transient_error(asyncio.TimeoutError())
    assert is_transient_error(Http(503)) and is_transient_error(chained)
    assert not is_transient_error(Http(400))
    assert not is_transient_error(Exception("429 Too Many Requests"))  # text alone proves nothing
    assert not is_transient_error(ValueError("timeout setting is invalid"))


def test_backoff_grows_and_is_capped() -> None:
    delays = [retry_delay_seconds(a) for a in range(1, 10)]
    assert 15 <= delays[0] <= 25 and 30 <= delays[1] <= 40
    assert all(d <= 610 for d in delays)


async def _job(session_factory, tmp_path, monkeypatch, label: str) -> CandidateProcessingJob:
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    tag = uuid4().hex[:8]
    async with session_factory() as session:
        org = Organization(id=uuid4(), name=f"t10 {label} {tag}")
        user = User(id=uuid4(), email=f"t10-{tag}@example.com", password_hash="!", name="T10")
        session.add_all([org, user])
        await session.flush()
        goal = HiringGoal(id=uuid4(), organization_id=org.id, created_by=user.id, title="Engineer", description_raw="R.", status="published")
        session.add(goal)
        await session.flush()
        session.add(Role(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, function_label="Software Engineering", function_confidence="known"))
        session.add(Requirement(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, version=1, name="Python",
                                description="Python", importance="must_have", type="skill", source="recruiter", confirmation_state="confirmed"))
        cand = Candidate(id=uuid4(), organization_id=org.id, name="Synthetic", email=None, source="manual")
        session.add(cand)
        await session.flush()
        app = CandidateApplication(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, candidate_id=cand.id, stage="applied", source="manual")
        session.add(app)
        await session.flush()
        doc = Document()
        doc.add_paragraph("Software Engineer, Contoso Data. Built Python services in production for five years.")
        buf = io.BytesIO()
        doc.save(buf)
        sha = hashlib.sha256(buf.getvalue() + tag.encode()).hexdigest()
        key = await store_file(sha, buf.getvalue())
        art = ResumeArtifact(id=uuid4(), organization_id=org.id, candidate_id=cand.id, application_id=app.id, s3_key=key,
                             content_sha256=sha, file_name="cv.docx",
                             mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", parse_status="pending")
        session.add(art)
        await session.flush()
        job = CandidateProcessingJob(id=uuid4(), organization_id=org.id, hiring_goal_id=goal.id, application_id=app.id,
                                     resume_artifact_id=art.id, status="queued", current_stage="received")
        session.add(job)
        await session.commit()
        return job


class Scripted(FakeProvider):
    """Succeeds with neutral outputs; optionally throttles the first N calls."""

    def __init__(self, throttle_first: int = 0) -> None:
        super().__init__("gemini", {})
        self.remaining_throttles = throttle_first

    async def complete_json(self, *, schema_name, **kwargs):
        if self.remaining_throttles > 0:
            self.remaining_throttles -= 1
            raise TransientProviderError("throttled", status_code=429)
        outputs = {
            "JudgeResult": {"judgments": [{"requirement_key": "R1", "state": "supported", "reason": "ok"}],
                            "function_match": "known_match", "function_reason": "x"},
            "ExtractResult": {"spans": [], "candidate_function_source_spans": []},
            "SynthesizeResult": {"decision_type": "needs_investigation", "reason": "x", "next_action": "x"},
            "PlanInvestigationResult": {"investigate": False, "reason": "x"},
            "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "x"},
        }
        return json.dumps(outputs.get(schema_name, {}))


async def test_attempts_count_deliveries_not_stages(settings, session_factory, tmp_path, monkeypatch) -> None:
    job = await _job(session_factory, tmp_path, monkeypatch, "attempts")
    llm = build_gateway(settings, {"gemini": Scripted()})
    await process_candidate_job(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), job.id)
    async with session_factory() as session:
        done = await session.get(CandidateProcessingJob, job.id)
    assert done.status in ("completed", "waiting")
    assert done.attempts == 1  # one delivery, many stages


async def test_throttling_storm_over_100_jobs_has_no_permanent_failures(settings, session_factory, tmp_path, monkeypatch) -> None:
    jobs = [await _job(session_factory, tmp_path, monkeypatch, f"storm{i}") for i in range(100)]
    provider = Scripted(throttle_first=250)  # ~2.5 throttles per job, spread across stages
    llm = build_gateway(settings, {"gemini": provider})
    embeddings = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    pending = [j.id for j in jobs]
    deliveries = 0
    while pending:  # simulate ARQ redelivering each Retry (defer ignored in tests)
        next_round = []
        for job_id in pending:
            deliveries += 1
            try:
                await process_candidate_job(session_factory, llm, embeddings, job_id)
            except Retry:
                next_round.append(job_id)
        pending = next_round
        assert deliveries < 100 * MAX_JOB_ATTEMPTS
    async with session_factory() as session:
        statuses = (await session.execute(
            select(CandidateProcessingJob.status).where(CandidateProcessingJob.id.in_([j.id for j in jobs]))
        )).scalars().all()
    assert provider.remaining_throttles == 0
    assert "failed" not in statuses, statuses
    assert set(statuses) <= {"completed", "waiting"}


async def test_lease_is_renewed_while_a_stage_runs(settings, session_factory, tmp_path, monkeypatch) -> None:
    job = await _job(session_factory, tmp_path, monkeypatch, "lease")
    start = datetime.now(UTC)
    async with session_factory() as session:
        row = await session.get(CandidateProcessingJob, job.id)
        row.status = "running"
        row.lease_expires_at = start + timedelta(seconds=1)
        await session.commit()
    keeper = asyncio.create_task(_keep_lease(session_factory, job.id, every=0.01))
    await asyncio.sleep(0.1)
    keeper.cancel()
    await asyncio.gather(keeper, return_exceptions=True)
    async with session_factory() as session:
        renewed = await session.get(CandidateProcessingJob, job.id)
    assert renewed.lease_expires_at > start + timedelta(seconds=100)


async def test_lost_retry_is_requeued_after_grace(settings, session_factory, tmp_path, monkeypatch) -> None:
    from recruiter_ai.infra.jobs import ENQUEUE_GRACE

    job = await _job(session_factory, tmp_path, monkeypatch, "lostretry")
    due = datetime.now(UTC)
    async with session_factory() as session:
        row = await session.get(CandidateProcessingJob, job.id)
        row.status = "retry_wait"
        row.next_retry_at = due
        await session.commit()
    pool = AsyncMock()
    assert await requeue_stale_queued_jobs(session_factory, pool, reference_time=due + ENQUEUE_GRACE / 2) == []
    assert await requeue_stale_queued_jobs(session_factory, pool, reference_time=due + ENQUEUE_GRACE * 2) == [job.id]
