"""Regression tests for the recruiter run of 23 December 2026: decisions and what
they say (findings 90, 102)."""

from __future__ import annotations

from tests.test_candidate_journey import seed
from tests.test_e2e_findings import _card
from tests.test_interview_set import approve_set, book, choose
from tests.test_candidate_journey import run_send


async def decide(client, s, action: str, reason: str = ""):
    return await client.post(f"/v1/applications/{s['app_id']}/decisions", json={"action": action, "reason": reason})


async def test_102_a_chat_card_with_no_reason_takes_the_one_typed_on_it(client, session_factory) -> None:
    s = await seed(client, session_factory, "why1")
    url = f"/v1/hiring-goals/{s['goal_id']}/search-room/twin/actions/execute"
    card = await _card(client, session_factory, s, action_type="update_stage", action_payload={"action": "advance", "reason": ""})
    # Only the missing reason is taken from the screen: the action stays what the card showed.
    typed = {**card["body"], "action_payload": {"action": "reject", "reason": "Two years over target"}}
    decision = (await client.post(url, json=typed)).json()["decision"]
    assert (decision["action"], decision["reason"]) == ("advance", "Two years over target")


async def test_102_with_no_reason_at_all_the_record_says_so(client, session_factory) -> None:
    s = await seed(client, session_factory, "why2")
    url = f"/v1/hiring-goals/{s['goal_id']}/search-room/twin/actions/execute"
    card = await _card(client, session_factory, s, action_type="update_stage", action_payload={"action": "hold", "reason": ""})
    decision = (await client.post(url, json=card["body"])).json()["decision"]
    assert decision["reason"] == "Decided in Ask your Twin. No reason was given."


async def test_90_an_offer_mentions_the_interview_still_booked(client, session_factory) -> None:
    s = await seed(client, session_factory, "offerbooked")
    created = await book(client, s)
    await approve_set(client, created)
    await run_send(session_factory, created["invitation"]["id"])
    await choose(client, created)
    assert (await decide(client, s, "advance", "Strong")).json()["notice"] is None
    notice = (await decide(client, s, "offer_made")).json()["notice"]
    assert notice.startswith("Their interview on ") and notice.endswith("is still booked. Cancel it under Interviews if it isn't needed.")


async def test_90_with_nothing_booked_an_offer_says_nothing_more(client, session_factory) -> None:
    s = await seed(client, session_factory, "offerplain")
    await decide(client, s, "advance", "Strong")
    assert (await decide(client, s, "offer_made")).json()["notice"] is None
