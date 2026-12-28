"""B-19: open WhatsApp with text that was already approved. Recruiter AI can't see
whether it was sent, and says so."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse
from uuid import UUID

from tests.test_candidate_journey import approve, reject, run_send, seed
from tests.test_interview_set import book
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication


async def phone(session_factory, s, value) -> None:
    async with session_factory() as ss:
        cand = await ss.get(Candidate, (await ss.get(CandidateApplication, UUID(s["app_id"]))).candidate_id)
        cand.normalized_profile = {"phone": value} if value else {}
        await ss.commit()


async def message(client, s) -> dict:
    res = await client.post(f"/v1/applications/{s['app_id']}/messages", json={"subject": "Hello", "body": "Hi Asha, are you free & ready?"})
    assert res.status_code == 201, res.text
    return res.json()


async def test_only_approved_words_to_a_number_we_can_read(client, session_factory) -> None:
    s = await seed(client, session_factory, "wa10")
    await phone(session_factory, s, "098765 43210")
    msg = await message(client, s)
    url = f"/v1/messages/{msg['id']}/whatsapp"
    assert (await client.post(url)).status_code == 409  # not approved
    assert (await approve(client, msg)).status_code == 200
    res = await client.post(url)
    assert res.status_code == 200, res.text
    link = urlparse(res.json()["url"])
    assert link.netloc == "wa.me" and link.path == "/919876543210"
    assert parse_qs(link.query)["text"] == ["Hi Asha, are you free & ready?"]
    event = (await client.get(f"/v1/applications/{s['app_id']}/timeline")).json()
    assert any(e["title"] == "Opened in WhatsApp" and "can't see" in e["why"] for e in event)
    for bad in ("12345", "", "call me"):
        await phone(session_factory, s, bad)
        assert (await client.post(url)).status_code == 422
    await phone(session_factory, s, "+44 7700 900123")
    assert "/447700900123" in (await client.post(url)).json()["url"]


async def test_an_invitation_carries_its_link_once_it_is_live(client, session_factory) -> None:
    s = await seed(client, session_factory, "wa11")
    await phone(session_factory, s, "+919876543210")
    created = await book(client, s)
    inv = next(m for m in (await client.get(f"/v1/applications/{s['app_id']}/messages")).json() if m["kind"] == "interview_invitation")
    assert created
    await approve(client, inv)
    url = f"/v1/messages/{inv['id']}/whatsapp"
    assert (await client.post(url)).status_code == 409  # the link in it only works after the email has gone
    await run_send(session_factory, inv["id"])
    assert "/i/" in (await client.post(url)).json()["url"].replace("%2F", "/")


async def test_bad_news_stays_in_email(client, session_factory) -> None:
    s = await seed(client, session_factory, "wa12")
    await phone(session_factory, s, "+919876543210")
    await reject(client, s["app_id"])
    msg = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    await approve(client, msg)
    assert (await client.post(f"/v1/messages/{msg['id']}/whatsapp")).status_code == 409
