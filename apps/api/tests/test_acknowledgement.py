"""B-08 (FD-4): an applicant hears that their application arrived, in words the
recruiter approved when the page went live. Once per application, and never a
way to send a stranger somebody else's text."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select

from tests.test_candidate_journey import run_send, seed
from tests.test_role_editing import live_job
from recruiter_ai.domain.models.journey import CandidateMessage

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


async def ack_url(s) -> str:
    return f"/v1/hiring-goals/{s['goal_id']}/acknowledgement"


async def switch_on(client, s, **over) -> dict:
    shown = (await client.get(await ack_url(s))).json()
    body = {"enabled": True, "subject": shown["subject"], "body": shown["body"], **over}
    res = await client.put(await ack_url(s), json=body)
    return res


async def apply(client, slug, name="Meera Nair", email="meera@example.com"):
    return await client.post(f"/v1/public/jobs/{slug}/apply", data={"name": name, "email": email},
                             files={"resume": ("cv.pdf", PDF, "application/pdf")})


async def acks(session_factory) -> list[CandidateMessage]:
    async with session_factory() as ss:
        return list((await ss.execute(select(CandidateMessage).where(CandidateMessage.kind == "acknowledgement"))).scalars())


async def test_nothing_is_sent_until_the_recruiter_approves_the_words(client, session_factory) -> None:
    s = await seed(client, session_factory, "ack1")
    slug = await live_job(session_factory, s)
    shown = (await client.get(await ack_url(s))).json()
    assert shown["enabled"] is False and "[first name]" in shown["body"] and "Backend Engineer" in shown["subject"]
    assert (await apply(client, slug)).status_code == 201
    assert await acks(session_factory) == []


async def test_an_applicant_is_told_once_in_the_approved_words(client, session_factory, app) -> None:
    s = await seed(client, session_factory, "ack2")
    slug = await live_job(session_factory, s)
    res = await switch_on(client, s, body="Hi [first name],\n\nWe have your application and read every one.\n\nAck Two")
    assert res.status_code == 200 and res.json()["approved_by"] == "Rina Recruiter" and res.json()["approved_at"]
    for _ in range(2):
        assert (await apply(client, slug)).status_code == 201
    [msg] = await acks(session_factory)
    assert msg.status == "approved" and msg.approved_by_user_id and msg.approved_recipient_email == "meera@example.com"
    assert ("send_candidate_message", msg.id) in [c.args for c in app.state.arq_pool.enqueue_job.await_args_list]
    sent = (await run_send(session_factory, str(msg.id))).send_email.await_args.kwargs
    # The approved words, with only the company above them and our line below (D89).
    assert sent["text"] == "ack2\n\nHi Meera,\n\nWe have your application and read every one.\n\nAck Two\n\nPowered by Recruiter AI\n"
    # The recruiter sees it on the person, and it isn't a task.
    listed = (await client.get(f"/v1/applications/{msg.application_id}/messages")).json()
    assert listed[0]["kind"] == "acknowledgement" and listed[0]["delivery_state"] == "sent"


async def test_the_name_field_cannot_carry_a_message(client, session_factory) -> None:
    s = await seed(client, session_factory, "ack3")
    slug = await live_job(session_factory, s)
    await switch_on(client, s)
    await apply(client, slug, name="WIN-A-PRIZE-http://bad.example now", email="victim@example.com")
    [msg] = await acks(session_factory)
    assert "bad.example" not in msg.body and "PRIZE" not in msg.body and msg.body.startswith("Hi there,")


async def test_one_address_is_not_mailed_again_and_again(client, session_factory) -> None:
    s = await seed(client, session_factory, "ack4")
    slug = await live_job(session_factory, s)
    await switch_on(client, s)
    await apply(client, slug, email="victim@example.com")
    for n in range(4):
        other = await seed(client, session_factory, f"ack4x{n}")
        other_slug = await live_job(session_factory, other)
        await switch_on(client, other)
        assert (await apply(client, other_slug, email="victim@example.com")).status_code == 201
    assert len(await acks(session_factory)) == 3


async def test_switching_off_or_losing_a_word_stops_it(client, session_factory) -> None:
    s = await seed(client, session_factory, "ack5")
    slug = await live_job(session_factory, s)
    assert (await switch_on(client, s, body="  ")).status_code == 422
    await switch_on(client, s)
    off = await client.put(await ack_url(s), json={"enabled": False})
    assert off.status_code == 200 and off.json()["enabled"] is False
    await apply(client, slug)
    assert await acks(session_factory) == []
    async with session_factory() as ss:
        assert UUID(s["org_id"]) and (await ss.execute(select(CandidateMessage))).first() is None


async def test_one_the_queue_lost_still_goes_out(client, session_factory) -> None:
    from datetime import UTC, datetime, timedelta

    from tests.test_candidate_journey import fake_provider
    from recruiter_ai.communication.message_tasks import send_due_reminders

    s = await seed(client, session_factory, "ack6")
    slug = await live_job(session_factory, s)
    await switch_on(client, s)
    await apply(client, slug)
    provider = fake_provider()
    ctx = {"session_factory": session_factory, "email_provider": provider}
    await send_due_reminders(ctx)
    assert provider.send_email.await_count == 0  # it has only just been queued
    for _ in range(2):
        await send_due_reminders(ctx, now=datetime.now(UTC) + timedelta(minutes=20))
    assert provider.send_email.await_count == 1
