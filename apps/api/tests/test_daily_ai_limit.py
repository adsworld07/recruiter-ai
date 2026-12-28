"""A workspace's daily AI limit protects every other workspace's share of the
provider quota and bounds spend. Reaching it never judges anyone on less
evidence and never rejects anyone: candidate reading waits for the reset, and
recruiter actions get a clear 429."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy import func, select

from recruiter_ai.domain.models.llm_call import LLMCall
from recruiter_ai.llm.calls import next_utc_midnight, set_llm_scope
from recruiter_ai.llm.gateway import DailyLimitReached, build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage, LLMTask

REPO_ROOT = Path(__file__).resolve().parents[3]


class _Out(BaseModel):
    ok: bool


class Counting(FakeProvider):
    def __init__(self) -> None:
        super().__init__("gemini", {})
        self.calls = 0

    async def complete_json(self, **kwargs):
        self.calls += 1
        return '{"ok": true}'


async def _call(gateway):
    return await gateway.complete_structured(
        task=LLMTask.JUDGE,
        messages=[EnvelopeMessage(trust=ContentTrust.UNTRUSTED_CANDIDATE, text="x")],
        response_model=_Out,
    )


def _gateway(settings, session_factory, provider, limit):
    gateway = build_gateway(settings, {"gemini": provider}, session_factory=session_factory)
    gateway.daily_limit = limit
    return gateway


def test_default_limit_is_set_and_wired(settings, session_factory) -> None:
    assert settings.llm_daily_calls_per_organization >= 1
    gateway = build_gateway(settings, {"gemini": Counting()}, session_factory=session_factory)
    assert gateway.daily_limit == settings.llm_daily_calls_per_organization


async def test_limit_stops_calls_before_the_provider_and_only_for_that_workspace(settings, session_factory) -> None:
    provider = Counting()
    gateway = _gateway(settings, session_factory, provider, limit=3)
    org = uuid4()
    set_llm_scope(organization_id=org)
    for _ in range(3):
        await _call(gateway)
    with pytest.raises(DailyLimitReached) as exc:
        await _call(gateway)
    assert provider.calls == 3  # the refused call never reached the provider
    assert exc.value.resets_at == next_utc_midnight(datetime.now(UTC))
    async with session_factory() as session:
        recorded = (await session.execute(select(func.count(LLMCall.id)).where(LLMCall.organization_id == org))).scalar()
    assert recorded == 3  # a refusal is not a model call

    set_llm_scope(organization_id=uuid4())  # another workspace is unaffected
    await _call(gateway)
    assert provider.calls == 4


async def test_yesterdays_calls_do_not_count(settings, session_factory) -> None:
    org = uuid4()
    async with session_factory() as session:
        for _ in range(5):
            session.add(LLMCall(
                organization_id=org, created_at=datetime.now(UTC) - timedelta(days=1, minutes=1),
                task="judge", output_schema="_Out", input_hash="0" * 64, prompt_version="p",
                provider="gemini", model="m", model_config_version="v", status="ok", latency_ms=1,
            ))
        await session.commit()
    set_llm_scope(organization_id=org)
    await _call(_gateway(settings, session_factory, Counting(), limit=2))


async def test_failed_attempts_count_toward_the_limit(settings, session_factory) -> None:
    class Failing(Counting):
        async def complete_json(self, **kwargs):
            self.calls += 1
            raise RuntimeError("provider said no")

    provider = Failing()
    gateway = _gateway(settings, session_factory, provider, limit=2)
    set_llm_scope(organization_id=uuid4())
    for _ in range(2):
        with pytest.raises(RuntimeError):
            await _call(gateway)
    with pytest.raises(DailyLimitReached):
        await _call(gateway)
    assert provider.calls == 2


async def test_calls_without_a_workspace_are_not_limited(settings, session_factory) -> None:
    provider = Counting()
    gateway = _gateway(settings, session_factory, provider, limit=1)
    set_llm_scope(organization_id=None)
    for _ in range(3):
        await _call(gateway)
    assert provider.calls == 3


async def test_a_ledger_read_failure_does_not_stop_work(settings) -> None:
    class Broken:
        def __call__(self):
            raise RuntimeError("database down")

    gateway = _gateway(settings, Broken(), Counting(), limit=1)
    set_llm_scope(organization_id=uuid4())
    assert (await _call(gateway)).output.ok is True


async def test_http_callers_get_a_clear_429() -> None:
    from recruiter_ai.http.errors import register_error_handlers

    app = FastAPI()
    register_error_handlers(app)
    resets = datetime.now(UTC) + timedelta(hours=2)

    @app.get("/boom")
    async def boom():
        raise DailyLimitReached(3000, resets)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        res = await client.get("/boom")
    assert res.status_code == 429
    body = res.json()["error"]
    assert body["code"] == "daily_ai_limit_reached"
    assert "read automatically" in body["message"]
    assert 6000 < int(res.headers["Retry-After"]) <= 7200


# ------------------------------------------------------------------ candidate jobs


async def test_a_candidate_job_waits_for_the_reset_then_completes(settings, session_factory, tmp_path, monkeypatch) -> None:
    from recruiter_ai.domain.enums import ProcessingJobStatus
    from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
    from recruiter_ai.domain.recovery import requeue_stale_queued_jobs
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.infra.jobs import ENQUEUE_GRACE
    from recruiter_ai.twin.runtime import process_candidate_job

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from evals.twinlab.run import load_cases, run_case

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))

    class Scripted(FakeProvider):
        async def complete_json(self, *, schema_name, **kwargs):
            outputs = {
                "ExtractResult": {"spans": [], "candidate_name": None, "candidate_function_source_spans": []},
                "JudgeResult": {"judgments": [], "function_match": "unknown", "function_reason": "x"},
                "SynthesizeResult": {"decision_type": "promising", "reason": "x", "next_action": "x"},
                "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "x"},
            }
            return json.dumps(outputs.get(schema_name, {}))

    gateway = _gateway(settings, session_factory, Scripted("gemini", {}), limit=1)
    embeddings = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    case = load_cases(REPO_ROOT / "evals" / "cases" / "j0")["be-01-positive"]

    record = await run_case(session_factory, gateway, embeddings, case, 1)
    assert record["error"] is None
    assert record["job_status"] == ProcessingJobStatus.RETRY_WAIT.value
    assert record["lane"] is None  # nothing decided on partial evidence

    async with session_factory() as session:
        job = (await session.execute(
            select(CandidateProcessingJob).order_by(CandidateProcessingJob.created_at.desc()).limit(1)
        )).scalar_one()
        app = await session.get(CandidateApplication, job.application_id)
        assert job.attempts == 0  # waiting for the reset does not spend the retry budget
        assert job.last_error_code == "DAILY_AI_LIMIT"
        assert "read automatically" in job.last_error_detail
        assert job.next_retry_at == next_utc_midnight(datetime.now(UTC))
        assert app.current_decision_id is None
        job_id, resets = job.id, job.next_retry_at

    class Pool:
        def __init__(self):
            self.queued = []

        async def enqueue_job(self, name, job_id):
            self.queued.append(job_id)

    pool = Pool()
    await requeue_stale_queued_jobs(session_factory, pool, reference_time=resets - timedelta(minutes=5))
    assert job_id not in pool.queued  # not before the reset
    await requeue_stale_queued_jobs(session_factory, pool, reference_time=resets + ENQUEUE_GRACE + timedelta(seconds=1))
    assert job_id in pool.queued

    gateway.daily_limit = None  # the new day
    await process_candidate_job(session_factory, gateway, embeddings, job_id, arq_pool=None)
    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, job_id)
        app = await session.get(CandidateApplication, job.application_id)
        assert job.status == ProcessingJobStatus.COMPLETED.value
        assert job.last_error_code is None and job.last_error_detail is None
        assert app.current_decision_id is not None


# ------------------------------------------------------------------ recruiter surfaces


class _LimitedGateway:
    """Every model call is refused: the workspace is at its daily limit."""

    async def complete_structured(self, **kwargs):
        raise DailyLimitReached(3000, next_utc_midnight(datetime.now(UTC)))


async def _goal(client, email):
    from tests.conftest import register_user

    await register_user(client, email=email, organization_name="LimitCo")
    return (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})).json()["id"]


async def test_goal_chat_says_the_limit_was_reached_instead_of_asking_to_repeat(app, client) -> None:
    from recruiter_ai.http.deps import get_llm

    goal_id = await _goal(client, "recruiter@limitco.example.com")
    app.dependency_overrides[get_llm] = lambda: _LimitedGateway()
    res = await client.post(f"/v1/hiring-goals/{goal_id}/chat", json={"content": "Senior backend engineer, Python."})
    assert res.status_code == 429
    assert res.json()["error"]["code"] == "daily_ai_limit_reached"


async def test_search_room_chat_names_the_limit(app, client, session_factory) -> None:
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.http.deps import get_llm

    goal_id = await _goal(client, "recruiter2@limitco.example.com")
    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        cand = Candidate(id=uuid4(), organization_id=goal.organization_id, name="Sam Synthetic", email=None, source="manual")
        session.add(cand)
        await session.flush()
        session.add(CandidateApplication(
            id=uuid4(), organization_id=goal.organization_id, hiring_goal_id=goal.id,
            candidate_id=cand.id, stage="applied", source="manual",
        ))
        await session.commit()
    app.dependency_overrides[get_llm] = lambda: _LimitedGateway()
    res = await client.post(
        # "Who is strongest?" is answered from the record without the model, so
        # ask something that needs the model to reach the limit.
        f"/v1/hiring-goals/{goal_id}/search-room/twin/chat/stream", json={"content": "Tell me about Sam Synthetic"}
    )
    assert res.status_code == 200
    assert "today's AI limit" in res.text, res.text[-800:]
    assert "try again" not in res.text.lower()


async def test_search_room_classifier_does_not_hide_the_limit() -> None:
    from recruiter_ai.twin.search_room.classifier import classify_query

    with pytest.raises(DailyLimitReached):
        await classify_query("Tell me about Priya Sampleton", _LimitedGateway())


def test_source_labels_never_read_none() -> None:
    from recruiter_ai.twin.search_room.engine import _who

    assert _who(None) == "Unnamed candidate" and _who("  ") == "Unnamed candidate"
    assert _who("Maya Synthetic") == "Maya Synthetic"
