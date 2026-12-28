"""B-01 and F-02 over HTTP: one answer everywhere, the Twin's view kept apart
from the recruiter's decision, a fixed number of queries, and tenant scoping."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import event, update

from tests.conftest import register_user
from tests.test_candidate_journey import INTERVIEW, future_slots, seed
from recruiter_ai.communication.email import EmailNotSent
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.journey import Interview


async def twin_says(session_factory, s, app_id, lane, *, decision_type="promising", eligibility="eligible"):
    async with session_factory() as ss:
        d = Decision(
            id=uuid4(), organization_id=UUID(s["org_id"]), application_id=UUID(app_id), hiring_goal_id=UUID(s["goal_id"]),
            decision_type=decision_type, lane=lane, eligibility_status=eligibility, reason="Twin note.", evidence_ids=[],
            requirement_states={}, function_state=None, next_action="none", decision_policy_version="v6", created_by="twin",
            created_at=datetime.now(UTC) - timedelta(minutes=5))
        ss.add(d)
        await ss.flush()
        app = await ss.get(CandidateApplication, UUID(app_id))
        app.current_decision_id, app.current_lane, app.eligibility_status = d.id, lane, eligibility
        await ss.commit()


async def decide(client, app_id, action, reason="Because."):
    res = await client.post(f"/v1/applications/{app_id}/decisions", json={"action": action, "reason": reason})
    assert res.status_code == 201, res.text


async def everywhere(client, s, app_id) -> dict:
    """The next step as the list, the detail and the overview give it: always the same."""
    listed = next(a for a in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/applications")).json() if a["application_id"] == app_id)
    detail = (await client.get(f"/v1/applications/{app_id}")).json()
    assert listed["next_step"] == detail["next_step"]
    over = (await client.get("/v1/next-steps")).json()
    mine = [p for p in over["people"] if p["application_id"] == app_id]
    if listed["next_step"]["who"] in ("nobody", "twin"):  # nobody to chase
        assert mine == []
    else:
        assert mine[0]["next_step"] == listed["next_step"]
    role = next(r for r in over["roles"] if r["hiring_goal_id"] == s["goal_id"])
    assert role["needs_you"] == sum(1 for p in over["people"] if p["hiring_goal_id"] == s["goal_id"] and p["next_step"]["who"] == "you")
    return listed


async def test_an_override_reads_the_right_way_round(client, session_factory) -> None:
    s = await seed(client, session_factory, "ns1")
    await twin_says(session_factory, s, s["app_id"], "3", decision_type="not_relevant", eligibility="ineligible")
    await decide(client, s["app_id"], "advance", "Spoke to them; they ran it.")
    a = await everywhere(client, s, s["app_id"])
    assert a["twin_lane"] == "3" and a["twin_judgment"] == "not_relevant"
    assert a["recruiter_decision"]["action"] == "advance" and a["recruiter_decision"]["label"] == "Shortlisted"
    assert a["recruiter_decision"]["reason"] == "Spoke to them; they ran it." and a["recruiter_decision"]["by"] == "Rina Recruiter"
    assert a["next_step"]["phase"] == "shortlisted" and a["stage_label"] == "Shortlisted by You"
    detail = (await client.get(f"/v1/applications/{s['app_id']}")).json()
    assert detail["twin_lane"] == "3" and detail["recruiter_decision"] == a["recruiter_decision"]


async def test_the_whole_journey_moves_the_next_step(client, session_factory) -> None:
    s = await seed(client, session_factory, "ns2")
    app_id = s["app_id"]
    await twin_says(session_factory, s, app_id, "1")
    assert (await everywhere(client, s, app_id))["next_step"]["kind"] == "decide"
    await decide(client, app_id, "advance")
    assert (await everywhere(client, s, app_id))["next_step"]["kind"] == "schedule"
    iv = (await client.post(f"/v1/applications/{app_id}/interviews", json={**INTERVIEW, "slots": future_slots()})).json()["interview"]
    assert (await everywhere(client, s, app_id))["next_step"]["kind"] == "send_invitation"
    await client.post(f"/v1/interviews/{iv['id']}/confirm", json={"slot_start": iv["slots"][0]["start"]})
    booked = await everywhere(client, s, app_id)
    assert booked["next_step"]["kind"] == "interview_booked" and "Dev Interviewer" in booked["next_step"]["label"]
    async with session_factory() as ss:
        await ss.execute(update(Interview).where(Interview.id == UUID(iv["id"])).values(confirmed_start=datetime.now(UTC) - timedelta(hours=1)))
        await ss.commit()
    assert (await everywhere(client, s, app_id))["next_step"]["who"] == "interviewer"
    res = await client.post(f"/v1/applications/{app_id}/feedback", json={
        "interview_id": iv["id"], "interviewer_name": "Dev", "interview_type": "Technical", "recommendation": "recommend",
        "strengths": "Clear.", "submit": True})
    assert res.status_code == 201, res.text
    assert (await everywhere(client, s, app_id))["next_step"]["phase"] == "deciding"
    await decide(client, app_id, "offer_made")
    assert (await everywhere(client, s, app_id))["next_step"]["kind"] == "offer_answer"
    await decide(client, app_id, "hired")
    assert (await everywhere(client, s, app_id))["next_step"]["phase"] == "hired"


async def test_a_failed_candidate_email_needs_you(client, session_factory) -> None:
    """F-27"""
    from tests.test_candidate_journey import approve, fake_provider, run_send

    s = await seed(client, session_factory, "ns3")
    await decide(client, s["app_id"], "reject")
    draft = (await client.post(f"/v1/applications/{s['app_id']}/messages/rejection")).json()
    assert (await everywhere(client, s, s["app_id"]))["next_step"]["kind"] == "message_draft"
    await approve(client, draft)
    await run_send(session_factory, draft["id"], fake_provider(side_effect=EmailNotSent("bad address")))
    failed = await everywhere(client, s, s["app_id"])
    assert failed["next_step"]["kind"] == "message_failed" and "rejection email" in failed["next_step"]["label"]
    await client.post(f"/v1/messages/{draft['id']}/send")
    await run_send(session_factory, draft["id"])
    assert (await everywhere(client, s, s["app_id"]))["next_step"]["kind"] == "done"


async def test_many_people_take_the_same_number_of_queries(client, session_factory) -> None:
    s = await seed(client, session_factory, "ns4")
    engine = session_factory.kw["bind"].sync_engine
    counts = []

    async def measure():
        n = 0

        def on_exec(*_a):
            nonlocal n
            n += 1

        event.listen(engine, "before_cursor_execute", on_exec)
        try:
            assert (await client.get("/v1/next-steps")).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", on_exec)
        counts.append(n)

    await measure()
    for i in range(6):
        app_id = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": f"P {i}", "email": f"p{i}@example.com"})).json()["application_id"]
        await decide(client, app_id, "advance")
        await client.post(f"/v1/applications/{app_id}/interviews", json={**INTERVIEW, "slots": future_slots()})
    await measure()
    assert counts[0] == counts[1], counts


async def test_another_workspace_sees_nothing(client, session_factory) -> None:
    s = await seed(client, session_factory, "ns5")
    await decide(client, s["app_id"], "advance")
    await register_user(client, email="x@ns5other.example.com", organization_name="ns5other")
    over = (await client.get("/v1/next-steps")).json()
    assert over["people"] == [] and over["roles"] == []


async def test_someone_not_told_is_counted_even_when_something_else_comes_first(client, session_factory) -> None:
    s = await seed(client, session_factory, "ns9")
    await client.post(f"/v1/applications/{s['app_id']}/interviews", json={**INTERVIEW, "slots": future_slots()})
    [iv] = (await client.get(f"/v1/applications/{s['app_id']}/interviews")).json()
    await client.post(f"/v1/interviews/{iv['id']}/confirm", json={"slot_start": iv["slots"][0]["start"]})
    await decide(client, s["app_id"], "reject")
    home = (await client.get("/v1/next-steps")).json()
    assert home["people"][0]["next_step"]["kind"] == "cancel_interview"
    assert home["roles"][0]["not_told"] == 1


async def test_needs_you_follows_the_list_order_among_people_waiting_for_the_same_thing(client, session_factory) -> None:
    """D42: Home and the role page put the stronger of two undecided people first,
    as the candidate list does, even when the weaker one arrived first."""
    s = await seed(client, session_factory, "ns42")
    add = lambda name: client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": name, "email": f"{name.split()[0].lower()}@example.com"})  # noqa: E731
    weak = (await add("Early Weak")).json()["application_id"]
    strong = (await add("Late Strong")).json()["application_id"]
    await twin_says(session_factory, s, weak, "4", decision_type="review")
    await twin_says(session_factory, s, strong, "1")
    for path in ("/v1/next-steps", f"/v1/next-steps?hiring_goal_id={s['goal_id']}"):
        people = [p for p in (await client.get(path)).json()["people"] if p["next_step"]["kind"] == "decide"]
        order = [p["application_id"] for p in people]
        assert order.index(strong) < order.index(weak), people
