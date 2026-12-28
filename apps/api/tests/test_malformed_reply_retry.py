"""F14 (CTO review 2026-12-23): one malformed AI reply failed a candidate for good."""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import BaseModel
from sqlalchemy import select

from tests.safety_support import ScriptedModel, gateways, make_reading
from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.models.llm_call import LLMCall
from recruiter_ai.llm.calls import set_llm_scope
from recruiter_ai.llm.gateway import DailyLimitReached, ProviderError, ProviderReply, build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage, LLMTask
from recruiter_ai.twin.runtime import process_candidate_job


class Out(BaseModel):
    ok: bool


class Replies(FakeProvider):
    def __init__(self, *replies: str) -> None:
        super().__init__("gemini", {})
        self.replies = list(replies)

    async def complete_json(self, **_):
        return ProviderReply(text=self.replies.pop(0), input_tokens=10, output_tokens=2)


async def ask(settings, session_factory, provider, **limits):
    job = uuid4()
    set_llm_scope(organization_id=uuid4(), application_id=None, twin_run_id=None, processing_job_id=job)
    gateway = build_gateway(settings, {"gemini": provider}, session_factory=session_factory)
    for k, v in limits.items():
        setattr(gateway, k, v)
    try:
        return job, await gateway.complete_structured(
            task=LLMTask.JUDGE, messages=[EnvelopeMessage(trust=ContentTrust.SYSTEM, text="x")], response_model=Out)
    except ProviderError as exc:
        return job, exc


async def statuses(session_factory, job) -> list[str]:
    async with session_factory() as s:
        return list((await s.execute(select(LLMCall.status).where(LLMCall.processing_job_id == job).order_by(
            LLMCall.created_at))).scalars())


async def test_one_malformed_reply_is_asked_again_and_both_are_counted(settings, session_factory) -> None:
    job, res = await ask(settings, session_factory, Replies('{"ok": tru', '{"ok": true}'))
    assert not isinstance(res, Exception) and res.output.ok is True
    assert await statuses(session_factory, job) == ["invalid_output", "ok"]


async def test_two_in_a_row_fail_and_a_third_is_never_asked(settings, session_factory) -> None:
    provider = Replies("no", '{"ok": "perhaps"}', '{"ok": true}')
    job, res = await ask(settings, session_factory, provider)
    assert isinstance(res, ProviderError) and len(provider.replies) == 1
    assert await statuses(session_factory, job) == ["invalid_output", "invalid_output"]


async def test_the_second_ask_respects_the_daily_limit(settings, session_factory) -> None:
    provider = Replies("no", '{"ok": true}')
    _, res = await ask(settings, session_factory, provider, daily_limit=1)
    assert isinstance(res, DailyLimitReached) and len(provider.replies) == 1


async def test_a_candidate_survives_a_malformed_reply_in_every_step(settings, session_factory) -> None:
    class Stumbles(ScriptedModel):
        async def complete_json(self, *, schema_name, **kw):
            first = schema_name not in self.calls
            good = await super().complete_json(schema_name=schema_name, **kw)
            return good[: len(good) // 2] if first else good

    r = await make_reading(session_factory)
    llm, emb = gateways(settings, Stumbles())
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    async with session_factory() as s:
        assert (await s.get(CandidateProcessingJob, r.job_id)).status == "waiting"


@pytest.fixture(autouse=True)
def _no_scope_left_behind():
    yield
    set_llm_scope(organization_id=None, application_id=None, twin_run_id=None, processing_job_id=None)
