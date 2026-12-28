"""Problem 11 (recruiter simulation, 17 Dec 2026): rejected people stayed under
"Needs you" because of a screening question nobody had approved. Ending someone's
process now withdraws the unsent question; undoing that brings it back unapproved."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from tests.test_screening_approval import _approve, _base, _comm, _open_items, _seed
from recruiter_ai.communication import tasks as tasks_module
from recruiter_ai.domain.models.investigation import InvestigationCommunication
from recruiter_ai.domain.models.twin_run import TimelineEvent


async def decide(client, s, action: str) -> dict:
    res = await client.post(f"/v1/applications/{s['app_id']}/decisions", json={"action": action, "reason": "Needs more Go."})
    assert res.status_code == 201, res.text
    return res.json()


async def step(client, s) -> dict:
    return (await client.get(f"/v1/applications/{s['app_id']}")).json()["next_step"]


@pytest.mark.parametrize("action", ["reject", "withdrew"])
async def test_ending_their_process_removes_the_question(client, session_factory, action) -> None:
    s = await _seed(client, session_factory, org=f"P11 {action}")
    assert (await step(client, s))["kind"] == "screening_approval"
    await decide(client, s, action)

    assert await _open_items(session_factory, s["app_id"]) == []
    assert (await step(client, s))["who"] == "nobody"
    assert (await client.get("/v1/attention")).json() == []
    shown = (await client.get(_base(s))).json()[0]
    assert shown["delivery_state"] == "declined"
    assert (await _approve(client, s)).status_code == 409  # and it can't go out by accident
    async with session_factory() as ss:
        why = (await ss.execute(select(TimelineEvent.why).where(
            TimelineEvent.application_id == s["app_id"], TimelineEvent.title == "Screening Question Withdrawn"))).scalar_one()
    assert "was not contacted" in why


@pytest.mark.parametrize("action", ["advance", "hold"])
async def test_other_decisions_leave_the_question_to_the_recruiter(client, session_factory, action) -> None:
    s = await _seed(client, session_factory, org=f"P11 keep {action}")
    await decide(client, s, action)
    assert [i.context["kind"] for i in await _open_items(session_factory, s["app_id"])] == ["screening_approval"]
    assert (await client.get(_base(s))).json()[0]["delivery_state"] == "awaiting_approval"


async def test_undo_brings_it_back_still_unapproved(client, session_factory) -> None:
    s = await _seed(client, session_factory, org="P11 undo")
    d = await decide(client, s, "reject")
    assert (await client.post(f"/v1/applications/{s['app_id']}/decisions/{d['id']}/undo")).status_code == 200
    assert (await step(client, s))["kind"] == "screening_approval"
    shown = (await client.get(_base(s))).json()[0]
    assert shown["delivery_state"] == "awaiting_approval" and shown["declined_at"] is None
    assert (await _approve(client, s)).status_code == 200


async def test_undo_does_not_revive_a_question_the_recruiter_declined(client, session_factory) -> None:
    s = await _seed(client, session_factory, org="P11 declined")
    await client.post(f"{_base(s)}/{s['comm_id']}/decline")
    d = await decide(client, s, "reject")
    await client.post(f"/v1/applications/{s['app_id']}/decisions/{d['id']}/undo")
    assert (await client.get(_base(s))).json()[0]["delivery_state"] == "declined"


async def test_an_approved_question_that_has_not_gone_out_never_does(client, session_factory) -> None:
    s = await _seed(client, session_factory, org="P11 approved")
    assert (await _approve(client, s)).status_code == 200
    d = await decide(client, s, "reject")
    await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
    assert (await _comm(session_factory, s["comm_id"])).status == "declined"
    # The earlier approval does not come back with undo: it is asked for again.
    await client.post(f"/v1/applications/{s['app_id']}/decisions/{d['id']}/undo")
    comm = await _comm(session_factory, s["comm_id"])
    assert comm.status == "pending_approval" and comm.approved_at is None


async def test_a_question_already_sent_is_left_alone(client, session_factory) -> None:
    s = await _seed(client, session_factory, org="P11 sent")
    async with session_factory() as ss:
        (await ss.get(InvestigationCommunication, s["comm_id"])).status = "sent"
        await ss.commit()
    await decide(client, s, "reject")
    assert (await _comm(session_factory, s["comm_id"])).status == "sent"
