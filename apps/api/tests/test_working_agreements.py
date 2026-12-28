"""B-15: routine internal work the Twin does unasked, each with a switch, each
leaving a line. Nothing here can reach a candidate."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from tests.test_candidate_journey import fake_provider, seed
from tests.test_interview_set import book
from tests.test_interviewer_link import confirm
from tests.test_next_steps_api import decide
from recruiter_ai.communication import feedback_tasks
from recruiter_ai.domain.models.journey import CandidateMessage, Interview

URL = "/v1/settings/working-agreements"


async def end_interview(session_factory) -> None:
    async with session_factory() as ss:
        await ss.execute(update(Interview).values(confirmed_start=datetime.now(UTC) - timedelta(hours=1)))
        await ss.commit()


async def test_the_switches_read_as_sentences(client, session_factory) -> None:
    await seed(client, session_factory, "wa1")
    rows = (await client.get(URL)).json()
    assert {r["key"]: r["on"] for r in rows} == {
        "ask_feedback": True, "nudge_feedback": True, "rejection_drafts_on_close": False, "warn_no_strong_match": True}
    assert all(r["sentence"].endswith(".") for r in rows)
    rows = (await client.put(URL, json={"rejection_drafts_on_close": True})).json()
    assert next(r for r in rows if r["key"] == "rejection_drafts_on_close")["on"] is True
    assert next(r for r in rows if r["key"] == "ask_feedback")["on"] is True
    assert (await client.put(URL, json={"email_every_candidate": True})).status_code == 422


async def test_feedback_is_asked_for_only_while_that_is_agreed(client, session_factory, settings) -> None:
    s = await seed(client, session_factory, "wa2")
    await confirm(client, session_factory, await book(client, s))
    await end_interview(session_factory)
    await client.put(URL, json={"ask_feedback": False})
    provider = fake_provider()
    await feedback_tasks.run(session_factory, settings, provider=provider)
    assert provider.send_email.await_count == 0
    await client.put(URL, json={"ask_feedback": True, "nudge_feedback": False})
    await feedback_tasks.run(session_factory, settings, provider=provider)
    first = provider.send_email.await_count
    assert first >= 1
    done = (await client.get("/v1/done-by-twin")).json()
    assert done[0]["candidate_name"] == "Asha Testcase" and "asked for feedback" in done[0]["text"]
    await feedback_tasks.run(session_factory, settings, provider=provider, now=datetime.now(UTC) + timedelta(days=4))
    assert provider.send_email.await_count == first
    await client.put(URL, json={"nudge_feedback": True})
    await feedback_tasks.run(session_factory, settings, provider=provider, now=datetime.now(UTC) + timedelta(days=4))
    assert provider.send_email.await_count == 2 * first
    assert any("reminded" in d["text"] for d in (await client.get("/v1/done-by-twin")).json())


async def test_closing_prepares_the_emails_and_sends_none(client, session_factory, app) -> None:
    s = await seed(client, session_factory, "wa3")
    await client.put(URL, json={"rejection_drafts_on_close": True})
    await decide(client, s["app_id"], "reject")
    app.state.arq_pool.enqueue_job.reset_mock()
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/close", json={"outcome": "stopped", "reason": "Budget", "acknowledge_loose_ends": True})
    assert res.status_code == 200, res.text
    async with session_factory() as ss:
        [m] = (await ss.execute(select(CandidateMessage))).scalars()
        assert m.kind == "rejection" and m.status == "draft" and m.approved_by_user_id is None
    assert app.state.arq_pool.enqueue_job.await_count == 0
    assert "rejection" in (await client.get("/v1/done-by-twin")).json()[0]["text"].lower()
