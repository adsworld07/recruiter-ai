"""G-05: recruiter decisions with reasons, overrides, 72 h undo, attention list.
Rejection is internal only: nothing is sent to the candidate (D1)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

from sqlalchemy import func, select

from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication
from recruiter_ai.domain.models.twin_run import TimelineEvent

from tests.conftest import register_user

TWIN_REASON = "Twin: strong Python evidence; PostgreSQL ownership unclear."


async def _seed(client, session_factory, org: str, *, twin_lane: str = "2") -> dict:
    user = await register_user(client, email=f"r@{org}.example.com", organization_name=org)
    org_id = UUID(user["organization_id"])
    goal_id = UUID((await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "R."})).json()["id"])
    async with session_factory() as session:
        (await session.get(HiringGoal, goal_id)).status = "published"
        await session.commit()
    res = await client.post(f"/v1/hiring-goals/{goal_id}/candidates", json={"name": "Asha Testcase", "email": "asha@example.com"})
    app_id = UUID(res.json()["application_id"])
    async with session_factory() as session:
        twin = Decision(
            id=uuid4(), organization_id=org_id, application_id=app_id, hiring_goal_id=goal_id,
            decision_type="needs_investigation", lane=twin_lane, eligibility_status="pending", reason=TWIN_REASON,
            evidence_ids=[], requirement_states={}, function_state={"function_match": "known_match"},
            next_action="investigate", decision_policy_version="v3-j3", created_by="twin",
            created_at=datetime.now(UTC) - timedelta(minutes=5),
        )
        session.add(twin)
        await session.flush()
        app = await session.get(CandidateApplication, app_id)
        app.current_decision_id, app.current_lane, app.waiting_for = twin.id, twin_lane, "recruiter"
        session.add_all([
            AttentionItem(id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id, status="open",
                          priority="attention", reason="Ambiguous candidate", context={"title": "Unable to resolve uncertainty"}),
            AttentionItem(id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id, status="open",
                          priority="attention", reason="screening_approval_required",
                          context={"kind": "screening_approval", "title": "Approve screening question"}),
        ])
        await session.commit()
    return {"org_id": org_id, "goal_id": goal_id, "app_id": app_id, "twin_id": twin.id}


def _d(s):
    return f"/v1/applications/{s['app_id']}/decisions"


async def test_advance_records_reason_override_and_missed_evidence(client, session_factory) -> None:
    s = await _seed(client, session_factory, "advanceorg")
    res = await client.post(_d(s), json={
        "action": "advance", "reason": "Owned PostgreSQL at Northwind (confirmed by phone).",
        "missed": [{"note": "Twin missed the PostgreSQL ownership in the second role."}],
    })
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["by"] == "recruiter" and body["action"] == "advance" and body["lane"] == "1" and body["undoable"]

    app = (await client.get(f"/v1/applications/{s['app_id']}")).json()
    assert app["stage_label"] == "Shortlisted by You"
    async with session_factory() as session:
        event = (await session.execute(
            select(TimelineEvent).where(TimelineEvent.application_id == s["app_id"], TimelineEvent.title == "Shortlisted")
        )).scalar_one()
        items = (await session.execute(select(AttentionItem).where(AttentionItem.application_id == s["app_id"]))).scalars().all()
    assert event.event_data["override"] is True and event.event_data["twin_lane"] == "2"
    assert event.event_data["missed"][0]["note"].startswith("Twin missed")
    # F-18: what they wrote is shown on the timeline, not only stored.
    assert "What I missed: Twin missed the PostgreSQL ownership in the second role." in event.why
    status = {i.reason: i.status for i in items}
    assert status["Ambiguous candidate"] == "resolved"  # answered by the decision
    assert status["screening_approval_required"] == "open"  # needs explicit approve/decline (T4)

    # The Twin's assessment stays attributed to the Twin.
    judgment = (await client.get(f"/v1/applications/{s['app_id']}/judgment")).json()
    assert judgment["recruiter_decision"]["reason"].startswith("Owned PostgreSQL")
    assert "Owned PostgreSQL" not in str(judgment["summary"])


async def test_reason_is_required(client, session_factory) -> None:
    s = await _seed(client, session_factory, "reasonorg")
    assert (await client.post(_d(s), json={"action": "hold", "reason": ""})).status_code == 422
    assert (await client.post(_d(s), json={"action": "hold"})).status_code == 422
    assert (await client.post(_d(s), json={"action": "promote", "reason": "valid reason"})).status_code == 422


async def test_reject_is_internal_only(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, "rejectorg")
    app.state.arq_pool = AsyncMock()
    res = await client.post(_d(s), json={"action": "reject", "reason": "Needs on-site; candidate is remote only."})
    assert res.status_code == 201
    assert (await client.get(f"/v1/applications/{s['app_id']}")).json()["stage_label"] == "Not Progressing"
    app.state.arq_pool.enqueue_job.assert_not_called()
    async with session_factory() as session:
        invs = (await session.execute(select(func.count()).select_from(Investigation).where(Investigation.application_id == s["app_id"]))).scalar_one()
        comms = (await session.execute(select(func.count()).select_from(InvestigationCommunication))).scalar_one()
    assert invs == 0 and comms == 0  # nothing created to contact the candidate


async def test_undo_restores_previous_state_append_only(client, session_factory) -> None:
    s = await _seed(client, session_factory, "undoorg")
    decided = (await client.post(_d(s), json={"action": "hold", "reason": "Waiting for budget approval."})).json()
    undone = await client.post(f"{_d(s)}/{decided['id']}/undo")
    assert undone.status_code == 200, undone.text
    current = undone.json()["current_decision"]
    assert current["lane"] == "2" and current["reason"] == TWIN_REASON and current["is_undo_restore"]
    history = (await client.get(_d(s))).json()
    assert len(history) == 3  # twin, recruiter hold, restore: nothing deleted
    # The restore itself cannot be "undone" again; the recruiter decides anew instead.
    assert (await client.post(f"{_d(s)}/{current['id']}/undo")).status_code == 409


async def test_undoing_the_only_decision_clears_it_everywhere(client, session_factory) -> None:
    """Undoing a candidate's first and only decision leaves no current decision.
    The candidate page and the judgment must not keep showing the undone one."""
    await register_user(client, email="r@onlyundo.example.com", organization_name="onlyundo")
    goal_id = UUID((await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "R."})).json()["id"])
    async with session_factory() as session:
        (await session.get(HiringGoal, goal_id)).status = "published"
        await session.commit()
    app_id = (await client.post(f"/v1/hiring-goals/{goal_id}/candidates", json={"name": "Ravi Testcase", "email": "ravi@example.com"})).json()["application_id"]
    decided = (await client.post(f"/v1/applications/{app_id}/decisions", json={"action": "reject", "reason": "Needs on-site."})).json()
    assert (await client.get(f"/v1/applications/{app_id}")).json()["stage_label"] == "Not Progressing"

    undone = await client.post(f"/v1/applications/{app_id}/decisions/{decided['id']}/undo")
    assert undone.status_code == 200 and undone.json()["current_decision"] is None

    after = (await client.get(f"/v1/applications/{app_id}")).json()
    assert after["stage_label"] != "Not Progressing" and after["shortlisting_status"] != "not_shortlisted"
    judgment = (await client.get(f"/v1/applications/{app_id}/judgment")).json()
    assert not judgment.get("recruiter_decision")


async def test_undo_window_is_72_hours(client, session_factory) -> None:
    s = await _seed(client, session_factory, "windoworg")
    decided = (await client.post(_d(s), json={"action": "advance", "reason": "Strong portfolio."})).json()
    async with session_factory() as session:
        d = await session.get(Decision, UUID(decided["id"]))
        d.created_at = datetime.now(UTC) - timedelta(hours=73)
        await session.commit()
    assert (await client.post(f"{_d(s)}/{decided['id']}/undo")).status_code == 409


async def test_attention_list_and_resolve(client, session_factory) -> None:
    s = await _seed(client, session_factory, "attentionorg")
    items = (await client.get("/v1/attention", params={"hiring_goal_id": str(s["goal_id"])})).json()
    assert {i["kind"] for i in items} == {"Ambiguous candidate", "screening_approval"}
    assert all(i["candidate_name"] == "Asha Testcase" for i in items)
    ambiguous = next(i for i in items if i["kind"] == "Ambiguous candidate")
    screening = next(i for i in items if i["kind"] == "screening_approval")
    assert screening["resolvable_here"] is False
    assert (await client.post(f"/v1/attention/{screening['id']}/resolve", json={"note": "x"})).status_code == 409
    ok = await client.post(f"/v1/attention/{ambiguous['id']}/resolve", json={"note": "Reviewed; leaving as is."})
    assert ok.status_code == 200
    assert (await client.post(f"/v1/attention/{ambiguous['id']}/resolve", json={"note": "again"})).status_code == 409
    remaining = (await client.get("/v1/attention", params={"hiring_goal_id": str(s["goal_id"])})).json()
    assert [i["kind"] for i in remaining] == ["screening_approval"]


async def test_cross_tenant_access_is_404(client, session_factory) -> None:
    s = await _seed(client, session_factory, "ownerorg")
    items = (await client.get("/v1/attention")).json()
    await register_user(client, email="x@intruderorg.example.com", organization_name="Intruder Org G05")
    assert (await client.get(_d(s))).status_code == 404
    assert (await client.post(_d(s), json={"action": "advance", "reason": "takeover"})).status_code == 404
    assert (await client.post(f"{_d(s)}/{s['twin_id']}/undo")).status_code == 404
    assert (await client.get("/v1/attention")).json() == []
    assert (await client.post(f"/v1/attention/{items[0]['id']}/resolve", json={"note": "x"})).status_code == 404
