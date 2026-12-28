"""B-04: when an interview ends, the interviewer is asked for feedback without
anyone remembering to. Asked once, reminded once, and never when the answer no
longer matters or the recruiter switched it off."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, update

from tests.test_candidate_journey import INTERVIEW, fake_provider, future_slots, seed
from tests.test_next_steps_api import decide
from recruiter_ai.communication import feedback_tasks
from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent
from recruiter_ai.domain.models.journey import Interview, InterviewFeedbackRequest

# The coming Tuesday: the rules are about working days, and a link expires by the real clock.
_today = datetime.now(UTC).replace(hour=10, minute=0, second=0, microsecond=0)
NOW = _today + timedelta(days=(1 - _today.weekday()) % 7)


async def held(client, session_factory, s, *, ended: datetime, **over) -> str:
    """A confirmed 45 minute interview that ended at `ended`."""
    res = await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1), **over})
    assert res.status_code == 201, res.text
    iid = res.json()["interview"]["id"]
    async with session_factory() as ss:
        await ss.execute(update(Interview).where(Interview.id == UUID(iid)).values(
            status="confirmed", confirmed_start=ended - timedelta(minutes=45), confirmed_via="recruiter"))
        await ss.commit()
    return iid


async def requests(session_factory) -> list[InterviewFeedbackRequest]:
    async with session_factory() as ss:
        return list((await ss.execute(select(InterviewFeedbackRequest).order_by(InterviewFeedbackRequest.created_at))).scalars())


@pytest.fixture
def sweep(session_factory, settings):
    async def run(now=NOW, side_effect=None):
        provider = fake_provider(side_effect)
        await feedback_tasks.run(session_factory, settings, provider=provider, now=now)
        return provider.send_email

    return run


async def test_the_interviewer_is_asked_when_the_interview_ends(client, session_factory, sweep) -> None:
    s = await seed(client, session_factory, "af1")
    await held(client, session_factory, s, ended=NOW + timedelta(minutes=5))
    assert (await sweep()).await_count == 0  # still talking
    sent = await sweep(NOW + timedelta(minutes=6))
    assert sent.await_count == 1
    mail = sent.await_args.kwargs
    assert mail["to_email"] == "dev@example.com" and mail["from_name"] == "af1" and mail["reply_to"] == "r@af1.example.com"
    assert "Asha Testcase" in mail["subject"]
    assert (await sweep(NOW + timedelta(minutes=12))).await_count == 0  # once

    [r] = await requests(session_factory)
    assert r.automatic and r.email_state == "sent"
    token = mail["text"].split("/f/")[1].split()[0]
    view = (await client.get(f"/v1/public/feedback/{token}")).json()
    assert view["status"] == "open" and view["interview_date"] == NOW.date().isoformat()
    listed = (await client.get(f"/v1/applications/{s['app_id']}/feedback-requests")).json()
    assert listed[0]["automatic"] is True


async def test_one_reminder_the_next_working_day_with_the_same_link(client, session_factory, sweep) -> None:
    s = await seed(client, session_factory, "af2")
    friday = NOW + timedelta(days=3)
    await held(client, session_factory, s, ended=friday)
    link = (await sweep(friday)).await_args.kwargs["text"].split("/f/")[1].split()[0]
    assert (await sweep(friday + timedelta(days=2))).await_count == 0  # Sunday
    sent = await sweep(friday + timedelta(days=3, minutes=1))
    assert sent.await_count == 1 and link in sent.await_args.kwargs["text"]  # the first email still works too
    assert (await sweep(friday + timedelta(days=4))).await_count == 0


async def test_no_reminder_once_feedback_is_in(client, session_factory, sweep) -> None:
    s = await seed(client, session_factory, "af3")
    await held(client, session_factory, s, ended=NOW)
    token = (await sweep()).await_args.kwargs["text"].split("/f/")[1].split()[0]
    res = await client.post(f"/v1/public/feedback/{token}", json={"recommendation": "recommend", "strengths": "Clear"})
    assert res.status_code == 201, res.text
    assert (await sweep(NOW + timedelta(days=2))).await_count == 0


@pytest.mark.parametrize("why", ["switched_off", "no_email", "cancelled", "not_progressing", "already_asked", "closed", "long_ago"])
async def test_nobody_is_asked_for_feedback_that_is_not_wanted(client, session_factory, sweep, why) -> None:
    s = await seed(client, session_factory, f"afn{why.replace('_', '')}")
    over = {"switched_off": {"auto_feedback_request": False}, "no_email": {"interviewer_email": None}}.get(why, {})
    iid = await held(client, session_factory, s, ended=NOW - (timedelta(days=9) if why == "long_ago" else timedelta(0)), **over)
    if why == "cancelled":
        assert (await client.post(f"/v1/interviews/{iid}/cancel", json={"reason": "They were ill"})).status_code == 200
    if why == "not_progressing":
        await decide(client, s["app_id"], "reject")
    if why == "already_asked":
        res = await client.post(f"/v1/applications/{s['app_id']}/feedback-requests", json={
            "reviewer_name": "Dev", "reviewer_email": "dev@example.com", "interview_id": iid})
        assert res.status_code == 201
    if why == "closed":
        res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/close", json={
            "outcome": "stopped", "reason": "Budget cut", "acknowledge_loose_ends": True})
        assert res.status_code == 200, res.text
    assert (await sweep()).await_count == 0


async def test_it_can_be_switched_off_after_booking(client, session_factory, sweep) -> None:
    s = await seed(client, session_factory, "af4")
    iid = await held(client, session_factory, s, ended=NOW)
    res = await client.put(f"/v1/interviews/{iid}/auto-feedback", json={"enabled": False})
    assert res.status_code == 200 and res.json()["auto_feedback_request"] is False
    assert (await sweep()).await_count == 0


async def test_a_failed_email_is_tried_again_and_an_unsure_one_is_not(client, session_factory, sweep) -> None:
    s = await seed(client, session_factory, "af5")
    await held(client, session_factory, s, ended=NOW)
    assert (await sweep(side_effect=EmailNotSent("down"))).await_count == 1
    assert (await sweep(NOW + timedelta(minutes=10), side_effect=EmailDeliveryUncertain("timeout"))).await_count == 1
    assert (await sweep(NOW + timedelta(minutes=20))).await_count == 0
    [r] = await requests(session_factory)
    assert r.email_state == "uncertain"


async def test_two_workers_ask_once(client, session_factory, settings) -> None:
    s = await seed(client, session_factory, "af6")
    await held(client, session_factory, s, ended=NOW)
    provider = fake_provider()
    await asyncio.gather(*(feedback_tasks.run(session_factory, settings, provider=provider, now=NOW) for _ in range(3)))
    assert provider.send_email.await_count == 1


async def test_cancelling_after_the_fact_withdraws_the_request(client, session_factory, sweep) -> None:
    s = await seed(client, session_factory, "af7")
    iid = await held(client, session_factory, s, ended=NOW)
    await sweep()
    assert (await client.post(f"/v1/interviews/{iid}/cancel", json={"reason": "They didn't come"})).status_code == 200
    assert [r.status for r in await requests(session_factory)] == ["cancelled"]


async def test_the_next_step_says_who_really_has_to_act(client, session_factory, sweep) -> None:
    """"Waiting for Dev" is only true if Dev has been, or will be, asked."""
    async def step(app_id):
        return (await client.get(f"/v1/applications/{app_id}")).json()["next_step"]

    now = datetime.now(UTC)
    s = await seed(client, session_factory, "af8")
    iid = await held(client, session_factory, s, ended=now - timedelta(minutes=1))
    assert (await step(s["app_id"]))["who"] == "interviewer"
    await client.put(f"/v1/interviews/{iid}/auto-feedback", json={"enabled": False})
    asked_of_you = await step(s["app_id"])
    assert (asked_of_you["who"], asked_of_you["kind"]) == ("you", "feedback_ask")
    await client.put(f"/v1/interviews/{iid}/auto-feedback", json={"enabled": True})
    await sweep(now, side_effect=EmailNotSent("down"))
    failed = await step(s["app_id"])
    assert (failed["who"], failed["kind"]) == ("you", "feedback_not_sent")
    await sweep(now)
    assert (await step(s["app_id"]))["who"] == "interviewer"


async def test_the_form_dates_the_interview_where_it_happened(client, session_factory, sweep) -> None:
    s = await seed(client, session_factory, "af8")
    early = NOW.replace(hour=0)  # 04:45 to 05:30 in Kolkata: still the day before in UTC
    await held(client, session_factory, s, ended=early)
    token = (await sweep(early + timedelta(minutes=1))).await_args.kwargs["text"].split("/f/")[1].split()[0]
    assert (await client.get(f"/v1/public/feedback/{token}")).json()["interview_date"] == NOW.date().isoformat()
