"""Problem 9 (recruiter simulation, 17 Dec 2026): closing a role left five undecided
people untold, then said "0 not told yet", and the client's open question vanished.
Closing still decides nothing and emails nobody (D36)."""

from __future__ import annotations

from uuid import UUID

import pytest

from tests.test_candidate_journey import approve, fake_provider, run_send, seed
from tests.test_close_role import add, close, hire
from tests.test_next_steps_api import decide
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.next_step import ClientReply  # noqa: F401  (the shape the question comes from)

WHY = {"outcome": "stopped", "reason": "Budget moved.", "acknowledge_loose_ends": True}


async def role(client, session_factory, org: str) -> dict:
    """Hired, undecided, shortlisted, on hold, rejected and no email address."""
    s = await seed(client, session_factory, org)
    s["bala"] = await add(client, s, "Bala New", "bala@example.com")
    s["chitra"] = await add(client, s, "Chitra Shortlisted", "chitra@example.com")
    s["dev"] = await add(client, s, "Dev Held", "dev.held@example.com")
    s["esha"] = await add(client, s, "Esha Rejected", "esha@example.com")
    await hire(client, s["app_id"])
    await decide(client, s["chitra"], "advance")
    await decide(client, s["dev"], "hold")
    await decide(client, s["esha"], "reject")
    return s


async def told_list(client, s) -> dict[str, dict]:
    people = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/rejections")).json()["people"]
    return {p["candidate_name"]: p for p in people}


async def overview(client, s) -> tuple[dict, dict]:
    body = (await client.get("/v1/next-steps")).json()
    return next(r for r in body["roles"] if r["hiring_goal_id"] == s["goal_id"]), {p["candidate_name"]: p for p in body["people"]}


async def test_closing_drafts_position_filled_emails_when_asked(client, session_factory) -> None:
    s = await role(client, session_factory, "p9a")
    res = await close(client, s, outcome="filled", acknowledge_loose_ends=True, draft_role_closed_emails=True)
    assert res.status_code == 200, res.text
    people = await told_list(client, s)
    for name in ("Bala New", "Chitra Shortlisted", "Dev Held"):
        msg = people[name]["message"]
        assert msg["kind"] == "role_closed" and msg["delivery_state"] == "draft"
        assert "has now been filled" in msg["body"] and "Asha" not in msg["body"]
    assert people["Esha Rejected"]["message"] is None and "Asha Testcase" not in people
    # Nobody was decided on, and each draft is on the recruiter's list.
    left = {a["candidate"]["name"]: a for a in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/applications")).json()}
    assert left["Bala New"]["recruiter_decision"] is None and left["Chitra Shortlisted"]["recruiter_decision"]["action"] == "advance"
    _, waiting = await overview(client, s)
    assert waiting["Bala New"]["next_step"]["kind"] == "message_draft"


async def test_closing_without_the_offer_still_counts_who_was_not_told(client, session_factory) -> None:
    s = await role(client, session_factory, "p9b")
    await close(client, s, **WHY)
    people = await told_list(client, s)
    assert set(people) == {"Bala New", "Chitra Shortlisted", "Dev Held", "Esha Rejected"}
    assert all(p["message"] is None for p in people.values())
    assert people["Bala New"]["role_closed"] is True and people["Esha Rejected"]["role_closed"] is False
    r, waiting = await overview(client, s)
    assert r["not_told"] == 4 and waiting == {}  # counted, never a task (D36)
    app = (await client.get(f"/v1/applications/{s['bala']}")).json()
    assert "haven't been told" in app["next_step"]["label"]

    # They can still be told afterwards, each with the right words.
    drafts = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/rejections/drafts",
                                json={"application_ids": [s["bala"], s["esha"], s["app_id"]]})).json()
    assert {d["kind"] for d in drafts["drafts"]} == {"role_closed", "rejection"}
    assert [x["application_id"] for x in drafts["skipped"]] == [s["app_id"]]  # the person hired
    closed = next(d for d in drafts["drafts"] if d["kind"] == "role_closed")
    assert "no longer hiring for this role" in closed["body"] and "Budget" not in closed["body"]
    assert (await approve(client, closed)).status_code == 200
    provider = await run_send(session_factory, closed["id"])
    assert provider.send_email.await_args.kwargs["to_email"] == "bala@example.com"
    r, _ = await overview(client, s)
    assert r["not_told"] == 3


async def test_nothing_is_drafted_while_the_role_is_open(client, session_factory) -> None:
    s = await role(client, session_factory, "p9c")
    assert set(await told_list(client, s)) == {"Esha Rejected"}
    res = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/rejections/drafts", json={"application_ids": [s["bala"]]})).json()
    assert res["drafts"] == [] and "not progressing first" in res["skipped"][0]["reason"]


@pytest.mark.parametrize("action", ["reject", "offer_made"])
async def test_it_is_not_sent_once_the_recruiter_decided_otherwise(client, session_factory, action) -> None:
    s = await role(client, session_factory, f"p9d{action.replace('_', '')}")
    await close(client, s, **WHY, draft_role_closed_emails=True)
    msg = (await told_list(client, s))["Bala New"]["message"]
    assert (await approve(client, msg)).status_code == 200
    await decide(client, s["bala"], action)
    provider = await run_send(session_factory, msg["id"], fake_provider())
    assert provider.send_email.await_count == 0


async def test_nobody_is_told_twice(client, session_factory) -> None:
    s = await role(client, session_factory, "p9e")
    await close(client, s, **WHY, draft_role_closed_emails=True)
    msg = (await told_list(client, s))["Bala New"]["message"]
    await approve(client, msg)
    await run_send(session_factory, msg["id"])
    await decide(client, s["bala"], "reject")
    res = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/rejections/drafts", json={"application_ids": [s["bala"]]})).json()
    assert res["drafts"] == [] and "already been told" in res["skipped"][0]["reason"]
    assert (await told_list(client, s))["Bala New"]["message"]["kind"] == "role_closed"


async def test_the_clients_open_question_is_named_and_stays(client, session_factory) -> None:
    s = await role(client, session_factory, "p9f")
    async with session_factory() as ss:
        ss.add(AttentionItem(
            organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(s["goal_id"]), application_id=UUID(s["chitra"]), status="open",
            priority="attention", reason="reviewer_question",
            context={"kind": "reviewer_question", "title": "Priya asked: can they join in 30 days?"}))
        await ss.commit()
    ends = {e["kind"]: e for e in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/close-check")).json()["loose_ends"]}
    assert [p["name"] for p in ends["client_question"]["people"]] == ["Chitra Shortlisted"]
    await close(client, s, **WHY)
    _, waiting = await overview(client, s)
    step = waiting["Chitra Shortlisted"]["next_step"]
    assert step["kind"] == "reviewer_question" and step["action"] == "Reply" and "30 days" in step["label"]


async def test_another_workspace_cannot_draft_or_see_them(client, session_factory) -> None:
    from tests.conftest import register_user

    s = await role(client, session_factory, "p9g")
    await close(client, s, **WHY)
    await register_user(client, email="x@p9-intruder.example.com", organization_name="P9 Intruder")
    assert (await client.get(f"/v1/hiring-goals/{s['goal_id']}/rejections")).status_code == 404
    assert (await client.post(f"/v1/hiring-goals/{s['goal_id']}/rejections/drafts",
                              json={"application_ids": [s["bala"]]})).status_code == 404
