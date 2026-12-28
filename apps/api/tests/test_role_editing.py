"""B-03: a live role can be corrected. The job text, the criteria, and a copy
of the role to start the next one. F-08: what the recruiter said about place,
work mode and pay reaches the job page, and can be cleared again."""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import select

from tests.conftest import register_user
from tests.test_candidate_journey import seed
from tests.test_next_steps_api import decide, twin_says
from recruiter_ai.domain.models.evidence import CandidateEvidence, RequirementJudgment
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.domain.models.ideal_candidates import CandidateCharacteristic, IdealCandidate
from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.domain.models.twin_run import TwinRun
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.twin.search_room.ranking import status_label
from recruiter_ai.twin.search_room.tools import get_candidate_evaluation, get_candidate_statistics, get_hiring_bar, load_pool


async def live_job(session_factory, s) -> str:
    async with session_factory() as ss:
        ss.add(PublicJob(organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(s["goal_id"]), slug=f"be-{uuid4().hex[:8]}",
                         public_token=uuid4().hex, public_title="Backend Engineer", public_description="Build things.",
                         location="Pune", status="published"))
        await ss.commit()
        return (await ss.execute(select(PublicJob.slug).where(PublicJob.hiring_goal_id == UUID(s["goal_id"])))).scalar_one()


async def criteria(client, s) -> list[dict]:
    return (await client.get(f"/v1/hiring-goals/{s['goal_id']}")).json()["requirements"]


async def save(client, s, items, **extra):
    return await client.put(f"/v1/hiring-goals/{s['goal_id']}/criteria", json={"criteria": items, **extra})


async def test_the_live_job_page_can_be_corrected_and_cleared(client, session_factory) -> None:
    s = await seed(client, session_factory, "edit1")
    slug = await live_job(session_factory, s)
    url = f"/v1/hiring-goals/{s['goal_id']}/public-job"
    res = await client.patch(url, json={"public_title": "Senior Backend Engineer", "work_mode": "hybrid",
                                        "employment_type": "full_time", "pay": "₹30–40 lakh a year", "location": None})
    assert res.status_code == 200, res.text
    assert res.json()["title"] == "Senior Backend Engineer"
    page = (await client.get(f"/v1/public/jobs/{slug}")).json()  # the same link
    assert page["public_title"] == "Senior Backend Engineer" and page["work_mode"] == "hybrid"
    assert page["pay"] == "₹30–40 lakh a year" and page["location"] is None
    assert page["public_description"] == "Build things."
    for blank in ({"public_title": "  "}, {"public_description": ""}):
        assert (await client.patch(url, json=blank)).status_code == 422


async def test_a_place_the_recruiter_mentioned_is_the_default(client, session_factory) -> None:
    s = await seed(client, session_factory, "edit2")
    async with session_factory() as ss:
        goal = await ss.get(HiringGoal, UUID(s["goal_id"]))
        goal.status = "job_drafted"
        role = (await ss.execute(select(Role).where(Role.hiring_goal_id == goal.id))).scalar_one()
        role.location = "Bengaluru"
        await ss.commit()
    url = f"/v1/hiring-goals/{s['goal_id']}/public-job/confirm"
    body = (await client.post(url, json={"public_title": "BE", "public_description": "x"})).json()
    assert body["public_job"]["location"] == "Bengaluru"


async def test_a_must_have_changes_on_a_live_role_and_people_are_offered_again(client, session_factory) -> None:
    s = await seed(client, session_factory, "edit3")
    await twin_says(session_factory, s, s["app_id"], "1")
    [python] = await criteria(client, s)
    res = await save(client, s, [
        {"stable_id": python["stable_id"], "name": python["name"], "description": python["description"], "importance": "preferred"},
        {"name": "PostgreSQL", "description": "Designs schemas.", "importance": "must_have"},
    ])
    assert res.status_code == 200, res.text
    now = {r["name"]: r for r in res.json()["requirements"]}
    assert now["Python"]["importance"] == "preferred" and now["Python"]["stable_id"] == python["stable_id"]
    assert now["PostgreSQL"]["importance"] == "must_have" and now["PostgreSQL"]["confirmation_state"] == "confirmed"
    assert res.json()["requirements_version"] == 2
    stale = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/re-evaluation")).json()
    assert stale["stale_count"] == 1  # offered, never run on its own (D13)


async def test_saving_without_a_change_reads_nobody_again(client, session_factory) -> None:
    s = await seed(client, session_factory, "edit4")
    items = [{k: r[k] for k in ("stable_id", "name", "description", "importance")} for r in await criteria(client, s)]
    assert (await save(client, s, items)).json()["requirements_version"] == 1


async def test_criteria_edits_keep_the_bar_and_the_rules(client, session_factory) -> None:
    s = await seed(client, session_factory, "edit5")
    item = {"name": "Go", "description": "Go services", "importance": "preferred"}
    assert (await save(client, s, [item])).status_code == 409  # nobody could ever be recommended
    risky = {"name": "Young team player", "description": "Under 30 years old", "importance": "must_have"}
    refused = await save(client, s, [risky])
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "fairness_review_required"
    assert (await save(client, s, [risky], acknowledge_fairness_flags=True)).status_code == 200
    twice = [{**item, "importance": "must_have"}, {**item, "importance": "must_have"}]
    assert (await save(client, s, twice)).status_code == 422
    foreign = [{**item, "importance": "must_have", "stable_id": str(uuid4())}]
    assert (await save(client, s, foreign)).status_code == 422
    async with session_factory() as ss:
        (await ss.get(HiringGoal, UUID(s["goal_id"]))).status = "closed"
        await ss.commit()
    assert (await save(client, s, [{**item, "importance": "must_have"}])).status_code == 409
    await register_user(client, email="x@edit-intruder.example.com", organization_name="Edit Intruder")
    assert (await save(client, s, [{**item, "importance": "must_have"}])).status_code == 404


async def test_what_was_read_stays_visible_until_people_are_read_again(client, session_factory) -> None:
    """Judgments belong to one version of a criterion. An edit elsewhere must not
    blank them, and an old judgment must not be shown against new words."""
    s = await seed(client, session_factory, "edit6")
    await twin_says(session_factory, s, s["app_id"], "1")
    async with session_factory() as ss:
        req = (await ss.execute(select(Requirement).where(Requirement.hiring_goal_id == UUID(s["goal_id"])))).scalar_one()
        ids = {"organization_id": UUID(s["org_id"]), "application_id": UUID(s["app_id"]), "requirement_id": req.id}
        ev = CandidateEvidence(id=uuid4(), **ids, evidence_type="requirement", source_type="resume", verbatim_text="Five years of Python",
                               state="supported", verified=True, extraction_version="t", verifier_version="t")
        ss.add(ev)
        run = TwinRun(id=uuid4(), organization_id=ids["organization_id"], application_id=ids["application_id"], status="completed",
                      runtime_version="t", model_config_version="t", prompt_version="t", context_snapshot={})
        ss.add(run)
        await ss.flush()
        ss.add(RequirementJudgment(id=uuid4(), **ids, twin_run_id=run.id, state="supported", evidence_ids=[str(ev.id)], reason="r", unknowns=[], contradictions=[]))
        await ss.commit()

    async def twin_sees() -> list[str]:
        from recruiter_ai.domain.repositories import TenantRepository
        from recruiter_ai.twin.search_room.tools import get_candidate_evaluation, load_pool

        async with session_factory() as ss:
            repo = TenantRepository(ss, UUID(s["org_id"]))
            one = await get_candidate_evaluation(repo, UUID(s["goal_id"]), UUID(s["app_id"]))
            [pooled] = await load_pool(repo, UUID(s["goal_id"]))
        names = [j.requirement_name for j in one.judgments]
        assert names == [j.requirement_name for j in pooled.judgments]
        return names

    async def shown():
        listed = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/applications")).json()[0]["criteria"]
        detail = (await client.get(f"/v1/applications/{s['app_id']}/judgment")).json()
        rows = detail["core"] + detail["good_to_have"]
        assert {c["name"]: c["assessment"] for c in listed} == {c["name"]: c["assessment"] for c in rows}
        return {c["name"]: (c["assessment"], [e["text"] for e in c["evidence"]]) for c in rows}

    [python] = await criteria(client, s)
    keep = {k: python[k] for k in ("stable_id", "name", "description", "importance")}
    await save(client, s, [keep, {"name": "Go", "description": "Go services", "importance": "preferred"}])
    assert await shown() == {"Python": ("Strong evidence", ["Five years of Python"]), "Go": ("Unknown", [])}
    assert await twin_sees() == ["Python"]
    await save(client, s, [{**keep, "name": "Python at scale", "description": "Python for millions of users"}])
    assert await shown() == {"Python at scale": ("Unknown", [])}
    assert await twin_sees() == []


async def test_a_role_can_be_copied_without_its_people(client, session_factory) -> None:
    s = await seed(client, session_factory, "edit7")
    slug = await live_job(session_factory, s)
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/copy")
    assert res.status_code == 201, res.text
    copy = res.json()
    assert copy["id"] != s["goal_id"] and copy["status"] == "evaluation_confirmed"
    assert [r["name"] for r in copy["requirements"]] == ["Python"]
    assert copy["public_job"]["status"] == "draft" and copy["public_job"]["slug"] != slug
    assert copy["public_job"]["public_description"] == "Build things." and copy["public_job"]["location"] == "Pune"
    assert (await client.get(f"/v1/hiring-goals/{copy['id']}/applications")).json() == []
    await register_user(client, email="x@copy-intruder.example.com", organization_name="Copy Intruder")
    assert (await client.post(f"/v1/hiring-goals/{s['goal_id']}/copy")).status_code == 404

async def test_interview_ratings_follow_a_criterion_through_an_edit(client, session_factory) -> None:
    """An edit elsewhere must not make Recruiter AI say Python was never assessed, and
    an interviewer who already had the form open can still submit it."""
    s = await seed(client, session_factory, "edit7")
    asked = (await client.post(f"/v1/applications/{s['app_id']}/feedback-requests", json={
        "reviewer_name": "Dev", "reviewer_email": "dev@example.com"})).json()
    token = asked["link"].rsplit("/", 1)[1]
    open_form = (await client.get(f"/v1/public/feedback/{token}")).json()["requirements"]
    [python] = await criteria(client, s)
    keep = {k: python[k] for k in ("stable_id", "name", "description", "importance")}
    await save(client, s, [keep, {"name": "Go", "description": "Go services", "importance": "preferred"}])
    res = await client.post(f"/v1/public/feedback/{token}", json={
        "recommendation": "recommend", "ratings": [{"requirement_id": open_form[0]["id"], "name": "x", "rating": 4}]})
    assert res.status_code == 201, res.text

    seen = (await client.get(f"/v1/applications/{s['app_id']}/interview-assessment")).json()
    assert {c["name"]: len(c["ratings"]) for c in seen["criteria"]} == {"Python": 1, "Go": 0}
    assert seen["missing_criteria"] == ["Go"]
    # Reworded: the rating is still shown, under the words it was given for.
    await save(client, s, [{**keep, "name": "Python at scale", "description": "For millions"}])
    seen = (await client.get(f"/v1/applications/{s['app_id']}/interview-assessment")).json()
    assert {c["name"]: len(c["ratings"]) for c in seen["criteria"]} == {"Python at scale": 0, "Python": 1}


async def twins_bar(session_factory, s, goal_id=None):
    async with session_factory() as ss:
        return await get_hiring_bar(TenantRepository(ss, UUID(s["org_id"])), UUID(goal_id or s["goal_id"]))


async def test_the_twin_and_sourcing_follow_the_edited_list(client, session_factory) -> None:
    s = await seed(client, session_factory, "edit9")
    await live_job(session_factory, s)
    async with session_factory() as ss:
        ic = IdealCandidate(id=uuid4(), organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(s["goal_id"]), version=1,
                            narrative="Kafka is a plus.", status="confirmed")
        ss.add(ic)
        await ss.flush()
        ss.add(CandidateCharacteristic(organization_id=ic.organization_id, ideal_candidate_id=ic.id, name="Python",
                                       description="Python services", importance="must_have", why_it_matters="The stack."))
        await ss.commit()
    copied = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/copy")).json()["id"]
    bar = await twins_bar(session_factory, s, copied)
    assert bar.narrative == "Kafka is a plus." and [c.name for c in bar.characteristics] == ["Python"]

    [python] = await criteria(client, s)
    res = await save(client, s, [
        {"stable_id": python["stable_id"], "name": "Python", "description": python["description"], "importance": "must_have"},
        {"name": "Kafka", "description": "Runs Kafka.", "importance": "must_have"}])
    assert res.status_code == 200, res.text
    bar = await twins_bar(session_factory, s)
    assert {c.name: c.importance for c in bar.characteristics} == {"Python": "must_have", "Kafka": "must_have"}
    assert bar.narrative is None  # it was written about the old list
    assert bar.version == 2 and next(c for c in bar.characteristics if c.name == "Python").why_it_matters == "The stack."
    plan = await client.post(f"/v1/hiring-goals/{s['goal_id']}/search-room/twin/chat", json={"content": "Generate a sourcing plan on LinkedIn"})
    assert "Kafka" in plan.text


async def test_what_is_still_open_is_counted_against_the_current_list(client, session_factory) -> None:
    """After an edit and a re-read there are judgments for two versions; only the current ones count."""
    s = await seed(client, session_factory, "edit10")
    await twin_says(session_factory, s, s["app_id"], "2")

    async def judge_all(state: str) -> None:
        async with session_factory() as ss:
            repo = TenantRepository(ss, UUID(s["org_id"]))
            goal = await repo.get_hiring_goal(UUID(s["goal_id"]))
            run = TwinRun(id=uuid4(), organization_id=goal.organization_id, application_id=UUID(s["app_id"]), status="completed",
                          runtime_version="v1", model_config_version="v1", prompt_version="v1", context_snapshot={}, steps=[])
            ss.add(run)
            await ss.flush()
            for r in await repo.current_requirements(goal):
                ss.add(RequirementJudgment(id=uuid4(), organization_id=goal.organization_id, application_id=UUID(s["app_id"]),
                                           requirement_id=r.id, twin_run_id=run.id, state=state, reason="r", evidence_ids=[]))
            await ss.commit()

    async def stats():
        async with session_factory() as ss:
            return await get_candidate_statistics(TenantRepository(ss, UUID(s["org_id"])), UUID(s["goal_id"]))

    await judge_all("unknown")
    [python] = await criteria(client, s)
    assert (await stats()).with_unknowns_count == 1
    res = await save(client, s, [{"stable_id": python["stable_id"], "name": "Python", "description": "Five years of it.", "importance": "must_have"}])
    assert res.status_code == 200
    await judge_all("unknown")
    report = (await client.get(f"/v1/applications/{s['app_id']}/investigation-report")).json()
    assert len(report["unresolved_uncertainties"]) == 1 and "1 requirement is still uncertain" in report["summary"]
    await judge_all("supported")
    assert (await stats()).with_unknowns_count == 0 and (await stats()).evaluated_count == 1
    said = (await client.get(f"/v1/applications/{s['app_id']}/judgment")).text
    assert "strong evidence for 1 requirement." in said


async def test_after_a_re_read_the_newest_finding_is_the_only_one_shown(client, session_factory) -> None:
    """Only the importance changed, so both readings still speak for the criterion: the newer one wins."""
    s = await seed(client, session_factory, "edit11")
    await twin_says(session_factory, s, s["app_id"], "1")

    async def judge(state: str) -> None:
        async with session_factory() as ss:
            repo = TenantRepository(ss, UUID(s["org_id"]))
            goal = await repo.get_hiring_goal(UUID(s["goal_id"]))
            run = TwinRun(id=uuid4(), organization_id=goal.organization_id, application_id=UUID(s["app_id"]), status="completed",
                          runtime_version="v1", model_config_version="v1", prompt_version="v1", context_snapshot={}, steps=[])
            ss.add(run)
            await ss.flush()
            for r in await repo.current_requirements(goal):
                ss.add(RequirementJudgment(id=uuid4(), organization_id=goal.organization_id, application_id=UUID(s["app_id"]),
                                           requirement_id=r.id, twin_run_id=run.id, state=state, reason=state, evidence_ids=[]))
            await ss.commit()

    await judge("unknown")
    [python] = await criteria(client, s)
    keep = {"stable_id": python["stable_id"], "name": python["name"], "description": python["description"], "importance": "must_have"}
    assert (await save(client, s, [keep, {"name": "Go", "description": "Go.", "importance": "nice_to_have"}])).status_code == 200
    await judge("supported")

    async with session_factory() as ss:
        repo = TenantRepository(ss, UUID(s["org_id"]))
        one = await get_candidate_evaluation(repo, UUID(s["goal_id"]), UUID(s["app_id"]))
        [many] = await load_pool(repo, UUID(s["goal_id"]))
    for seen in (one, many):
        assert sorted((j.requirement_name, j.state) for j in seen.judgments) == [("Go", "supported"), ("Python", "supported")]
        assert (seen.core_met, seen.core_total) == (1, 1)
    table = (await client.get(f"/v1/applications/{s['app_id']}/interview-assessment")).json()["criteria"]
    assert {c["name"]: c["resume_state"] for c in table} == {"Python": "supported", "Go": "supported"}


async def test_the_twin_says_hired_once_someone_is(client, session_factory) -> None:
    s = await seed(client, session_factory, "edit12")
    for action in ("advance", "offer_made", "hired"):
        await decide(client, s["app_id"], action)
    async with session_factory() as ss:
        repo = TenantRepository(ss, UUID(s["org_id"]))
        one = await get_candidate_evaluation(repo, UUID(s["goal_id"]), UUID(s["app_id"]))
        [many] = await load_pool(repo, UUID(s["goal_id"]))
    assert status_label(one) == status_label(many) == "hired"
