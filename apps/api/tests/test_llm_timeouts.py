"""G-35: model calls have a hard timeout; a busy provider is a 503, not a 500."""

from __future__ import annotations

import asyncio

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from recruiter_ai.llm.gateway import ProviderError, TransientProviderError, build_gateway, is_transient_error
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage, LLMTask


class _Out(BaseModel):
    ok: bool


class Slow(FakeProvider):
    async def complete_json(self, **kwargs):
        await asyncio.sleep(5)
        return '{"ok": true}'


async def test_slow_provider_times_out_as_transient(settings) -> None:
    gateway = build_gateway(settings, {"gemini": Slow("gemini", {})})
    gateway.call_timeout_seconds = 0.05
    with pytest.raises(TransientProviderError) as exc:
        await gateway.complete_structured(
            task=LLMTask.SYNTHESIZE,
            messages=[EnvelopeMessage(trust=ContentTrust.SYSTEM, text="s")],
            response_model=_Out,
        )
    assert is_transient_error(exc.value)  # so the job runner retries with backoff


def test_timeout_comes_from_settings(settings) -> None:
    assert build_gateway(settings).call_timeout_seconds == settings.llm_call_timeout_seconds


async def test_busy_provider_is_a_503_with_a_clear_message(app) -> None:
    async def busy():
        raise TransientProviderError("gemini did not respond within 90 s", status_code=None)

    app.add_api_route("/__busy", busy, methods=["GET"])
    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test") as ac:
        res = await ac.get("/__busy")
    assert res.status_code == 503
    assert res.headers["Retry-After"] == "30"
    body = res.json()["error"]
    assert body["code"] == "ai_temporarily_unavailable" and "try again" in body["message"]
    assert "gemini" not in res.text and "traceback" not in res.text.lower()


async def test_failed_provider_is_a_502_that_says_so_without_the_details(app) -> None:
    """A rejected key or request: not "try again in a moment", and not a blank internal error."""

    async def rejected():
        raise ProviderError("Gemini response failed: 400 API key not valid")

    app.add_api_route("/__rejected", rejected, methods=["GET"])
    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test") as ac:
        res = await ac.get("/__rejected")
    assert res.status_code == 502
    body = res.json()["error"]
    assert body["code"] == "ai_request_failed" and "AI service" in body["message"]
    assert body["correlation_id"] == res.headers["X-Correlation-ID"]
    assert "key" not in res.text  # the provider's words stay in the server log (G-06)
