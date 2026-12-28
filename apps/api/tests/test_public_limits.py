"""F7 (CTO review 2026-12-23): a made-up forwarding header gave every request a
fresh allowance (60 of 60 passed), and fake applications to one public job could
use the AI allowance of every workspace."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select

from tests.safety_support import RESUME_LINES, ScriptedModel, add_person, docx_bytes, gateways, make_reading
from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.models.llm_call import LLMCall
from recruiter_ai.infra import ratelimit
from recruiter_ai.infra.settings import production_config_problems
from recruiter_ai.twin.runtime import process_candidate_job

SECRET = "w" * 40
CADDY_SAW = "198.51.100.9"  # who really connected; Caddy writes this and nothing else


def request(headers: dict[str, str], *, trust: bool = True, secret: str | None = SECRET, peer: str = "172.18.0.5"):
    settings = SimpleNamespace(trust_forwarded_for=trust, proxy_secret=SecretStr(secret) if secret else None)
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=settings)), headers=headers,
                           client=SimpleNamespace(host=peer))


@pytest.mark.parametrize("headers", [
    {"x-forwarded-for": f"203.0.113.1, {CADDY_SAW}"},
    {"x-forwarded-for": CADDY_SAW, "x-real-ip": "203.0.113.1"},
    {"x-forwarded-for": CADDY_SAW, "x-real-ip": "203.0.113.1", "x-recruiter-ai-proxy": "guess"},
    {"x-forwarded-for": CADDY_SAW, "x-real-ip": "203.0.113.1", "x-recruiter-ai-proxy": "$PROXY_SECRET"},
    {"x-forwarded-for": CADDY_SAW, "x-real-ip": "not-an-address", "x-recruiter-ai-proxy": SECRET},
])
def test_a_made_up_address_is_never_used(headers) -> None:
    assert ratelimit.client_ip(request(headers)) == CADDY_SAW


def test_the_websites_word_is_taken_for_who_the_visitor_is() -> None:
    visitor = {"x-forwarded-for": CADDY_SAW, "x-real-ip": "203.0.113.1", "x-recruiter-ai-proxy": SECRET}
    assert ratelimit.client_ip(request(visitor)) == "203.0.113.1"
    # With no secret set there is nothing to prove it with.
    assert ratelimit.client_ip(request({**visitor, "x-recruiter-ai-proxy": ""}, secret=None)) == CADDY_SAW


async def test_made_up_addresses_share_one_allowance(app, monkeypatch) -> None:
    monkeypatch.setattr(app.state.settings, "trust_forwarded_for", True)
    monkeypatch.setattr(ratelimit, "_now", lambda: 1_000_000.0)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        codes = [(await c.post("/v1/public/jobs/none/apply", data={"name": "x", "email": f"a{i}@example.com"},
                               files={"resume": ("a.pdf", b"%PDF-1.4", "application/pdf")},
                               headers={"x-forwarded-for": f"203.0.113.{i}, {CADDY_SAW}"})).status_code for i in range(60)]
    assert codes.count(429) == 60 - ratelimit.APPLY_PER_IP.max_requests, codes


async def test_the_api_says_whether_the_website_vouched_for_a_request(app, monkeypatch) -> None:
    """How a release checks that the website and the API hold the same secret."""
    monkeypatch.setattr(app.state.settings, "proxy_secret", SecretStr(SECRET))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.get("/livez", headers={"x-recruiter-ai-proxy": SECRET})).headers["x-recruiter-ai-via"] == "website"
        assert (await c.get("/livez", headers={"x-recruiter-ai-proxy": "guess"})).headers["x-recruiter-ai-via"] == "direct"


def test_production_refuses_to_trust_forwarded_addresses_without_the_secret() -> None:
    from tests.test_production_guard import _prod

    assert any("PROXY_SECRET" in p for p in production_config_problems(_prod(trust_forwarded_for=True)))
    assert any("PROXY_SECRET" in p for p in production_config_problems(_prod(trust_forwarded_for=True, proxy_secret="short")))
    assert production_config_problems(_prod(trust_forwarded_for=True, proxy_secret=SECRET)) == []


async def test_one_public_job_cannot_use_everyones_ai(settings, session_factory) -> None:
    r = await make_reading(session_factory, source="public_application")
    ids = (r.organization_id, r.user_id, r.goal_id, r.requirement_id)

    async def another(n: int, source: str):
        return await add_person(session_factory, *ids, content=docx_bytes([*RESUME_LINES, f"Ref {n}"]), source=source)

    second, own = await another(1, "public_application"), await another(2, "manual")
    model = ScriptedModel()
    llm, emb = gateways(settings, model, session_factory)
    llm.public_job_daily_limit = 3

    async def read(person) -> CandidateProcessingJob:
        await process_candidate_job(session_factory, llm, emb, person.job_id)
        async with session_factory() as s:
            return await s.get(CandidateProcessingJob, person.job_id)

    assert (await read(r)).status == "retry_wait"  # used the job's three calls
    before = len(model.calls)
    waiting = await read(second)
    assert len(model.calls) == before == 3
    assert waiting.status == "retry_wait" and waiting.last_error_code == "DAILY_AI_LIMIT"
    assert waiting.next_retry_at is not None and waiting.attempts == 0
    assert "applications" in waiting.last_error_detail and "automatically" in waiting.last_error_detail
    # People the recruiter added to the same role are read as usual.
    assert (await read(own)).status == "waiting"
    async with session_factory() as s:
        assert await s.scalar(select(func.count()).select_from(LLMCall)) > 3


def test_the_default_cap_is_a_small_part_of_everyones(settings, session_factory) -> None:
    from recruiter_ai.llm.gateway import build_gateway

    cap = build_gateway(settings, {}, session_factory=session_factory).public_job_daily_limit
    assert cap == settings.llm_daily_calls_per_public_job
    assert 300 <= cap <= settings.llm_daily_calls_per_organization / 2 <= settings.llm_daily_calls_total / 10
