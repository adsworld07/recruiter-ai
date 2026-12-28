"""Problem 2 (recruiter simulation, 17 Dec 2026): drafting a reschedule deleted the
confirmed interview. The interview, its calendar event and its link now stand until
the email with the new times has gone out, and that email names the old time."""

from __future__ import annotations

from uuid import UUID

from tests.test_calendar_sync import (
    confirmed_interview,
    connect,
    fake_calendar,  # noqa: F401
    me,
    next_weekday_local,
)
from tests.test_candidate_journey import INTERVIEW, approve, fake_provider, future_slots, run_send, seed
from tests.test_interview_double_booking import second_candidate
from recruiter_ai.calendar import sync as calendar_sync
from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain.models.journey import Interview


async def booked(client, session_factory, org: str) -> tuple[dict, dict, str]:
    """(seed, the confirmed interview, the candidate's link token), booked through the link."""
    s = await seed(client, session_factory, org)
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(2)})).json()
    assert (await approve(client, created["invitation"])).status_code == 200
    await run_send(session_factory, created["invitation"]["id"])
    token = cm.derive_interview_token(UUID(created["invitation"]["id"]))
    res = await client.post(f"/v1/i/{token}", json={"slot_start": created["interview"]["slots"][0]["start"]})
    assert res.status_code == 200, res.text
    return s, await one(client, s["app_id"], created["interview"]["id"]), token


async def one(client, app_id: str, interview_id: str) -> dict:
    rows = (await client.get(f"/v1/applications/{app_id}/interviews")).json()
    return next(r for r in rows if r["id"] == interview_id)


async def reschedule(client, interview_id: str, **over) -> dict:
    res = await client.post(f"/v1/interviews/{interview_id}/reschedule", json={**INTERVIEW, "slots": future_slots(2, days=6), **over})
    assert res.status_code == 201, res.text
    return res.json()


async def step(client, s: dict) -> dict:
    return (await client.get(f"/v1/applications/{s['app_id']}")).json()["next_step"]


async def test_the_interview_stands_until_the_new_times_are_sent(client, session_factory) -> None:
    s, old, token = await booked(client, session_factory, "p2a")
    new = await reschedule(client, old["id"])

    assert (await one(client, s["app_id"], old["id"]))["status"] == "confirmed"
    view = (await client.get(f"/v1/i/{token}")).json()
    assert view["status"] == "confirmed" and view["confirmed_label"] == old["confirmed_label"]
    assert (await client.get(f"/v1/i/{token}/calendar.ics")).status_code == 200

    # The recruiter is told both facts: not sent, and what still stands.
    now = await step(client, s)
    assert now["kind"] == "send_invitation" and "still stands" in now["label"] and "haven't been sent" in now["label"]

    # Approving is not sending.
    assert (await approve(client, new["invitation"])).status_code == 200
    assert (await one(client, s["app_id"], old["id"]))["status"] == "confirmed"

    provider = await run_send(session_factory, new["invitation"]["id"])
    assert provider.send_email.await_count == 1
    assert (await one(client, s["app_id"], old["id"]))["status"] == "rescheduled"
    assert (await client.get(f"/v1/i/{token}")).json()["status"] == "rescheduled"


async def test_the_email_names_the_old_time(client, session_factory) -> None:
    s, old, _ = await booked(client, session_factory, "p2b")
    new = await reschedule(client, old["id"])
    assert old["confirmed_label"] in new["invitation"]["fixed_block"]
    # The recruiter may rewrite the message; the old time is still named.
    msg = new["invitation"]
    edited = (await client.patch(f"/v1/messages/{msg['id']}", json={"subject": "New times", "body": "Hi Asha, new times below."})).json()
    assert (await approve(client, edited)).status_code == 200
    provider = await run_send(session_factory, msg["id"])
    sent = provider.send_email.await_args.kwargs
    assert old["confirmed_label"] in sent["text"] and old["confirmed_label"] in sent["html"]


async def test_an_abandoned_draft_changes_nothing(client, session_factory) -> None:
    s, old, token = await booked(client, session_factory, "p2c")
    new = await reschedule(client, old["id"])
    assert (await client.post(f"/v1/interviews/{new['interview']['id']}/cancel", json={})).status_code == 200
    assert (await one(client, s["app_id"], old["id"]))["status"] == "confirmed"
    assert (await client.get(f"/v1/i/{token}")).json()["status"] == "confirmed"
    assert (await step(client, s))["kind"] == "interview_booked"


async def test_a_second_draft_replaces_the_first_not_the_interview(client, session_factory) -> None:
    s, old, _ = await booked(client, session_factory, "p2d")
    first = await reschedule(client, old["id"])
    second = await reschedule(client, old["id"], slots=future_slots(1, days=9))
    assert (await one(client, s["app_id"], first["interview"]["id"]))["status"] == "cancelled"
    assert (await one(client, s["app_id"], old["id"]))["status"] == "confirmed"
    assert (await approve(client, first["invitation"])).status_code == 409
    assert (await approve(client, second["invitation"])).status_code == 200


async def test_a_failed_send_keeps_the_interview(client, session_factory) -> None:
    s, old, token = await booked(client, session_factory, "p2e")
    new = await reschedule(client, old["id"])
    await approve(client, new["invitation"])
    provider = fake_provider()
    provider.send_email.side_effect = EmailNotSent("rejected")
    await run_send(session_factory, new["invitation"]["id"], provider)
    assert (await one(client, s["app_id"], old["id"]))["status"] == "confirmed"
    assert (await client.get(f"/v1/i/{token}")).json()["status"] == "confirmed"

    # Retried and sent: now it moves.
    assert (await client.post(f"/v1/messages/{new['invitation']['id']}/send")).status_code == 200
    await run_send(session_factory, new["invitation"]["id"])
    assert (await one(client, s["app_id"], old["id"]))["status"] == "rescheduled"


async def test_an_unconfirmed_send_waits_for_the_answer(client, session_factory) -> None:
    for outcome, expected in (("not_sent", "confirmed"), ("sent", "rescheduled")):
        s, old, _ = await booked(client, session_factory, f"p2f{outcome.replace('_', '')}")
        new = await reschedule(client, old["id"])
        await approve(client, new["invitation"])
        provider = fake_provider()
        provider.send_email.side_effect = EmailDeliveryUncertain("timeout")
        await run_send(session_factory, new["invitation"]["id"], provider)
        assert (await one(client, s["app_id"], old["id"]))["status"] == "confirmed"
        # Nothing else may change until it is known which times they have.
        assert (await client.post(f"/v1/interviews/{old['id']}/cancel", json={})).status_code == 409
        res = await client.post(f"/v1/messages/{new['invitation']['id']}/delivery-confirmation", json={"outcome": outcome})
        assert res.status_code == 200, res.text
        assert (await one(client, s["app_id"], old["id"]))["status"] == expected


async def test_choosing_a_new_time_settles_an_unconfirmed_send(client, session_factory) -> None:
    s, old, _ = await booked(client, session_factory, "p2g")
    new = await reschedule(client, old["id"])
    await approve(client, new["invitation"])
    provider = fake_provider()
    provider.send_email.side_effect = EmailDeliveryUncertain("timeout")
    await run_send(session_factory, new["invitation"]["id"], provider)
    token = cm.derive_interview_token(UUID(new["invitation"]["id"]))
    res = await client.post(f"/v1/i/{token}", json={"slot_start": new["interview"]["slots"][0]["start"]})
    assert res.status_code == 200 and res.json()["status"] == "confirmed"
    assert (await one(client, s["app_id"], old["id"]))["status"] == "rescheduled"


async def test_cancelling_the_interview_withdraws_its_unsent_replacement(client, session_factory) -> None:
    s, old, _ = await booked(client, session_factory, "p2h")
    new = await reschedule(client, old["id"])
    res = await client.post(f"/v1/interviews/{old['id']}/cancel", json={"reason": "Role paused"})
    assert res.status_code == 200 and res.json()["cancellation_draft"] is not None
    assert (await one(client, s["app_id"], new["interview"]["id"]))["status"] == "cancelled"
    assert (await approve(client, new["invitation"])).status_code == 409


async def test_new_times_are_not_sent_over_a_time_chosen_since(client, session_factory) -> None:
    """The candidate answers the first email while the replacement is still a draft."""
    s = await seed(client, session_factory, "p2i")
    created = (await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots(2)})).json()
    await approve(client, created["invitation"])
    await run_send(session_factory, created["invitation"]["id"])
    new = await reschedule(client, created["interview"]["id"])
    token = cm.derive_interview_token(UUID(created["invitation"]["id"]))
    assert (await client.post(f"/v1/i/{token}", json={"slot_start": created["interview"]["slots"][0]["start"]})).status_code == 200
    res = await approve(client, new["invitation"])
    assert res.status_code == 409 and "since" in res.json()["error"]["message"]
    assert (await one(client, s["app_id"], created["interview"]["id"]))["status"] == "confirmed"
    assert (await step(client, s))["kind"] == "interview_booked"


async def test_the_calendar_event_stays_until_the_email_is_sent(client, session_factory, fake_calendar) -> None:  # noqa: F811
    s = await seed(client, session_factory, "p2j")
    await connect(client)
    uid = await me(client)
    old = await confirmed_interview(client, s, uid, next_weekday_local(13))
    await calendar_sync.reconcile_interview(session_factory, UUID(old["id"]))
    assert len(fake_calendar.events) == 1
    new = await reschedule(client, old["id"], interviewer_user_id=uid, interviewer_name=None, interviewer_email=None,
                           slots=[next_weekday_local(16).strftime("%Y-%m-%dT%H:%M")])
    await calendar_sync.reconcile_interview(session_factory, UUID(old["id"]))
    assert len(fake_calendar.events) == 1
    await approve(client, new["invitation"])
    await run_send(session_factory, new["invitation"]["id"])
    await calendar_sync.reconcile_interview(session_factory, UUID(old["id"]))
    assert fake_calendar.events == {}


async def test_double_booking_while_a_replacement_waits(client, session_factory) -> None:
    s, old, _ = await booked(client, session_factory, "p2k")
    other_app = await second_candidate(client, s["goal_id"])
    # The old time still belongs to the first candidate, so nobody else can take it.
    new = await reschedule(client, old["id"])
    other = (await client.post(f"/v1/applications/{other_app}/interviews", json={**INTERVIEW, "slots": future_slots(2)})).json()
    assert any("overlaps" in w for w in other["warnings"])
    taken = await client.post(f"/v1/interviews/{other['interview']['id']}/confirm", json={"slot_start": old["confirmed_start"]})
    assert taken.status_code == 409
    # Once the new times are out, it is free.
    await approve(client, new["invitation"])
    await run_send(session_factory, new["invitation"]["id"])
    freed = await client.post(f"/v1/interviews/{other['interview']['id']}/confirm", json={"slot_start": old["confirmed_start"]})
    assert freed.status_code == 200, freed.text


async def test_an_interview_does_not_clash_with_its_own_replacement(client, session_factory) -> None:
    s, old, _ = await booked(client, session_factory, "p2l")
    new = await reschedule(client, old["id"], slots=future_slots(2), duration_minutes=60)  # same time, longer
    assert not any("overlaps" in w for w in new["warnings"])
    start = new["interview"]["slots"][0]["start"]
    res = await client.post(f"/v1/interviews/{new['interview']['id']}/confirm", json={"slot_start": start})
    assert res.status_code == 200, res.text
    async with session_factory() as ss:
        assert (await ss.get(Interview, UUID(old["id"]))).status == "rescheduled"


async def test_a_replacement_that_never_went_out_is_replaced_in_turn(client, session_factory) -> None:
    s, old, _ = await booked(client, session_factory, "p2m")
    first = await reschedule(client, old["id"])
    await approve(client, first["invitation"])  # proposed, but nothing reached the candidate
    second = await reschedule(client, first["interview"]["id"], slots=future_slots(1, days=9))
    assert second["interview"]["previous_interview_id"] == old["id"]
    assert old["confirmed_label"] in second["invitation"]["fixed_block"]
    assert (await one(client, s["app_id"], old["id"]))["status"] == "confirmed"
    provider = await run_send(session_factory, first["invitation"]["id"])
    assert provider.send_email.await_count == 0
