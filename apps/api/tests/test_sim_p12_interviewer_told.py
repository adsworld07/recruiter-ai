"""Problem 12 (recruiter simulation, 17 Dec 2026): the interviewer heard about every
booking and never that one had moved or been cancelled."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

from tests.test_candidate_journey import INTERVIEW, approve, fake_provider, future_slots, run_send, seed
from tests.test_sim_p02_reschedule import booked, reschedule
from recruiter_ai.communication import message_tasks
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.models.journey import Interview

JOB = "notify_interview_ended"
DEV = INTERVIEW["interviewer_email"]


def queued(app) -> list[str]:
    return [str(c.args[1]) for c in app.state.arq_pool.enqueue_job.await_args_list if c.args[0] == JOB]


async def mails(session_factory, interview_id: str) -> dict[str, dict]:
    provider = fake_provider()
    await message_tasks.notify_interview_ended({"session_factory": session_factory, "email_provider": provider}, UUID(interview_id))
    return {c.kwargs["to_email"]: c.kwargs for c in provider.send_email.await_args_list}


async def test_cancelled_is_said_to_the_interviewer(app, client, session_factory) -> None:
    _, old, _ = await booked(client, session_factory, "p12a")
    assert (await client.post(f"/v1/interviews/{old['id']}/cancel", json={"reason": "Budget gone"})).status_code == 200
    assert queued(app) == [old["id"]]
    sent = await mails(session_factory, old["id"])
    assert set(sent) == {DEV}
    mail = sent[DEV]
    assert mail["subject"].startswith("Interview cancelled: Asha Testcase")
    assert "cancelled" in mail["text"] and old["confirmed_label"].split(" (")[0] in mail["text"]
    assert "Budget gone" not in mail["text"]  # the recruiter's own note
    assert mail["idempotency_key"] == (await mails(session_factory, old["id"]))[DEV]["idempotency_key"]


async def test_moved_is_said_once_the_new_times_are_sent(app, client, session_factory) -> None:
    _, old, _ = await booked(client, session_factory, "p12b")
    new = await reschedule(client, old["id"])
    await approve(client, new["invitation"])
    assert queued(app) == [] and await mails(session_factory, old["id"]) == {}  # it still stands
    redis = AsyncMock()
    await message_tasks.send_candidate_message(
        {"session_factory": session_factory, "email_provider": fake_provider(), "redis": redis}, UUID(new["invitation"]["id"]))
    assert [(c.args[0], str(c.args[1])) for c in redis.enqueue_job.await_args_list] == [(JOB, old["id"])]
    mail = (await mails(session_factory, old["id"]))[DEV]
    assert mail["subject"].startswith("Interview moving: Asha Testcase")
    assert "will not take place" in mail["text"] and "email you" in mail["text"]


async def test_moved_names_the_new_time_when_it_is_known(app, client, session_factory) -> None:
    _, old, _ = await booked(client, session_factory, "p12c")
    new = await reschedule(client, old["id"])
    res = await client.post(f"/v1/interviews/{new['interview']['id']}/confirm", json={"slot_start": new["interview"]["slots"][0]["start"]})
    assert res.status_code == 200
    assert queued(app) == [old["id"]]
    mail = (await mails(session_factory, old["id"]))[DEV]
    assert mail["subject"].startswith("Interview moved: Asha Testcase")
    assert new["interview"]["slots"][0]["label"].split(" (")[0] in mail["text"]


async def test_someone_not_on_the_new_one_is_told_so(app, client, session_factory) -> None:
    _, old, _ = await booked(client, session_factory, "p12d")
    new = await reschedule(client, old["id"], interviewer_name="Ravi", interviewer_email="ravi@example.com")
    await client.post(f"/v1/interviews/{new['interview']['id']}/confirm", json={"slot_start": new["interview"]["slots"][0]["start"]})
    sent = await mails(session_factory, old["id"])
    assert set(sent) == {DEV} and "with Ravi" in sent[DEV]["text"] and "don't need to attend" in sent[DEV]["text"]


async def test_the_candidate_choosing_a_new_time_tells_them_too(app, client, session_factory) -> None:
    """The invitation's delivery was unknown until the candidate answered it."""
    from recruiter_ai.communication.email import EmailDeliveryUncertain

    _, old, _ = await booked(client, session_factory, "p12e")
    new = await reschedule(client, old["id"])
    await approve(client, new["invitation"])
    provider = fake_provider()
    provider.send_email.side_effect = EmailDeliveryUncertain("timeout")
    await run_send(session_factory, new["invitation"]["id"], provider)
    token = cm.derive_interview_token(UUID(new["invitation"]["id"]))
    assert (await client.post(f"/v1/i/{token}", json={"slot_start": new["interview"]["slots"][0]["start"]})).status_code == 200
    assert queued(app) == [old["id"]]


async def test_nobody_is_told_about_a_time_that_was_never_set_or_has_passed(app, client, session_factory) -> None:
    s = await seed(client, session_factory, "p12f")
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(1)})).json()
    await client.post(f"/v1/interviews/{created['interview']['id']}/cancel", json={})
    assert queued(app) == [] and await mails(session_factory, created["interview"]["id"]) == {}
    _, old, _ = await booked(client, session_factory, "p12g")
    async with session_factory() as ss:
        (await ss.get(Interview, UUID(old["id"]))).confirmed_start = datetime.now(UTC) - timedelta(hours=3)
        await ss.commit()
    await client.post(f"/v1/interviews/{old['id']}/cancel", json={})
    assert await mails(session_factory, old["id"]) == {}


def test_the_worker_knows_the_job() -> None:
    from recruiter_ai.worker import WorkerSettings

    assert JOB in {f.__name__ for f in WorkerSettings.functions}
