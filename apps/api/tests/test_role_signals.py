"""B-18 role health and B-13 learning from overrides. Counting only: one
sentence when something is off, nothing when it isn't, and no change to the
criteria unless the recruiter says so."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, update

from tests.test_candidate_journey import fake_provider, seed
from tests.test_role_editing import live_job
from tests.test_role_review import advance
from recruiter_ai.communication import notifications
from recruiter_ai.domain.models.evidence import Decision, RequirementJudgment
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.domain.models.twin_run import TwinRun


async def people(client, session_factory, s, n: int, *, state="unknown", lane="4", days_ago=0) -> list[str]:
    """n people the Twin has read, judged `state` on the must-have."""
    ids = []
    for i in range(n):
        res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": f"Person {uuid4().hex[:6]}", "email": f"{uuid4().hex[:8]}@example.com"})
        ids.append(res.json()["application_id"])
    async with session_factory() as ss:
        req = (await ss.execute(select(Requirement).where(Requirement.hiring_goal_id == UUID(s["goal_id"])))).scalars().first()
        for app_id in ids:
            org = {"organization_id": UUID(s["org_id"]), "application_id": UUID(app_id)}
            run = TwinRun(id=uuid4(), **org, status="completed", runtime_version="t", model_config_version="t", prompt_version="t", context_snapshot={})
            ss.add(run)
            await ss.flush()
            at = datetime.now(UTC) - timedelta(days=days_ago)
            ss.add(RequirementJudgment(id=uuid4(), **org, requirement_id=req.id, twin_run_id=run.id, state=state, evidence_ids=[], reason="r", unknowns=[], contradictions=[]))
            ss.add(Decision(id=uuid4(), **org, hiring_goal_id=UUID(s["goal_id"]), decision_type="x", lane=lane, reason="r", next_action="x",
                            eligibility_status="pending", evidence_ids=[], requirement_states={}, decision_policy_version="t",
                            created_by="twin", created_at=at))
        await ss.commit()
    return ids


async def live_since(session_factory, s, days: int) -> None:
    await live_job(session_factory, s)
    async with session_factory() as ss:
        await ss.execute(update(PublicJob).values(published_at=datetime.now(UTC) - timedelta(days=days)))
        await ss.commit()


async def signals(client, s) -> dict:
    res = await client.get("/v1/role-signals")
    assert res.status_code == 200, res.text
    return res.json().get(s["goal_id"], {"health": None, "suggestion": None})


async def test_a_role_nobody_applied_to(client, session_factory) -> None:
    s = await seed(client, session_factory, "sig1")
    # `seed` adds one person, so this role has had an applicant; a second one hasn't.
    await live_since(session_factory, s, 9)
    assert (await signals(client, s))["health"] is None
    empty = (await client.post("/v1/hiring-goals", json={"title": "Designer", "description_raw": "R."})).json()["id"]
    async with session_factory() as ss:
        (await ss.get(HiringGoal, UUID(empty))).status = "published"
        await ss.commit()
    await live_since(session_factory, {**s, "goal_id": empty}, 9)
    health = (await client.get("/v1/role-signals")).json()[empty]["health"]
    assert health == {"kind": "no_applicants", "text": "Open for 9 days and nobody has applied yet.", "action": "share"}


async def test_the_warning_is_emailed_once(client, session_factory, settings) -> None:
    s = await seed(client, session_factory, "sig6")
    await live_since(session_factory, s, 6)
    await people(client, session_factory, s, 6)
    start = datetime.now(UTC)
    texts = []
    for hours in (0, 23, 46, 69):
        provider = fake_provider()
        await notifications.run(session_factory, settings, provider=provider, now=start + timedelta(hours=hours))
        texts += [c.kwargs["text"] for c in provider.send_email.await_args_list]
    assert sum("No strong match" in t for t in texts) == 1


async def test_no_strong_match_names_what_people_miss(client, session_factory) -> None:
    s = await seed(client, session_factory, "sig2")
    await live_since(session_factory, s, 10)
    await people(client, session_factory, s, 4)
    assert (await signals(client, s))["health"] is None  # too few to say anything
    await people(client, session_factory, s, 2, state="supported")
    health = (await signals(client, s))["health"]
    assert health["text"] == "No strong match in 10 days. 4 of 6 people don't show Python."
    assert health["kind"] == "no_strong_match" and health["action"] == "edit_criteria"
    await people(client, session_factory, s, 1, state="supported", lane="1", days_ago=2)
    assert (await signals(client, s))["health"] is None


async def test_the_recruiter_can_switch_the_warning_off(client, session_factory) -> None:
    s = await seed(client, session_factory, "sig3")
    await live_since(session_factory, s, 10)
    await people(client, session_factory, s, 6)
    assert (await signals(client, s))["health"]
    await client.put("/v1/settings/working-agreements", json={"warn_no_strong_match": False})
    assert (await signals(client, s))["health"] is None


async def test_several_overrides_become_one_question(client, session_factory) -> None:
    s = await seed(client, session_factory, "sig4")
    async with session_factory() as ss:
        ss.add(Requirement(organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(s["goal_id"]), version=1, name="SQL", description="SQL",
                           importance="must_have", type="skill", source="recruiter", confirmation_state="confirmed"))
        await ss.commit()
    ids = await people(client, session_factory, s, 3)
    await advance(client, s, *ids[:2])
    assert (await signals(client, s))["suggestion"] is None
    await advance(client, s, ids[2])
    sug = (await signals(client, s))["suggestion"]
    assert sug["text"] == "You've shortlisted 3 people whose resume doesn't show Python. Make it a nice-to-have?"
    before = {r["name"]: r["importance"] for r in (await client.get(f"/v1/hiring-goals/{s['goal_id']}")).json()["requirements"]}
    assert before["Python"] == "must_have"  # nothing changes by itself
    url = f"/v1/hiring-goals/{s['goal_id']}/suggestions/{sug['requirement_id']}"
    assert (await client.post(url, json={"accept": True})).status_code == 200
    after = {r["name"]: r["importance"] for r in (await client.get(f"/v1/hiring-goals/{s['goal_id']}")).json()["requirements"]}
    assert after == {"Python": "nice_to_have", "SQL": "must_have"}
    assert (await signals(client, s))["suggestion"] is None


async def test_no_thanks_is_remembered(client, session_factory) -> None:
    s = await seed(client, session_factory, "sig5")
    await advance(client, s, *(await people(client, session_factory, s, 3)))
    sug = (await signals(client, s))["suggestion"]
    # The only must-have can't be given up, so that isn't offered.
    assert sug is None
    async with session_factory() as ss:
        ss.add(Requirement(organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(s["goal_id"]), version=1, name="SQL", description="SQL",
                           importance="must_have", type="skill", source="recruiter", confirmation_state="confirmed"))
        await ss.commit()
    sug = (await signals(client, s))["suggestion"]
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/suggestions/{sug['requirement_id']}", json={"accept": False})
    assert res.status_code == 200 and (await signals(client, s))["suggestion"] is None
    assert (await client.post(f"/v1/hiring-goals/{s['goal_id']}/suggestions/{uuid4()}", json={"accept": True})).status_code == 404
