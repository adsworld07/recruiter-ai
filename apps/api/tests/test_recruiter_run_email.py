"""Regression tests for the recruiter run of 23 December 2026: 7 of 17 and 4 of 14
approved emails were "Not sent", because the provider's "too many at once" was
taken as a refusal (findings 98 and 140)."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from recruiter_ai.communication import email as email_mod
from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider

MAIL = dict(to_email="asha@example.com", subject="s", html="<p>h</p>", text="t", idempotency_key="key-1")


@pytest.fixture
def provider(settings):
    return ResendEmailProvider(settings.model_copy(update={"resend_api_key": SecretStr("test")}))


@pytest.fixture
def answers(monkeypatch):
    """The provider's answers in order; records every request and every wait."""
    sent, waits, queue = [], [], []

    async def post(self, url, headers=None, json=None, **_):
        sent.append(headers["Idempotency-Key"])
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setattr(email_mod.asyncio, "sleep", sleep)
    return sent, waits, queue


def busy(retry_after: str | None = "1") -> httpx.Response:
    return httpx.Response(429, headers={"retry-after": retry_after} if retry_after else {}, json={"name": "rate_limit_exceeded"})


async def test_98_too_many_at_once_waits_and_sends_the_same_email(provider, answers) -> None:
    sent, waits, queue = answers
    queue += [busy("2"), busy(None), httpx.Response(200, json={"id": "re_1"})]
    assert await provider.send_email(**MAIL) == "re_1"
    assert sent == ["key-1"] * 3  # one email, however often it is asked for
    assert waits[0] >= 2 and all(0 < w <= 12 for w in waits)


async def test_98_a_provider_that_stays_busy_is_not_sent_in_the_end(provider, answers) -> None:
    sent, waits, queue = answers
    queue += [busy()] * 50
    with pytest.raises(EmailNotSent):
        await provider.send_email(**MAIL)
    assert 4 <= len(sent) <= 10 and sum(waits) <= 60


async def test_98_a_full_daily_quota_is_not_waited_for(provider, answers) -> None:
    sent, waits, queue = answers
    queue += [httpx.Response(429, json={"name": "daily_quota_exceeded"})] * 3
    with pytest.raises(EmailNotSent):
        await provider.send_email(**MAIL)
    assert len(sent) == 1 and not waits


async def test_98_an_unknown_outcome_is_still_never_tried_again(provider, answers) -> None:
    sent, waits, queue = answers
    queue += [busy(), httpx.ReadTimeout("slow"), httpx.Response(200, json={"id": "re_2"})]
    with pytest.raises(EmailDeliveryUncertain):
        await provider.send_email(**MAIL)
    assert len(sent) == 2
