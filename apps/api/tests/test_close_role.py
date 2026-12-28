"""B-02: a role closes with an outcome, and nobody is left hanging unnoticed."""

from __future__ import annotations

from tests.conftest import register_user
from tests.test_candidate_journey import INTERVIEW, future_slots, seed
from tests.test_next_steps_api import decide


async def add(client, s, name, email):
    return (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": name, "email": email})).json()["application_id"]


async def hire(client, app_id):
    for a in ("advance", "offer_made", "offer_accepted", "hired"):
        await decide(client, app_id, a)


async def close(client, s, **body):
    return await client.post(f"/v1/hiring-goals/{s['goal_id']}/close", json=body)


async def test_filled_names_who_was_hired(client, session_factory) -> None:
    s = await seed(client, session_factory, "close1")
    early = await close(client, s, outcome="filled")
    assert early.status_code == 409 and "hired" in early.json()["error"]["message"]
    await hire(client, s["app_id"])
    res = await close(client, s, outcome="filled")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "closed" and body["close_outcome"] == "filled"
    assert [h["name"] for h in body["hired"]] == ["Asha Testcase"]
    assert next(g for g in (await client.get("/v1/hiring-goals")).json() if g["id"] == s["goal_id"])["hired"] == body["hired"]
    assert (await close(client, s, outcome="stopped")).status_code == 409  # already closed: the record stands


async def test_loose_ends_are_named_before_closing(client, session_factory) -> None:
    s = await seed(client, session_factory, "close2")
    await hire(client, s["app_id"])
    untold = await add(client, s, "Bala Untold", "bala@example.com")
    await decide(client, untold, "reject", "Needs more Go.")
    booked = await add(client, s, "Chitra Booked", "chitra@example.com")
    await decide(client, booked, "advance")
    iv = (await client.post(f"/v1/applications/{booked}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()["interview"]
    await client.post(f"/v1/interviews/{iv['id']}/confirm", json={"slot_start": iv["slots"][0]["start"]})

    check = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/close-check")).json()
    assert [h["name"] for h in check["hired"]] == ["Asha Testcase"]
    ends = {e["kind"]: e for e in check["loose_ends"]}
    assert [p["name"] for p in ends["not_told"]["people"]] == ["Bala Untold"]
    assert ends["not_told"]["label"] == "1 person marked not progressing hasn't been told"
    assert [p["name"] for p in ends["undecided"]["people"]] == ["Chitra Booked"]
    assert [p["name"] for p in ends["interview_open"]["people"]] == ["Chitra Booked"]

    refused = await close(client, s, outcome="filled")
    assert refused.status_code == 409 and "hasn't been told" in refused.json()["error"]["message"]
    done = await close(client, s, outcome="filled", acknowledge_loose_ends=True)
    assert done.status_code == 200
    # Closing decided nothing about anybody and contacted nobody.
    left = {a["candidate"]["name"]: a for a in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/applications")).json()}
    assert left["Chitra Booked"]["recruiter_decision"]["action"] == "advance"
    assert left["Chitra Booked"]["next_step"]["kind"] == "cancel_interview"
    people = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/rejections")).json()["people"]
    assert people[0]["message"] is None


async def test_stopped_keeps_the_reason(client, session_factory) -> None:
    s = await seed(client, session_factory, "close3")
    assert (await close(client, s, outcome="stopped", acknowledge_loose_ends=True)).status_code == 422
    res = await close(client, s, outcome="stopped", reason="Budget moved to next year.", acknowledge_loose_ends=True)
    assert res.json()["close_outcome"] == "stopped" and res.json()["close_reason"] == "Budget moved to next year."
    assert res.json()["hired"] == []


async def test_closing_is_tenant_scoped(client, session_factory) -> None:
    s = await seed(client, session_factory, "close4")
    await register_user(client, email="x@close-intruder.example.com", organization_name="Close Intruder")
    assert (await client.get(f"/v1/hiring-goals/{s['goal_id']}/close-check")).status_code == 404
    assert (await close(client, s, outcome="stopped", reason="No.")).status_code == 404
