"""B-11: one link for the interviewer. Before the interview it says when, where
and what to ask; afterwards the same link is the feedback form."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, update

from tests.test_candidate_journey import fake_provider, seed
from tests.test_interview_set import PANEL, book
from recruiter_ai.communication import feedback_tasks, message_tasks
from recruiter_ai.domain.models.evidence import RequirementJudgment
from recruiter_ai.domain.models.hiring import Requirement
from recruiter_ai.domain.models.journey import Interview, InterviewFeedbackRequest
from recruiter_ai.domain.models.twin_run import TwinRun


async def confirm(client, session_factory, created) -> dict[str, dict]:
    """Confirm the first time and return the emails the booking sent, by address."""
    iid = created["interview"]["id"]
    res = await client.post(f"/v1/interviews/{iid}/confirm", json={"slot_start": created["interview"]["slots"][0]["start"]})
    assert res.status_code == 200, res.text
    provider = fake_provider()
    ctx = {"session_factory": session_factory, "email_provider": provider}
    await asyncio.gather(*(message_tasks.notify_interview_confirmed(ctx, UUID(iid)) for _ in range(2)))
    return {c.kwargs["to_email"]: c.kwargs for c in provider.send_email.await_args_list}


def token_of(mail) -> str:
    return mail["text"].split("/f/")[1].split()[0]


async def judged(session_factory, s, state: str) -> None:
    async with session_factory() as ss:
        req = (await ss.execute(select(Requirement).where(Requirement.hiring_goal_id == UUID(s["goal_id"])))).scalars().first()
        ids = {"organization_id": UUID(s["org_id"]), "application_id": UUID(s["app_id"])}
        run = TwinRun(id=uuid4(), **ids, status="completed", runtime_version="t", model_config_version="t", prompt_version="t", context_snapshot={})
        ss.add(run)
        await ss.flush()
        ss.add(RequirementJudgment(id=uuid4(), **ids, requirement_id=req.id, twin_run_id=run.id, state=state, evidence_ids=[], reason="r", unknowns=[], contradictions=[]))
        await ss.commit()


async def test_the_link_prepares_first_and_collects_feedback_after(client, session_factory, settings) -> None:
    s = await seed(client, session_factory, "link1")
    await judged(session_factory, s, "unknown")
    created = await book(client, s)
    mails = await confirm(client, session_factory, created)
    token = token_of(mails["dev@example.com"])
    before = (await client.get(f"/v1/public/feedback/{token}")).json()
    assert before["status"] == "open" and before["stage"] == "before"
    assert before["when"] == created["interview"]["slots"][0]["label"] and before["where"] == "https://meet.example.com/abc"
    [q] = before["questions"]
    assert q["about"] == "Python" and "?" in q["ask"] and "resume" in q["why"].lower()
    assert "asha@example.com" not in str(before)  # a name, never contact details
    early = await client.post(f"/v1/public/feedback/{token}", json={"recommendation": "recommend", "strengths": "x"})
    assert early.status_code == 409

    # Nobody has been asked for anything yet, so nothing is owed.
    step = (await client.get(f"/v1/applications/{s['app_id']}")).json()["next_step"]
    assert step["kind"] == "interview_booked"

    ended = datetime.now(UTC) - timedelta(minutes=1)
    async with session_factory() as ss:
        await ss.execute(update(Interview).values(confirmed_start=ended - timedelta(minutes=45)))
        await ss.commit()
    provider = fake_provider()
    await feedback_tasks.run(session_factory, settings, provider=provider)
    assert provider.send_email.await_count == 1
    assert token_of(provider.send_email.await_args.kwargs) == token  # the same link
    after = (await client.get(f"/v1/public/feedback/{token}")).json()
    assert after["stage"] == "after" and after["requirements"]
    done = await client.post(f"/v1/public/feedback/{token}", json={"recommendation": "recommend", "strengths": "Clear"})
    assert done.status_code == 201, done.text


async def test_what_the_resume_already_shows_is_not_asked_again(client, session_factory) -> None:
    s = await seed(client, session_factory, "link2")
    await judged(session_factory, s, "supported")
    mails = await confirm(client, session_factory, await book(client, s))
    view = (await client.get(f"/v1/public/feedback/{token_of(mails['dev@example.com'])}")).json()
    assert view["questions"] == []


async def test_each_panelist_gets_their_own_link_and_is_asked(client, session_factory, settings) -> None:
    s = await seed(client, session_factory, "link3")
    created = await book(client, s, panel=PANEL)
    mails = await confirm(client, session_factory, created)
    tokens = {token_of(mails["dev@example.com"]), token_of(mails["mina@example.com"])}
    assert len(tokens) == 2
    async with session_factory() as ss:
        await ss.execute(update(Interview).values(confirmed_start=datetime.now(UTC) - timedelta(minutes=46)))
        await ss.commit()
    provider = fake_provider()
    await feedback_tasks.run(session_factory, settings, provider=provider)
    assert {c.kwargs["to_email"] for c in provider.send_email.await_args_list} == {"dev@example.com", "mina@example.com"}
    dev = token_of(mails["dev@example.com"])
    await client.post(f"/v1/public/feedback/{dev}", json={"recommendation": "recommend", "strengths": "Clear"})
    step = (await client.get(f"/v1/applications/{s['app_id']}")).json()["next_step"]
    assert step["kind"] == "feedback_due" and "Mina Panel" in step["label"] and "Dev" not in step["label"]


async def test_asking_by_hand_uses_the_link_they_already_have(client, session_factory, settings) -> None:
    s = await seed(client, session_factory, "link4")
    created = await book(client, s)
    mails = await confirm(client, session_factory, created)
    async with session_factory() as ss:
        await ss.execute(update(Interview).values(confirmed_start=datetime.now(UTC) - timedelta(minutes=46)))
        await ss.commit()
    res = await client.post(f"/v1/applications/{s['app_id']}/feedback-requests", json={
        "reviewer_name": "Dev", "reviewer_email": "dev@example.com", "interview_id": created["interview"]["id"]})
    assert res.status_code == 201, res.text
    assert res.json()["link"].endswith(token_of(mails["dev@example.com"]))
    async with session_factory() as ss:
        assert len((await ss.execute(select(InterviewFeedbackRequest))).scalars().all()) == 1


async def test_cancelling_the_interview_ends_the_link(client, session_factory) -> None:
    s = await seed(client, session_factory, "link5")
    created = await book(client, s)
    mails = await confirm(client, session_factory, created)
    await client.post(f"/v1/interviews/{created['interview']['id']}/cancel", json={})
    assert (await client.get(f"/v1/public/feedback/{token_of(mails['dev@example.com'])}")).json()["status"] == "cancelled"


async def test_sending_the_link_again_before_the_interview_asks_for_nothing(client, session_factory, settings, monkeypatch) -> None:
    """Seen live: "Send again" three days early asked for feedback on an
    interview that hadn't happened, and then nobody was asked when it had."""
    s = await seed(client, session_factory, "link-again")
    created = await book(client, s)
    first = (await confirm(client, session_factory, created))["dev@example.com"]
    again = fake_provider()
    monkeypatch.setattr("recruiter_ai.communication.email.ResendEmailProvider", lambda _settings: again)
    [r] = (await client.get(f"/v1/applications/{s['app_id']}/feedback-requests")).json()
    res = await client.post(f"/v1/feedback-requests/{r['id']}/resend")
    assert res.status_code == 200 and res.json()["asked_at"] is None and res.json()["reminded_at"] is None
    sent = again.send_email.await_args.kwargs
    assert sent["subject"] == first["subject"] and token_of(sent) == token_of(first) and token_of(first) in res.json()["link"]
    assert sent["idempotency_key"] != first["idempotency_key"]  # or the provider drops it as a repeat

    async with session_factory() as ss:
        await ss.execute(update(Interview).values(confirmed_start=datetime.now(UTC) - timedelta(minutes=46)))
        await ss.commit()
    provider = fake_provider()
    await feedback_tasks.run(session_factory, settings, provider=provider)
    assert provider.send_email.await_count == 1
