"""D89: what a recruiter approves is what is sent: from the right sender, once, and never before."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID

import httpx
from pydantic import SecretStr
from sqlalchemy import select

from tests.conftest import register_user
from tests.test_acknowledgement import acks, apply, live_job, switch_on
from tests.test_candidate_journey import INTERVIEW, approve, fake_provider, future_slots, reject, run_send, seed
from tests.test_emails import Page
from tests.test_screening_approval import _approve, _base, _seed
from recruiter_ai.communication import tasks as screening_tasks
from recruiter_ai.communication.email import ResendEmailProvider
from recruiter_ai.communication.layout import PRIVATE_LINK
from recruiter_ai.domain.interviews import CHOSEN_TIME
from recruiter_ai.domain.models.candidate import Candidate
from recruiter_ai.domain.models.journey import CandidateMessage

async def shown(client, msg: dict) -> dict:
    """The approval screen's preview of a saved draft."""
    res = await client.post("/v1/messages/render", json={"kind": msg["kind"], "subject": msg["subject"], "body": msg["body"], "message_id": msg["id"]})
    assert res.status_code == 200, res.text
    return res.json()


def assert_same(preview: dict, sent: dict, *, link: str | None = None, when: str | None = None) -> None:
    """The email that went out is the one that was shown: only the person's own link
    and the time they chose are filled in."""
    def filled(text: str) -> str:
        text = text.replace(PRIVATE_LINK, link or PRIVATE_LINK)
        return text.replace(CHOSEN_TIME, when) if when else text

    assert sent["subject"] == preview["subject"]
    assert sent["text"] == filled(preview["text"])
    assert Page(sent["html"]).words == [filled(w) for w in Page(preview["html"]).words]
    assert PRIVATE_LINK not in sent["html"] and (link is None or link in Page(sent["html"]).links)


async def go(client, session_factory, msg: dict) -> tuple[dict, dict]:
    """Show it, prove nothing leaves before approval, approve, send once."""
    preview = await shown(client, msg)
    early = await run_send(session_factory, msg["id"])
    early.send_email.assert_not_awaited()
    assert (await approve(client, msg)).status_code == 200
    provider = await run_send(session_factory, msg["id"])
    await run_send(session_factory, msg["id"], provider)
    provider.send_email.assert_awaited_once()
    return preview, provider.send_email.await_args.kwargs


def link_in(text: str) -> str:
    [link] = set(re.findall(r"https?://\S*/(?:i/|jobs/\S+invite=)\S+", text))
    return link


async def test_rejection_general_and_role_closed_go_out_as_shown(client, session_factory) -> None:
    s = await seed(client, session_factory, "Same Words")
    general = (await client.post(f"/v1/applications/{s['app_id']}/messages",
                                 json={"subject": "A question", "body": "Hi Asha,\n\nWhen can you <start>?\n\nKind regards,\nRina"})).json()
    preview, sent = await go(client, session_factory, general)
    assert_same(preview, sent)
    assert "When can you &lt;start&gt;?" in sent["html"] and "<h1" not in sent["html"]
    assert (sent["from_name"], sent["reply_to"], sent["to_email"]) == ("Same Words Hiring", "r@samewords.example.com", "asha@example.com")
    assert sent["idempotency_key"] and sent["text"].startswith("Same Words\n\n")

    await reject(client, s["app_id"])
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    edited = (await client.patch(f"/v1/messages/{draft['id']}", json={"subject": draft["subject"], "body": draft["body"] + "\n\nTake care."})).json()
    preview, again = await go(client, session_factory, edited)
    assert_same(preview, again)
    assert "Take care." in again["text"] and "Needs more Go" not in again["html"] and again["idempotency_key"] != sent["idempotency_key"]

    other = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Bala Rao", "email": "bala@example.com"})).json()["application_id"]
    closed = await client.post(f"/v1/hiring-goals/{s['goal_id']}/close", json={
        "outcome": "stopped", "reason": "The budget moved.", "acknowledge_loose_ends": True, "draft_role_closed_emails": True})
    assert closed.status_code == 200, closed.text
    [msg] = [m for m in (await client.get(f"/v1/applications/{other}/messages")).json() if m["kind"] == "role_closed"]
    assert_same(*await go(client, session_factory, msg))


async def test_interview_emails_go_out_as_shown(client, session_factory) -> None:
    s = await seed(client, session_factory, "Same Times")
    made = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()
    msgs = {m["kind"]: m for m in (made["invitation"], *made["followups"])}
    previews = {k: await shown(client, m) for k, m in msgs.items()}
    assert "[the time they choose]" in previews["interview_confirmation"]["text"] and PRIVATE_LINK in previews["interview_confirmation"]["text"]
    items = [{"message_id": m["id"], "recipient_email": m["recipient_email"], "content_hash": m["content_hash"]} for m in msgs.values()]
    assert (await client.post("/v1/messages/approve", json={"items": items})).status_code == 200
    invite = (await run_send(session_factory, msgs["interview_invitation"]["id"])).send_email.await_args.kwargs
    link = link_in(invite["text"])
    assert_same(previews["interview_invitation"], invite, link=link)

    token = link.rsplit("/i/", 1)[1]
    slot = (await client.get(f"/v1/i/{token}")).json()["slots"][0]
    assert (await client.post(f"/v1/i/{token}", json={"slot_start": slot["start"]})).status_code == 200
    sent = (await run_send(session_factory, msgs["interview_confirmation"]["id"])).send_email.await_args.kwargs
    when = re.search(r"^When: (.+)$", sent["text"], re.M)[1]
    assert_same(previews["interview_confirmation"], sent, link=link_in(sent["text"]), when=when)
    assert re.search(r"mso-hide:all;\">" + re.escape(when), sent["html"])  # the inbox line is the time

    async with session_factory() as ss:  # a day before
        reminder = await ss.get(CandidateMessage, UUID(msgs["interview_reminder"]["id"]))
        reminder.send_at = datetime.now(UTC) - timedelta(minutes=1)
        await ss.commit()
    sent = (await run_send(session_factory, msgs["interview_reminder"]["id"])).send_email.await_args.kwargs
    assert_same(previews["interview_reminder"], sent, link=link_in(sent["text"]), when=when)

    cancel = (await client.post(f"/v1/interviews/{made['interview']['id']}/cancel", json={})).json()["cancellation_draft"]
    assert_same(*await go(client, session_factory, cancel))


async def test_acknowledgement_goes_out_as_shown(client, session_factory) -> None:
    s = await seed(client, session_factory, "Same Hello")
    slug = await live_job(session_factory, s)
    saved = (await switch_on(client, s)).json()
    preview = (await client.post("/v1/messages/render", json={
        "kind": "acknowledgement", "subject": saved["subject"], "body": saved["body"].replace("[first name]", "Meera")})).json()
    assert (await apply(client, slug)).status_code == 201
    [msg] = await acks(session_factory)
    assert_same(preview, (await run_send(session_factory, str(msg.id))).send_email.await_args.kwargs)


async def test_screening_questions_go_out_as_shown(client, session_factory, settings) -> None:
    s = await _seed(client, session_factory, org="Same Ask")
    [item] = (await client.get(_base(s))).json()
    provider = ResendEmailProvider(settings.model_copy(update={"resend_api_key": SecretStr("test-key")}))
    post = AsyncMock(return_value=httpx.Response(200, json={"id": "e1"}))
    real = httpx.AsyncClient.post

    async def only_the_provider(self, url, **kw):  # the test's own client is httpx too
        return await (post(url, **kw) if str(url).startswith("https://api.resend.com") else real(self, url, **kw))

    with patch.object(screening_tasks, "ResendEmailProvider", return_value=provider), patch.object(httpx.AsyncClient, "post", only_the_provider):
        await screening_tasks.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        post.assert_not_awaited()  # not approved yet
        assert (await _approve(client, s)).status_code == 200
        await screening_tasks.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        await screening_tasks.send_screening_email({"session_factory": session_factory}, s["comm_id"])
    post.assert_awaited_once()
    sent, headers = post.await_args.kwargs["json"], post.await_args.kwargs["headers"]
    link = f"{settings.app_url.rstrip('/')}/s/{s['token']}"
    assert sent["subject"] == item["email_subject"] and link in sent["text"]
    assert Page(sent["html"]).words == [w.replace(PRIVATE_LINK, link) for w in Page(item["email_html"]).words]
    assert sent["from"].startswith('"Same Ask Hiring" <') and sent["to"] == ["asha.testcase@example.com"]
    assert sent["reply_to"] and headers["Idempotency-Key"]


async def test_the_clients_email_is_the_one_previewed(client, session_factory) -> None:
    s = await seed(client, session_factory, "Same List")
    await client.post(f"/v1/applications/{s['app_id']}/decisions", json={"action": "advance", "reason": "Strong."})
    ask = {"name": "Mina Farouk", "email": "mina@example.com"}
    base = f"/v1/hiring-goals/{s['goal_id']}/reviews"
    preview = (await client.post(f"{base}/preview", json=ask)).json()["email"]
    with patch("recruiter_ai.http.routes.role_reviews.ResendEmailProvider", return_value=(provider := fake_provider())):
        assert (await client.post(base, json=ask)).status_code == 201
    sent = provider.send_email.await_args.kwargs
    [link] = set(re.findall(r"https?://\S+/r/\S+", sent["text"]))
    assert Page(sent["html"]).words == [w.replace(PRIVATE_LINK, link) for w in Page(preview["html"]).words]
    assert sent["subject"] == preview["subject"] and sent["to_email"] == "mina@example.com"


async def test_the_preview_saves_nothing_sends_nothing_and_stays_in_the_workspace(app, client, session_factory) -> None:
    s = await seed(client, session_factory, "Mine")
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages", json={"subject": "Private", "body": "Hi Asha,\n\nOurs."})).json()
    app.state.arq_pool.enqueue_job.reset_mock()
    ask = {"kind": "general", "subject": "Changed", "body": "Hi Asha,\n\nChanged.", "message_id": draft["id"]}
    out = (await client.post("/v1/messages/render", json=ask)).json()
    assert out["subject"] == "Changed" and out["preview_line"] == "Changed." and "Mine" in out["text"]
    app.state.arq_pool.enqueue_job.assert_not_awaited()
    async with session_factory() as ss:
        [msg] = (await ss.execute(select(CandidateMessage))).scalars().all()
        assert (msg.subject, msg.status) == ("Private", "draft")
        assert (await ss.execute(select(Candidate))).scalar_one().name == "Asha Testcase"
    client.cookies.clear()
    assert (await client.post("/v1/messages/render", json=ask)).status_code == 401
    await register_user(client, email="else@elsewhere.example.com", organization_name="Elsewhere", name="Else")
    assert (await client.post("/v1/messages/render", json=ask)).status_code == 404
