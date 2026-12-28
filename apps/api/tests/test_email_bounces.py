"""An email the provider accepted and then couldn't deliver: the provider's
bounce finds the email by the id it gave on sending, and the recruiter sees
that it never arrived, with the address to check. A bounce is never retried."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from tests.test_candidate_journey import approve, fake_provider, reject, run_send, seed
from tests.test_screening_approval import _approved, _base, _comm, provider
from recruiter_ai.communication import tasks as tasks_module
from recruiter_ai.communication.bounces import record_bounce
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.journey import CandidateMessage
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.infra.settings import get_settings

SECRET = "whsec_" + base64.b64encode(b"bounce-test-key").decode()


@pytest.fixture
def signed(monkeypatch):
    # Only the signing secret: bounces don't need an inbound mail domain.
    s = get_settings()
    monkeypatch.setattr(s, "resend_webhook_secret", SecretStr(SECRET))
    monkeypatch.setattr(s, "inbound_domain", None)


async def bounce_hook(client, email_id: str, kind: str = "Permanent"):
    body = json.dumps({"type": "email.bounced", "data": {"email_id": email_id, "bounce": {"type": kind}}}).encode()
    mid, at = "msg_b", str(int(time.time()))
    key = base64.b64decode(SECRET.removeprefix("whsec_"))
    sig = base64.b64encode(hmac.new(key, f"{mid}.{at}.".encode() + body, hashlib.sha256).digest()).decode()
    return await client.post("/v1/webhooks/resend", content=body,
                             headers={"svix-id": mid, "svix-timestamp": at, "svix-signature": f"v1,{sig}"})


async def _sent_rejection(client, session_factory, org: str, provider_id: str) -> tuple[dict, dict]:
    s = await seed(client, session_factory, org)
    await reject(client, s["app_id"])
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    assert (await approve(client, draft)).status_code == 200
    await run_send(session_factory, draft["id"], fake_provider(lambda **_: provider_id))
    return s, draft


async def test_the_provider_id_is_kept_when_an_email_is_sent(client, session_factory) -> None:
    _, draft = await _sent_rejection(client, session_factory, "bn1", "re_kept_1")
    async with session_factory() as ss:
        assert (await ss.get(CandidateMessage, UUID(draft["id"]))).provider_message_id == "re_kept_1"


async def test_a_bounce_says_it_never_arrived_and_is_not_retried(signed, client, session_factory) -> None:
    s, draft = await _sent_rejection(client, session_factory, "bn2", "re_bounce_2")
    assert (await bounce_hook(client, "re_bounce_2")).status_code == 200
    m = (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()[0]
    assert m["delivery_state"] == "bounced" and not m["can_retry"]
    assert m["error_detail"] == "Bounced: the address doesn't accept mail."
    refused = await client.post(f"/v1/messages/{draft['id']}/send")
    assert refused.status_code == 409 and "Check the address" in refused.json()["error"]["message"]
    async with session_factory() as ss:
        events = list((await ss.execute(select(TimelineEvent).where(
            TimelineEvent.application_id == UUID(s["app_id"]), TimelineEvent.title == "Rejection email bounced"))).scalars())
    assert len(events) == 1 and "asha@example.com" in events[0].why and events[0].actor == "system"
    # The provider may report it twice; it is recorded once.
    assert (await bounce_hook(client, "re_bounce_2")).status_code == 200
    async with session_factory() as ss:
        n = len(list((await ss.execute(select(TimelineEvent).where(
            TimelineEvent.application_id == UUID(s["app_id"]), TimelineEvent.title == "Rejection email bounced"))).scalars()))
    assert n == 1


async def test_an_unknown_bounce_changes_nothing(signed, client, session_factory) -> None:
    s, _ = await _sent_rejection(client, session_factory, "bn3", "re_known_3")
    assert (await bounce_hook(client, "re_someone_else")).status_code == 200
    assert (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()[0]["delivery_state"] == "sent"


async def test_an_unsigned_bounce_is_refused(signed, client, session_factory) -> None:
    s, _ = await _sent_rejection(client, session_factory, "bn4", "re_forged_4")
    body = json.dumps({"type": "email.bounced", "data": {"email_id": "re_forged_4"}}).encode()
    res = await client.post("/v1/webhooks/resend", content=body, headers={"svix-id": "x", "svix-timestamp": str(int(time.time())), "svix-signature": "v1,AAAA"})
    assert res.status_code == 401
    assert (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()[0]["delivery_state"] == "sent"


async def test_without_a_signing_secret_the_webhook_is_not_there(client, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "resend_webhook_secret", None)
    assert (await bounce_hook(client, "re_any")).status_code == 404


async def test_a_bounced_screening_question_stops_the_wait_and_is_not_retried(signed, app, client, session_factory) -> None:
    s = await _approved(app, client, session_factory, "Bounce Screen Org")
    with provider(side_effect=lambda **_: "re_screen_5"):
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
    assert (await _comm(session_factory, s["comm_id"])).provider_message_id == "re_screen_5"
    assert (await bounce_hook(client, "re_screen_5", kind="Transient")).status_code == 200
    comm = await _comm(session_factory, s["comm_id"])
    assert comm.status == "failed" and comm.error_detail == "Bounced: their mailbox turned it away for now."
    assert (await client.get(_base(s))).json()[0]["delivery_state"] == "bounced"
    async with session_factory() as ss:
        assert (await ss.get(CandidateApplication, s["app_id"])).waiting_for == "recruiter"
    refused = await client.post(f"{_base(s)}/{s['comm_id']}/send")
    assert refused.status_code == 409 and "bounced" in refused.json()["error"]["message"]


async def test_record_bounce_ignores_a_payload_without_an_id(session_factory) -> None:
    async with session_factory() as ss:
        assert await record_bounce(ss, {}) is False
        assert await record_bounce(ss, {"email_id": 42}) is False


# ------------------------------------------------------------------ correcting the address


async def test_correcting_the_address_redrafts_the_bounced_email_for_fresh_approval(signed, app, client, session_factory) -> None:
    s, draft = await _sent_rejection(client, session_factory, "bn6", "re_bounce_6")
    await bounce_hook(client, "re_bounce_6")
    res = await client.put(f"/v1/applications/{s['app_id']}/email", json={"email": "Asha.New@Example.com"})
    assert res.status_code == 200 and res.json() == {"email": "asha.new@example.com", "changed": True, "redrafted": 1}
    m = (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()[0]
    assert m["delivery_state"] == "draft" and m["recipient_email"] == "asha.new@example.com" and m["can_approve"]
    assert m["approved_by"] is None and m["error_detail"] is None
    async with session_factory() as ss:
        row = await ss.get(CandidateMessage, UUID(draft["id"]))
        assert row.idempotency_key != f"candidate-message:{draft['id']}"  # the provider can't treat it as the old send
    # The old approval doesn't carry over: it must be approved for the new address.
    stale = await approve(client, {**m, "recipient_email": "asha@example.com"})
    assert stale.status_code == 409
    assert (await approve(client, m)).status_code == 200
    sent = await run_send(session_factory, draft["id"], fake_provider(lambda **_: "re_resent_6"))
    assert sent.send_email.await_args.kwargs["to_email"] == "asha.new@example.com"
    async with session_factory() as ss:
        ev = (await ss.execute(select(TimelineEvent).where(
            TimelineEvent.application_id == UUID(s["app_id"]), TimelineEvent.title == "Email address corrected"))).scalar_one()
    assert ev.actor == "recruiter" and "asha@example.com" in ev.why and "asha.new@example.com" in ev.why


async def test_a_sent_email_is_never_touched_by_a_correction(client, session_factory) -> None:
    s, _ = await _sent_rejection(client, session_factory, "bn7", "re_sent_7")
    res = await client.put(f"/v1/applications/{s['app_id']}/email", json={"email": "other7@example.com"})
    assert res.json()["redrafted"] == 0
    m = (await client.get(f"/v1/applications/{s['app_id']}/messages")).json()[0]
    assert m["delivery_state"] == "sent" and m["recipient_email"] == "asha@example.com"


async def test_an_address_already_on_someone_else_is_refused(client, session_factory) -> None:
    s = await seed(client, session_factory, "bn8")
    other = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Ravi Other", "email": "ravi8@example.com"})).json()
    assert other["application_id"]
    res = await client.put(f"/v1/applications/{s['app_id']}/email", json={"email": "ravi8@example.com"})
    assert res.status_code == 409 and "Ravi Other" in res.json()["error"]["message"]
    same = await client.put(f"/v1/applications/{s['app_id']}/email", json={"email": "ASHA@example.com"})
    assert same.json() == {"email": "asha@example.com", "changed": False, "redrafted": 0}
    assert (await client.put(f"/v1/applications/{s['app_id']}/email", json={"email": "not an email"})).status_code == 422


async def test_a_bounced_question_goes_back_for_approval_to_the_new_address(signed, app, client, session_factory) -> None:
    s = await _approved(app, client, session_factory, "Bounce Fix Org")
    with provider(side_effect=lambda **_: "re_screen_9"):
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
    await bounce_hook(client, "re_screen_9")
    res = await client.put(f"/v1/applications/{s['app_id']}/email", json={"email": "asha.fixed@example.com"})
    assert res.json()["redrafted"] == 1
    listed = (await client.get(_base(s))).json()[0]
    assert listed["delivery_state"] == "awaiting_approval"
    comm = await _comm(session_factory, s["comm_id"])
    assert comm.approved_by_user_id is None and comm.approved_recipient_email is None and ":to:" in comm.idempotency_key
    from recruiter_ai.domain.models.attention import AttentionItem
    async with session_factory() as ss:
        open_items = list((await ss.execute(select(AttentionItem).where(
            AttentionItem.application_id == s["app_id"], AttentionItem.status == "open"))).scalars())
    assert any((i.context or {}).get("kind") == "screening_approval" for i in open_items)
