"""F25 (CTO review 2026-12-23): error text can quote what caused it: a model
reply that failed its check, or the values of a failed database write. That
put resume text into the logs and into job records."""

from __future__ import annotations

import io
import logging
import sys

import pytest
from pydantic import BaseModel
from sqlalchemy import select, text

from tests.safety_support import NAME, QUOTE, ScriptedModel, gateways, make_reading
from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.models.twin_run import TwinRun
from recruiter_ai.infra.db import create_engine
from recruiter_ai.infra.logging import configure_logging
from recruiter_ai.llm.gateway import ProviderError, build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage, LLMTask
from recruiter_ai.twin.runtime import process_candidate_job

LOGGERS = ("", "arq", "arq.worker", "uvicorn", "uvicorn.error", "uvicorn.access")


@pytest.fixture
def production_logs(monkeypatch):
    printed = io.StringIO()
    monkeypatch.setattr(sys, "stdout", printed)
    monkeypatch.setattr(sys, "stderr", printed)
    before = {n: (logging.getLogger(n).handlers[:], logging.getLogger(n).propagate, logging.getLogger(n).level) for n in LOGGERS}
    # uvicorn and arq print through handlers of their own before the app starts.
    for n in ("arq", "uvicorn"):
        logging.getLogger(n).addHandler(logging.StreamHandler())
    configure_logging("production")
    yield printed.getvalue
    for n, (handlers, propagate, level) in before.items():
        logger = logging.getLogger(n)
        logger.handlers[:], logger.propagate = handlers, propagate
        logger.setLevel(level)


def _fail() -> None:
    try:
        raise ValueError(f"bad value: {QUOTE}")
    except ValueError as inner:
        raise RuntimeError(f"could not save {NAME}") from inner


@pytest.mark.parametrize("name", ["recruiter_ai.twin.runtime", "uvicorn.error", "arq.worker"])
def test_a_logged_exception_says_what_and_where_but_quotes_nothing(production_logs, name) -> None:
    logger = logging.getLogger(name)
    try:
        _fail()
    except RuntimeError as exc:
        logger.exception("it failed job=%s", "j-1")
        logger.exception("%6.2fs ! %s failed, %s: %s", 1.0, "process_candidate", type(exc).__name__, exc)
    out = production_logs()
    assert QUOTE not in out and NAME not in out, out
    assert "it failed job=j-1" in out and "RuntimeError" in out and "ValueError" in out
    assert "test_logs_hold_no_resume_text.py" in out and "_fail" in out  # still enough to find the fault
    assert out.count("it failed job=j-1") == 1


def test_our_own_plain_errors_still_say_why(production_logs) -> None:
    try:
        raise ProviderError("GEMINI_API_KEY is not configured")
    except ProviderError:
        logging.getLogger("recruiter_ai").exception("provider_failed")
    assert "GEMINI_API_KEY is not configured" in production_logs()


async def test_a_reply_that_fails_its_check_is_not_quoted(settings) -> None:
    class Out(BaseModel):
        count: int

    class Bad(FakeProvider):
        async def complete_json(self, **_):
            return '{"count": "%s"}' % QUOTE

    gateway = build_gateway(settings, {"gemini": Bad("gemini", {})})
    with pytest.raises(ProviderError) as caught:
        await gateway.complete_structured(
            task=LLMTask.JUDGE, messages=[EnvelopeMessage(trust=ContentTrust.SYSTEM, text="x")], response_model=Out)
    exc: BaseException | None = caught.value
    assert "count" in str(exc)  # which field, for whoever investigates
    while exc is not None:
        assert "Built Python" not in str(exc)  # pydantic shortens what it quotes; part of a resume is still resume text
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)


async def test_a_failed_database_write_is_not_quoted(settings) -> None:
    engine = create_engine(settings, null_pool=True)
    with pytest.raises(Exception) as caught:
        async with engine.connect() as c:
            await c.execute(text("insert into no_such_table values (:v)"), {"v": QUOTE})
    await engine.dispose()
    assert QUOTE not in str(caught.value)


@pytest.mark.parametrize("error", [ValueError(f"cannot use {QUOTE}"), TimeoutError(f"slow on {QUOTE}")])
async def test_the_job_and_run_records_do_not_quote_the_resume(settings, session_factory, error) -> None:
    from arq import Retry

    async def fail(task: str) -> None:
        if task == "JudgeResult":
            raise error

    r = await make_reading(session_factory)
    llm, emb = gateways(settings, ScriptedModel(fail))
    try:
        await process_candidate_job(session_factory, llm, emb, r.job_id)
    except Retry:
        pass
    async with session_factory() as s:
        job = await s.get(CandidateProcessingJob, r.job_id)
        run = (await s.execute(select(TwinRun).where(TwinRun.application_id == r.application_id))).scalar_one()
    assert QUOTE not in (job.last_error_detail or "") and QUOTE not in str(run.errors)
    if job.status == "failed":
        assert "ValueError" in str(run.errors)


async def test_the_worker_uses_the_same_logging(monkeypatch) -> None:
    from recruiter_ai import worker

    seen: list[str] = []
    monkeypatch.setattr(worker, "build_embedding_gateway", lambda _settings: None)
    monkeypatch.setattr("recruiter_ai.infra.logging.configure_logging", seen.append)
    ctx: dict = {}
    await worker.startup(ctx)
    await worker.shutdown(ctx)
    assert seen == [worker.get_settings().app_env]
