"""B-05: one click decides several people. Each still gets their own record,
reason and undo, and nobody's result is hidden by somebody else's."""

from __future__ import annotations

from sqlalchemy import select

from tests.conftest import register_user
from tests.test_candidate_journey import seed
from tests.test_next_steps_api import decide
from recruiter_ai.domain.models.evidence import Decision


async def person(client, s, name: str) -> str:
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": name, "email": f"{name.split()[0].lower()}@example.com"})
    return res.json()["application_id"]


async def bulk(client, s, ids, action="advance", reason="Strong on the must-haves"):
    return await client.post(f"/v1/hiring-goals/{s['goal_id']}/decisions", json={"application_ids": ids, "action": action, "reason": reason})


async def test_several_people_are_decided_at_once_each_with_their_own_record(client, session_factory) -> None:
    s = await seed(client, session_factory, "bulk1")
    ben, chitra = await person(client, s, "Ben One"), await person(client, s, "Chitra Two")
    res = await bulk(client, s, [s["app_id"], ben, chitra, ben], "reject", "Not enough backend work")
    assert res.status_code == 200, res.text
    assert [d["candidate_name"] for d in res.json()["decided"]] == ["Asha Testcase", "Ben One", "Chitra Two"]
    assert res.json()["skipped"] == []
    async with session_factory() as ss:
        rows = (await ss.execute(select(Decision))).scalars().all()
    assert len(rows) == 3 and {d.next_action for d in rows} == {"recruiter_reject"}
    # One can be undone without the others.
    undo = await client.post(f"/v1/applications/{ben}/decisions/{res.json()['decided'][1]['decision_id']}/undo")
    assert undo.status_code == 200
    people = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/rejections")).json()["people"]
    assert {p["candidate_name"] for p in people} == {"Asha Testcase", "Chitra Two"}
    assert all(p["message"] is None for p in people)  # deciding tells nobody


async def test_people_it_cannot_decide_are_named_and_the_rest_go_through(client, session_factory) -> None:
    s = await seed(client, session_factory, "bulk2")
    ben, chitra = await person(client, s, "Ben One"), await person(client, s, "Chitra Two")
    await decide(client, ben, "advance")
    await decide(client, chitra, "advance")
    await decide(client, chitra, "offer_made")
    res = (await bulk(client, s, [s["app_id"], ben, chitra], "advance")).json()
    assert [d["candidate_name"] for d in res["decided"]] == ["Asha Testcase"]
    why = {x["candidate_name"]: x["reason"] for x in res["skipped"]}
    assert "already" in why["Ben One"].lower()
    assert "offer" in why["Chitra Two"].lower()  # an offer is never overwritten in a batch


async def test_a_reason_is_needed_and_other_workspaces_are_untouched(client, session_factory) -> None:
    s = await seed(client, session_factory, "bulk3")
    assert (await bulk(client, s, [s["app_id"]], "reject", " ")).status_code == 422
    assert (await bulk(client, s, [s["app_id"]], "hired", "Great")).status_code == 422  # outcomes are one at a time
    await register_user(client, email="x@bulk-intruder.example.com", organization_name="Bulk Intruder")
    assert (await bulk(client, s, [s["app_id"]])).status_code == 404
