"""B-16: resumes forwarded to a role's address. Only from people the workspace
knows, only when the email really came from them."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from tests.conftest import register_user
from tests.test_candidate_journey import seed
from recruiter_ai.communication import inbound
from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.journey import InboundEmail
from recruiter_ai.infra.settings import get_settings

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
SECRET = "whsec_" + base64.b64encode(b"inbound-test-key").decode()


def test_the_signature_matches_the_published_example() -> None:
    body = b'{"event_type":"ping","data":{"success":true}}'
    headers = {"svix-id": "msg_loFOjxBNrRLzqYUf", "svix-timestamp": "1731705121",
               "svix-signature": "v2,xx v1,rAvfW3dJ/X/qxhsaXPOyyCGmRKsaKWcsNccKXlIktD0="}
    # The example key from Svix's public documentation, not a real one.
    secret = "whsec_plJ3nmyCDGBKInavdOK15jsl"  # gitleaks:allow
    assert inbound.genuine(secret, headers, body, now=1731705121 + 60)
    assert not inbound.genuine(secret, headers, body + b" ", now=1731705121)
    assert not inbound.genuine(secret, headers, body, now=1731705121 + 3600)  # replayed later
    assert not inbound.genuine(secret, {}, body, now=1731705121)


@pytest.fixture
def connected(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "inbound_domain", "in.example.com")
    monkeypatch.setattr(s, "resend_webhook_secret", SecretStr(SECRET))
    monkeypatch.setattr(s, "resend_api_key", SecretStr("re_x"))


async def hook(client, to: str, sender="Rina <r@inb.example.com>", email_id=None, secret=SECRET):
    body = json.dumps({"type": "email.received", "data": {"email_id": email_id or uuid4().hex, "from": sender, "to": [to], "received_for": [to]}}).encode()
    mid, at = "msg_1", str(int(time.time()))
    key = base64.b64decode(secret.removeprefix("whsec_"))
    sig = base64.b64encode(hmac.new(key, f"{mid}.{at}.".encode() + body, hashlib.sha256).digest()).decode()
    return await client.post("/v1/webhooks/resend", content=body, headers={"svix-id": mid, "svix-timestamp": at, "svix-signature": f"v1,{sig}"})


class Mailbox:
    def __init__(self, *files, auth=None, sender="Rina <r@inb.example.com>"):
        self.files, self.sender = files, sender
        self.auth = auth if auth is not None else {"spf": "pass", "dkim": "pass", "dmarc": "pass"}

    async def email(self, _id):
        return {"from": self.sender, "authentication": self.auth,
                "attachments": [{"id": str(i), "filename": n, "size": len(b)} for i, (n, b) in enumerate(self.files)]}

    async def attachment(self, _id, attachment_id, *, max_bytes):
        return self.files[int(attachment_id)][1]


async def deliver(session_factory, mailbox) -> AsyncMock:
    pool = AsyncMock()
    async with session_factory() as ss:
        ids = list((await ss.execute(select(InboundEmail.id).where(InboundEmail.status == "received"))).scalars())
    for i in ids:
        await inbound.read_inbound_email({"session_factory": session_factory, "redis": pool, "mailbox": mailbox}, i)
    return pool


async def address(client, s) -> str:
    return (await client.get(f"/v1/hiring-goals/{s['goal_id']}/inbound")).json()["address"]


async def latest(client, s) -> dict:
    return (await client.get(f"/v1/hiring-goals/{s['goal_id']}/inbound")).json()["recent"][0]


async def test_without_a_mail_domain_it_says_so(client, session_factory) -> None:
    s = await seed(client, session_factory, "inb0")
    assert (await client.get(f"/v1/hiring-goals/{s['goal_id']}/inbound")).json()["address"] is None
    assert (await hook(client, "x@in.example.com")).status_code == 404


async def test_forwarded_resumes_enter_the_normal_pipeline(client, session_factory, connected, app) -> None:
    s = await seed(client, session_factory, "inb")
    to = await address(client, s)
    assert to.startswith("backend-engineer-") and to.endswith("@in.example.com") and to == await address(client, s)
    assert (await hook(client, to, secret="whsec_" + base64.b64encode(b"wrong").decode())).status_code == 401
    eid = uuid4().hex
    for _ in range(2):  # the provider repeats itself
        assert (await hook(client, to.upper(), email_id=eid)).status_code == 200
    assert (await hook(client, "nobody-xxxx@in.example.com")).status_code == 200  # says nothing about what exists
    pool = await deliver(session_factory, Mailbox(("a.pdf", PDF), ("b.pdf", PDF + b"2"), ("again.pdf", PDF), ("logo.png", b"\x89PNG")))
    async with session_factory() as ss:
        assert len((await ss.execute(select(InboundEmail))).scalars().all()) == 1
        jobs = (await ss.execute(select(CandidateProcessingJob))).scalars().all()
        sources = {a.source for a in (await ss.execute(select(CandidateApplication))).scalars()}
    assert len(jobs) == 2 and "email" in sources and pool.enqueue_job.await_count == 2
    got = await latest(client, s)
    assert got["status"] == "done" and got["resumes_added"] == 2 and got["detail"] == "2 resumes added. 1 was already here."


@pytest.mark.parametrize(("mailbox", "why"), [
    (Mailbox(("a.pdf", PDF), sender="Evil <evil@example.com>"), "isn't on your list"),
    (Mailbox(("a.pdf", PDF), auth={"spf": "fail", "dkim": "fail", "dmarc": "fail"}), "couldn't be confirmed"),
    (Mailbox(("a.pdf", PDF), auth={}), "couldn't be confirmed"),
    (Mailbox(("note.txt", b"hello")), "No PDF or Word resume"),
])
async def test_anything_else_is_turned_away_and_says_why(client, session_factory, connected, mailbox, why) -> None:
    s = await seed(client, session_factory, "inb")
    await hook(client, await address(client, s))
    await deliver(session_factory, mailbox)
    got = await latest(client, s)
    assert got["status"] == "refused" and why in got["detail"] and got["resumes_added"] == 0


async def test_an_agency_can_be_allowed_by_an_admin(client, session_factory, connected) -> None:
    s = await seed(client, session_factory, "inb")
    res = await client.put("/v1/settings/inbound-senders", json={"senders": ["Agent@Agency.example ", "agent@agency.example"]})
    assert res.json() == {"senders": ["agent@agency.example"]}
    assert (await client.put("/v1/settings/inbound-senders", json={"senders": ["nonsense"]})).status_code == 422
    await hook(client, await address(client, s))
    await deliver(session_factory, Mailbox(("a.pdf", PDF), sender="agent@agency.example"))
    assert (await latest(client, s))["status"] == "done"
    await register_user(client, email="o@inbo.example.com", organization_name="inbo")
    assert (await client.get(f"/v1/hiring-goals/{s['goal_id']}/inbound")).status_code == 404


async def test_a_closed_role_takes_nothing(client, session_factory, connected) -> None:
    s = await seed(client, session_factory, "inb")
    to = await address(client, s)
    await client.post(f"/v1/hiring-goals/{s['goal_id']}/close", json={"outcome": "stopped", "reason": "Budget", "acknowledge_loose_ends": True})
    await hook(client, to)
    await deliver(session_factory, Mailbox(("a.pdf", PDF)))
    assert "isn't open" in (await latest(client, s))["detail"]
    assert UUID(s["goal_id"]) and SimpleNamespace
