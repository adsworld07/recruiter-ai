"""F-03: one interviewer, one time, one candidate. Two candidates can be offered
the same time, but only the first to confirm it gets it."""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from tests.test_candidate_journey import INTERVIEW, approve, future_slots, run_send, seed
from recruiter_ai.domain.models.attention import AttentionItem


async def second_candidate(client, goal_id, name="Bo Testcase", email="bo@example.com") -> str:
    res = await client.post(f"/v1/hiring-goals/{goal_id}/candidates", json={"name": name, "email": email})
    return res.json()["application_id"]


async def invited(client, session_factory, app_id, slots, **over) -> str:
    """Offer times and send the approved invitation; returns the candidate's link token."""
    created = (await client.post(f"/v1/applications/{app_id}/interviews", json={**INTERVIEW, "slots": slots, **over})).json()
    assert (await approve(client, created["invitation"])).status_code == 200
    provider = await run_send(session_factory, created["invitation"]["id"])
    return provider.send_email.await_args.kwargs["text"].rsplit("/i/", 1)[1].split()[0]


async def two_invited(client, session_factory, org, n_slots=2, **over):
    s = await seed(client, session_factory, org)
    slots = future_slots(n_slots)
    a = await invited(client, session_factory, s["app_id"], slots)
    b = await invited(client, session_factory, await second_candidate(client, s["goal_id"]), slots, **over)
    return s, a, b


async def test_a_taken_time_is_refused_and_no_longer_offered(client, session_factory) -> None:
    _, a, b = await two_invited(client, session_factory, "db1")
    first = (await client.get(f"/v1/i/{a}")).json()["slots"][0]["start"]
    assert (await client.post(f"/v1/i/{a}", json={"slot_start": first})).status_code == 200

    view = (await client.get(f"/v1/i/{b}")).json()
    assert first not in [s["start"] for s in view["slots"]] and len(view["slots"]) == 1
    clash = await client.post(f"/v1/i/{b}", json={"slot_start": first})
    assert clash.status_code == 409 and "no longer available" in clash.json()["error"]["message"]
    other = await client.post(f"/v1/i/{b}", json={"slot_start": view["slots"][0]["start"]})
    assert other.status_code == 200 and other.json()["status"] == "confirmed"


async def test_two_people_confirming_at_once_cannot_both_win(client, session_factory) -> None:
    _, a, b = await two_invited(client, session_factory, "db2")
    slot = (await client.get(f"/v1/i/{a}")).json()["slots"][0]["start"]
    codes = sorted(r.status_code for r in await asyncio.gather(
        client.post(f"/v1/i/{a}", json={"slot_start": slot}), client.post(f"/v1/i/{b}", json={"slot_start": slot})))
    assert codes == [200, 409]


async def test_when_every_time_is_taken_the_recruiter_is_told_and_the_candidate_can_answer(client, session_factory) -> None:
    s, a, b = await two_invited(client, session_factory, "db3", n_slots=1)
    slot = (await client.get(f"/v1/i/{a}")).json()["slots"][0]["start"]
    await client.post(f"/v1/i/{a}", json={"slot_start": slot})
    view = (await client.get(f"/v1/i/{b}")).json()
    assert view["slots"] == [] and view["can_respond"] and "no longer available" in view["status_text"]
    async with session_factory() as ss:
        items = (await ss.execute(select(AttentionItem).where(AttentionItem.reason == "interview_times_taken"))).scalars().all()
    assert len(items) == 1 and items[0].context["kind"] == "interview_times"
    assert str(items[0].application_id) != s["app_id"]
    res = await client.post(f"/v1/i/{b}", json={"none_work": True, "note": "Any evening"})
    assert res.status_code == 200 and res.json()["said_none_work"]


async def test_a_different_interviewer_is_not_affected(client, session_factory) -> None:
    _, a, b = await two_invited(client, session_factory, "db4", interviewer_name="Mei Other", interviewer_email="mei@example.com")
    slot = (await client.get(f"/v1/i/{a}")).json()["slots"][0]["start"]
    for token in (a, b):
        assert (await client.post(f"/v1/i/{token}", json={"slot_start": slot})).status_code == 200


async def test_the_recruiter_cannot_record_a_taken_time(client, session_factory) -> None:
    s = await seed(client, session_factory, "db5")
    other = await second_candidate(client, s["goal_id"])
    slots = future_slots(1)
    ids = []
    for app_id in (s["app_id"], other):
        iv = (await client.post(f"/v1/applications/{app_id}/interviews", json={**INTERVIEW, "slots": slots})).json()["interview"]
        ids.append((iv["id"], iv["slots"][0]["start"]))
    assert (await client.post(f"/v1/interviews/{ids[0][0]}/confirm", json={"slot_start": ids[0][1]})).status_code == 200
    res = await client.post(f"/v1/interviews/{ids[1][0]}/confirm", json={"slot_start": ids[1][1]})
    assert res.status_code == 409 and "Dev Interviewer" in res.json()["error"]["message"]


async def test_offering_new_times_settles_the_request_for_them(client, session_factory) -> None:
    s = await seed(client, session_factory, "db6")
    token = await invited(client, session_factory, s["app_id"], future_slots(1))
    await client.post(f"/v1/i/{token}", json={"none_work": True})
    assert len((await client.get("/v1/attention")).json()) == 1
    iv = (await client.get(f"/v1/applications/{s['app_id']}/interviews")).json()[0]
    res = await client.post(f"/v1/interviews/{iv['id']}/reschedule", json={**INTERVIEW, "slots": future_slots(2, days=5)})
    assert res.status_code == 201
    assert len((await client.get("/v1/attention")).json()) == 1  # drafted is not offered
    await approve(client, res.json()["invitation"])
    await run_send(session_factory, res.json()["invitation"]["id"])
    assert (await client.get("/v1/attention")).json() == []
