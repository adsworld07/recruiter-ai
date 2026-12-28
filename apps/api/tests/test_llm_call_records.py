"""T14: every model call leaves one metadata row (tokens, latency, outcome,
configured and reported model), attributed to its organization and job, and
never containing prompt text."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from pydantic import BaseModel
from sqlalchemy import select

from recruiter_ai.domain.models.llm_call import LLMCall
from recruiter_ai.llm.calls import set_llm_scope
from recruiter_ai.llm.gateway import ProviderError, ProviderReply, TransientProviderError, build_gateway
from recruiter_ai.llm.prompt_version import PROMPT_VERSION
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage, LLMTask

SECRET_PROMPT = "Candidate resume: Asha Testcase, asha@example.com"


class _Out(BaseModel):
    ok: bool


class Replying(FakeProvider):
    def __init__(self, reply):
        super().__init__("gemini", {})
        self._reply = reply

    async def complete_json(self, **kwargs):
        if isinstance(self._reply, Exception):
            raise self._reply
        if self._reply == "slow":
            await asyncio.sleep(5)
        return self._reply


async def _call(settings, session_factory, reply, timeout=None):
    gateway = build_gateway(settings, {"gemini": Replying(reply)}, session_factory=session_factory)
    if timeout:
        gateway.call_timeout_seconds = timeout
    return await gateway.complete_structured(
        task=LLMTask.JUDGE,
        messages=[EnvelopeMessage(trust=ContentTrust.UNTRUSTED_CANDIDATE, text=SECRET_PROMPT)],
        response_model=_Out,
    )


async def _rows(session_factory, job_id):
    async with session_factory() as session:
        return list((await session.execute(select(LLMCall).where(LLMCall.processing_job_id == job_id))).scalars().all())


async def test_successful_call_records_usage_and_attribution(settings, session_factory) -> None:
    org, app_id, run, job = uuid4(), uuid4(), uuid4(), uuid4()
    set_llm_scope(organization_id=org, application_id=app_id, twin_run_id=run, processing_job_id=job)
    reply = ProviderReply(text='{"ok": true}', input_tokens=1200, output_tokens=80, model_reported="gemini-x-001")
    result = await _call(settings, session_factory, reply)
    assert result.usage.input_tokens == 1200 and result.usage.output_tokens == 80

    [row] = await _rows(session_factory, job)
    assert (row.organization_id, row.application_id, row.twin_run_id) == (org, app_id, run)
    assert row.status == "ok" and row.error_type is None
    assert (row.input_tokens, row.output_tokens) == (1200, 80)
    assert row.model == result.trace.model and row.model_reported == "gemini-x-001"
    assert row.task == "judge" and row.output_schema == "_Out"
    assert row.prompt_version == PROMPT_VERSION and len(row.input_hash) == 64
    assert row.latency_ms >= 0
    # Metadata only: nothing from the prompt is stored.
    assert not any(SECRET_PROMPT[:20] in str(v) for v in row.__dict__.values())


@pytest.mark.parametrize(
    "reply,status,error",
    [
        ('{"nope": 1}', "invalid_output", ProviderError),
        (ProviderError("bad key"), "provider_error", ProviderError),
        ("slow", "timeout", TransientProviderError),
    ],
)
async def test_failed_calls_are_recorded_too(settings, session_factory, reply, status, error) -> None:
    job = uuid4()
    set_llm_scope(organization_id=uuid4(), processing_job_id=job)
    with pytest.raises(error):
        await _call(settings, session_factory, reply, timeout=0.05)
    rows = await _rows(session_factory, job)
    # A malformed reply is asked for once more (F14); each ask is a call, and paid for.
    assert len(rows) == (2 if status == "invalid_output" else 1)
    for row in rows:
        assert row.status == status and row.error_type


async def test_plain_text_providers_record_without_tokens(settings, session_factory) -> None:
    job = uuid4()
    set_llm_scope(processing_job_id=job)
    await _call(settings, session_factory, '{"ok": true}')
    [row] = await _rows(session_factory, job)
    assert row.input_tokens is None and row.model_reported is None


async def test_recording_failure_never_breaks_the_call(settings) -> None:
    class Broken:
        def __call__(self):
            raise RuntimeError("database down")

    result = await _call(settings, Broken(), '{"ok": true}')
    assert result.output.ok is True


async def test_no_recorder_records_nothing(settings) -> None:
    gateway = build_gateway(settings, {"gemini": Replying('{"ok": true}')})
    assert gateway.recorder is None
