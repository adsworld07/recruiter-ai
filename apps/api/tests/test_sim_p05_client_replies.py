"""Recruiter simulation, problem 5: what the client answers reaches the recruiter first,
changes what is next, and can be replied to. It never decides anything."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from sqlalchemy import select, update

from tests.conftest import register_user
from tests.test_candidate_journey import fake_provider, seed
from tests.test_next_steps_api import twin_says
from tests.test_role_review import advance, share
from recruiter_ai.communication import notifications
from recruiter_ai.communication.email import EmailNotSent
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.journey import RoleReviewResponse


@pytest.fixture
def mail(monkeypatch):
    provider = fake_provider()
    monkeypatch.setattr("recruiter_ai.http.routes.role_reviews.ResendEmailProvider", lambda _s: provider)
    return provider


async def says(client, token: str, app_id: str, verdict: str, note: str = "") -> None:
    res = await client.post(f"/v1/public/reviews/{token}/responses", json={"application_id": app_id, "verdict": verdict, "note": note})
    assert res.status_code == 200, res.text


async def step(client, app_id: str) -> dict:
    return (await client.get(f"/v1/applications/{app_id}")).json()["next_step"]


async def replies(client, app_id: str) -> list[dict]:
    res = await client.get(f"/v1/applications/{app_id}/client-replies")
    assert res.status_code == 200, res.text
    return res.json()


async def test_a_no_asks_the_recruiter_to_decide_and_rejects_nobody(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "cr1")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    await says(client, token, s["app_id"], "no", "Not enough depth in payments.")
    now = await step(client, s["app_id"])
    assert (now["who"], now["kind"], now["action"]) == ("you", "client_no", "Decide")
    assert "Priya said no" in now["label"] and "depth in payments" in now["label"]
    app = (await client.get(f"/v1/applications/{s['app_id']}")).json()
    assert app["recruiter_decision"]["action"] == "advance" and now["phase"] == "shortlisted"
    # The recruiter may go ahead anyway, and then the No stops asking.
    [r] = await replies(client, s["app_id"])
    assert (await client.post(f"/v1/role-review-responses/{r['id']}/keep")).status_code == 200
    assert (await step(client, s["app_id"]))["kind"] == "schedule"
    # Changing their mind raises it again.
    await says(client, token, s["app_id"], "no", "Still no.")
    assert (await step(client, s["app_id"]))["kind"] == "client_no"
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/decisions", json={
        "application_ids": [s["app_id"]], "action": "hold", "reason": "The client said no"})
    assert res.status_code in (200, 201)
    assert (await step(client, s["app_id"]))["kind"] == "on_hold"


async def test_a_yes_is_announced(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "cr2")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    await says(client, token, s["app_id"], "yes")
    now = await step(client, s["app_id"])
    assert now["kind"] == "schedule" and now["label"].startswith("Priya said yes.") and now["client_replied"] is True


async def test_client_replies_come_before_older_work(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "cr3")
    old = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Old", "email": "old@example.com"})).json()["application_id"]
    await twin_says(session_factory, s, old, "1")
    async with session_factory() as ss:
        await ss.execute(update(Decision).where(Decision.application_id == UUID(old)).values(created_at=datetime.now(UTC) - timedelta(days=9)))
        await ss.execute(update(CandidateApplication).where(CandidateApplication.id == UUID(old)).values(created_at=datetime.now(UTC) - timedelta(days=9)))
        await ss.commit()
    await advance(client, s)
    token, _ = await share(client, s, mail)
    for verdict, note in (("question", "Can they start in March?"), ("no", "Too junior"), ("yes", "")):
        await says(client, token, s["app_id"], verdict, note)
        people = (await client.get("/v1/next-steps")).json()["people"]
        assert [p["application_id"] for p in people][:2] == [s["app_id"], old], verdict


async def test_a_question_is_answered_from_recruiter_ai(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "cr4")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    await says(client, token, s["app_id"], "question", "Can they start in March?")
    assert "Can they start in March?" in (await step(client, s["app_id"]))["label"]
    [r] = await replies(client, s["app_id"])
    assert r == {**r, "from": "Priya", "verdict": "question", "note": "Can they start in March?", "reply": None}
    url = f"/v1/role-review-responses/{r['id']}/reply"
    assert (await client.post(url, json={"text": "   "})).status_code == 422

    mail.send_email = AsyncMock(side_effect=EmailNotSent("down"))
    sent = (await client.post(url, json={"text": "Yes, from 2 March."})).json()
    assert sent["reply_state"] == "failed"  # never reported as sent
    assert (await step(client, s["app_id"]))["label"] == "Priya asked: “Can they start in March?”"
    assert (await step(client, s["app_id"]))["kind"] == "reviewer_question"

    mail.send_email = AsyncMock(return_value={"id": "x"})
    sent = (await client.post(url, json={"text": "Yes, from 2 March."})).json()
    assert sent["reply_state"] == "sent" and sent["reply"] == "Yes, from 2 March."
    told = mail.send_email.await_args.kwargs
    assert told["to_email"] == "priya@example.com" and "Yes, from 2 March." in told["text"] and "Can they start in March?" in told["text"]
    assert (await step(client, s["app_id"]))["kind"] == "schedule"
    [p] = (await client.get(f"/v1/public/reviews/{token}")).json()["people"]
    assert p["answer"]["reply"] == "Yes, from 2 March."
    # A new question starts again, with no answer yet.
    await says(client, token, s["app_id"], "question", "And relocation?")
    [r] = await replies(client, s["app_id"])
    assert r["reply"] is None and (await step(client, s["app_id"]))["kind"] == "reviewer_question"


async def test_the_digest_says_the_client_answered(client, session_factory, settings, mail) -> None:
    s = await seed(client, session_factory, "cr5")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    await says(client, token, s["app_id"], "yes")
    provider = fake_provider()
    await notifications.run(session_factory, settings, provider=provider, now=datetime.now(UTC) + timedelta(minutes=1))
    assert "1 answer from a hiring manager" in provider.send_email.await_args.kwargs["text"]


async def test_only_this_workspace_sees_and_answers(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "cr6")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    await says(client, token, s["app_id"], "question", "Why the gap?")
    [r] = await replies(client, s["app_id"])
    await register_user(client, email="o@cr6o.example.com", organization_name="cr6o")
    assert (await client.get(f"/v1/applications/{s['app_id']}/client-replies")).status_code == 404
    assert (await client.post(f"/v1/role-review-responses/{r['id']}/reply", json={"text": "x"})).status_code == 404
    assert (await client.post(f"/v1/role-review-responses/{r['id']}/keep")).status_code == 404


async def test_the_reply_is_exported_and_erased(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "cr7")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    await says(client, token, s["app_id"], "question", "Why did they leave?")
    [r] = await replies(client, s["app_id"])
    await client.post(f"/v1/role-review-responses/{r['id']}/reply", json={"text": "Asha moved city."})
    async with session_factory() as ss:
        cid = (await ss.get(CandidateApplication, UUID(s["app_id"]))).candidate_id
    assert "Asha moved city." in str((await client.get(f"/v1/candidates/{cid}/export")).json())
    assert (await client.post(f"/v1/candidates/{cid}/erase", json={"confirm": True})).status_code == 200
    async with session_factory() as ss:
        assert not (await ss.execute(select(RoleReviewResponse.reply))).scalar_one()
