"""T14 (partial): the Gemini provider never substitutes another model."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from recruiter_ai.llm.gateway import ProviderError, TransientProviderError
from recruiter_ai.llm.providers.gemini import GeminiProvider


class _ClientError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"HTTP {code}")
        self.code = code


def _provider(monkeypatch, outcomes: list):
    calls: list[str] = []

    class Models:
        async def generate_content(self, *, model, **kwargs):
            calls.append(model)
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return SimpleNamespace(text=outcome)

    class Client:
        def __init__(self, api_key):
            self.aio = SimpleNamespace(models=Models())

    import google.genai

    monkeypatch.setattr(google.genai, "Client", Client)
    monkeypatch.setattr("recruiter_ai.llm.providers.gemini.asyncio.sleep", lambda s: _noop())
    settings = SimpleNamespace(gemini_api_key=SecretStr("test-key-not-real"))
    return GeminiProvider(settings), calls


async def _noop():
    return None


async def _call(provider, model):
    return await provider.complete_json(model=model, system="s", messages=[{"role": "user", "content": "x"}], json_schema={}, schema_name="X")


async def test_throttling_never_switches_model(monkeypatch) -> None:
    provider, calls = _provider(monkeypatch, [_ClientError(429), _ClientError(429)])
    with pytest.raises(TransientProviderError):
        await _call(provider, "gemini-3.5-flash")
    assert calls == ["gemini-3.5-flash", "gemini-3.5-flash"]  # same model only


async def test_retry_succeeds_on_the_same_model(monkeypatch) -> None:
    provider, calls = _provider(monkeypatch, [_ClientError(503), '{"ok": true}'])
    reply = await _call(provider, "gemini-3.5-flash-lite")
    assert reply.text == '{"ok": true}'  # T14: the provider also returns usage
    assert calls == ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite"]


async def test_unsupported_model_fails_loudly_instead_of_remapping(monkeypatch) -> None:
    provider, calls = _provider(monkeypatch, [])
    with pytest.raises(ProviderError, match="no longer supported"):
        await _call(provider, "gemini-2.5-flash")
    assert calls == []


async def test_non_transient_error_is_not_retried(monkeypatch) -> None:
    provider, calls = _provider(monkeypatch, [_ClientError(400)])
    with pytest.raises(ProviderError) as exc:
        await _call(provider, "gemini-3.5-flash")
    assert not isinstance(exc.value, TransientProviderError)
    assert calls == ["gemini-3.5-flash"]
