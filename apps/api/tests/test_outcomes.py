"""B-02: offers, withdrawals and hires are recorded like every other decision
(reason, timeline, undo), and a fresh Twin read never replaces a recruiter's
decision."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select

from tests.test_recruiter_control import _d, _seed
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.twin_run import TimelineEvent


async def act(client, s, action, reason="Because."):
    return await client.post(_d(s), json={"action": action, "reason": reason})


async def label(client, s) -> str:
    return (await client.get(f"/v1/applications/{s['app_id']}")).json()["stage_label"]


async def test_a_hire_is_recorded_step_by_step(client, session_factory) -> None:
    s = await _seed(client, session_factory, "out1")
    assert (await act(client, s, "advance")).status_code == 201
    for action, shown in (("offer_made", "Offer made"), ("offer_accepted", "Offer accepted"), ("hired", "Hired")):
        res = await act(client, s, action, reason="")
        assert res.status_code == 201, res.text
        assert res.json()["action"] == action and res.json()["undoable"]
        assert await label(client, s) == shown
    async with session_factory() as ss:
        events = (await ss.execute(select(TimelineEvent).where(TimelineEvent.application_id == s["app_id"]))).scalars().all()
    by_title = {e.title: e for e in events}
    assert {"Offer Made", "Offer Accepted", "Hired"} <= set(by_title)
    # An outcome is a fact about the candidate, not a disagreement with the Twin.
    assert by_title["Hired"].event_data["override"] is False


async def test_the_candidate_can_say_no(client, session_factory) -> None:
    s = await _seed(client, session_factory, "out2")
    await act(client, s, "advance")
    await act(client, s, "offer_made")
    assert (await act(client, s, "offer_declined", reason="")).status_code == 422  # why they declined is worth keeping
    assert (await act(client, s, "offer_declined", reason="Took another offer.")).status_code == 201
    assert await label(client, s) == "Offer declined"
    t = await _seed(client, session_factory, "out3")
    assert (await act(client, t, "withdrew", reason="Relocating.")).status_code == 201
    assert await label(client, t) == "Withdrew"


async def test_an_offer_answer_needs_an_offer(client, session_factory) -> None:
    s = await _seed(client, session_factory, "out4")
    for action in ("offer_accepted", "offer_declined", "hired"):
        res = await act(client, s, action, reason="No offer yet.")
        assert res.status_code == 409 and "offer" in res.json()["error"]["message"].lower()


async def test_a_hired_person_cannot_be_rejected_by_mistake(client, session_factory) -> None:
    s = await _seed(client, session_factory, "out5")
    for a in ("advance", "offer_made", "hired"):
        assert (await act(client, s, a)).status_code == 201
    assert (await act(client, s, "reject")).status_code == 409
    assert (await act(client, s, "withdrew", reason="Did not join.")).status_code == 201


async def test_undo_returns_to_the_step_before(client, session_factory) -> None:
    s = await _seed(client, session_factory, "out6")
    await act(client, s, "advance")
    made = (await act(client, s, "offer_made")).json()
    res = await client.post(f"{_d(s)}/{made['id']}/undo")
    assert res.status_code == 200
    # The step before was the recruiter's own shortlist, and it still reads as theirs.
    assert await label(client, s) == "Shortlisted by You"
    assert (await act(client, s, "offer_made")).status_code == 201


async def _new_twin_read(session_factory, s, *, lane="3"):
    from recruiter_ai.domain.recruiter_decisions import stand_twin_decision

    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, s["app_id"])
        d = Decision(
            id=uuid4(), organization_id=s["org_id"], application_id=s["app_id"], hiring_goal_id=s["goal_id"],
            decision_type="not_relevant", lane=lane, eligibility_status="ineligible", reason="Second read.",
            evidence_ids=[], requirement_states={}, function_state=None, next_action="none",
            decision_policy_version="v6", created_by="twin", created_at=datetime.now(UTC),
        )
        ss.add(d)
        await ss.flush()
        stands = await stand_twin_decision(ss, app, d)
        await ss.commit()
        return d.id, stands


async def test_a_new_twin_read_never_replaces_a_recruiter_decision(client, session_factory) -> None:
    s = await _seed(client, session_factory, "out7")
    mine = (await act(client, s, "advance")).json()
    twin_id, stands = await _new_twin_read(session_factory, s)
    assert stands is False
    assert await label(client, s) == "Shortlisted by You"
    # Undo then goes to the newest read, not the one it replaced.
    assert (await client.post(f"{_d(s)}/{mine['id']}/undo")).status_code == 200
    current = [d for d in (await client.get(_d(s))).json() if d["is_current"]]
    assert current[0]["reason"] == "Second read." and current[0]["action"] is None
    assert twin_id


async def test_a_new_twin_read_stands_when_nobody_has_decided(client, session_factory) -> None:
    s = await _seed(client, session_factory, "out8")
    twin_id, stands = await _new_twin_read(session_factory, s)
    assert stands is True
    async with session_factory() as ss:
        assert (await ss.get(CandidateApplication, s["app_id"])).current_decision_id == twin_id
