"""B-12 / F-23: one row per person, searchable by what their resume says, paged
by the server. And how long people are kept."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, update

from tests.conftest import register_user
from tests.test_candidate_journey import reject, seed
from recruiter_ai.domain import retention
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement


async def resume(session_factory, s, app_id, text) -> None:
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(app_id))
        ss.add(ResumeArtifact(id=uuid4(), organization_id=UUID(s["org_id"]), candidate_id=app.candidate_id, application_id=app.id, s3_key="k",
                              content_sha256=uuid4().hex, file_name="cv.pdf", parse_status="success", extracted_text=text))
        await ss.commit()


async def second_role(client, session_factory, title="Data Engineer", email="asha@example.com", name="Asha Testcase"):
    gid = (await client.post("/v1/hiring-goals", json={"title": title, "description_raw": "R."})).json()["id"]
    async with session_factory() as ss:
        (await ss.get(HiringGoal, UUID(gid))).status = "published"
        await ss.commit()
    return gid, (await client.post(f"/v1/hiring-goals/{gid}/candidates", json={"name": name, "email": email})).json()["application_id"]


async def people(client, **q) -> dict:
    res = await client.get("/v1/people", params=q)
    assert res.status_code == 200, res.text
    return res.json()


async def test_one_person_in_two_roles_is_one_row(client, session_factory) -> None:
    s = await seed(client, session_factory, "ppl1")
    await second_role(client, session_factory)
    await reject(client, s["app_id"])
    out = await people(client)
    assert out["total"] == 1
    [p] = out["people"]
    assert p["name"] == "Asha Testcase" and [r["title"] for r in p["roles"]] == ["Data Engineer", "Backend Engineer"]
    assert p["roles"][1]["phase"] == "Not progressing" and p["roles"][1]["application_id"] == s["app_id"]


async def test_search_reads_the_resume_and_quotes_it(client, session_factory) -> None:
    s = await seed(client, session_factory, "ppl2")
    await resume(session_factory, s, s["app_id"], "Ran Kafka clusters for a bank. Also Python.")
    for i in range(3):
        await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": f"Person {i}", "email": f"p{i}@example.com"})
    out = await people(client, q="kafka")
    assert out["total"] == 1 and out["people"][0]["quote"] == "Ran Kafka clusters for a bank. Also Python."
    assert (await people(client, q="testcase"))["people"][0]["quote"] is None  # found by name
    assert (await people(client, q="p1@example.com"))["total"] == 1
    assert (await people(client, q="%"))["total"] == 0 and (await people(client, q="data engineer"))["total"] == 0
    assert (await people(client, q="backend engineer"))["total"] == 4  # by role
    first, rest = await people(client, limit=3), await people(client, limit=3, offset=3)
    assert first["total"] == 4 and len(first["people"]) == 3 and len(rest["people"]) == 1
    await register_user(client, email="o@ppl2o.example.com", organization_name="ppl2o")
    assert (await people(client, q="kafka"))["total"] == 0


async def test_a_sentence_nobody_matches_whole_finds_the_closest_and_says_so(client, session_factory) -> None:
    """Seen live: "people who have run payment systems" found nobody."""
    s = await seed(client, session_factory, "ppl-near")
    await resume(session_factory, s, s["app_id"], "Own the settlement service handling 4 million payments a day.")
    both = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Bo", "email": "bo@example.com"})).json()["application_id"]
    await resume(session_factory, s, both, "Ran the payments systems team.")
    out = await people(client, q="people who built payment systems")
    assert out["partial"] is True and [p["name"] for p in out["people"]] == ["Bo", "Asha Testcase"]  # most words first
    assert out["people"][1]["quote"] == "Own the settlement service handling 4 million payments a day."
    assert (await people(client, q="payment systems"))["partial"] is False
    none = await people(client, q="haskell compilers")
    assert none == {"total": 0, "partial": False, "similar": False, "people": []}
    assert (await people(client, q="zzz"))["total"] == 0


async def test_people_you_know_who_may_fit_a_new_role(client, session_factory) -> None:
    s = await seed(client, session_factory, "ppl3")
    await resume(session_factory, s, s["app_id"], "Built services in Python for years")
    gid, _ = await second_role(client, session_factory, title="Platform", name="Bo", email="bo@example.com")
    url = f"/v1/hiring-goals/{gid}/known-people"
    assert (await client.get(url)).json() == {"count": 0}  # nothing is required yet
    async with session_factory() as ss:
        ss.add(Requirement(organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(gid), version=1, name="Python", description="P",
                           importance="must_have", type="skill", source="recruiter", confirmation_state="confirmed"))
        await ss.commit()
    assert (await client.get(url)).json() == {"count": 1}
    assert (await client.get(f"/v1/hiring-goals/{s['goal_id']}/known-people")).json() == {"count": 0}  # already in this role


# ---------------------------------------------------------------- retention


async def age(session_factory, days: int) -> None:
    old = datetime.now(UTC) - timedelta(days=days)
    async with session_factory() as ss:
        await ss.execute(update(CandidateApplication).values(updated_at=old, created_at=old))
        await ss.execute(update(Candidate).values(updated_at=old, created_at=old))
        from recruiter_ai.domain.models.evidence import Decision
        await ss.execute(update(Decision).values(created_at=old))
        await ss.commit()


async def erased(session_factory) -> set[str]:
    async with session_factory() as ss:
        return {str(c.id) for c in (await ss.execute(select(Candidate).where(Candidate.pii_cleared_at.is_not(None)))).scalars()}


async def test_people_are_kept_until_an_admin_says_how_long(client, session_factory) -> None:
    s = await seed(client, session_factory, "ret1")
    live = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Still In", "email": "in@example.com"})).json()
    hired = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Was Hired", "email": "h@example.com"})).json()
    await reject(client, s["app_id"])
    for action in ("advance", "offer_made", "offer_accepted", "hired"):
        assert (await client.post(f"/v1/applications/{hired['application_id']}/decisions", json={"action": action, "reason": "Good fit"})).status_code == 201
    await age(session_factory, 400)
    await retention.run({"session_factory": session_factory})
    assert await erased(session_factory) == set()  # off until chosen
    assert (await client.get("/v1/settings/retention")).json()["months"] is None
    assert (await client.get("/v1/settings/retention/preview", params={"months": 12})).json() == {"people": 1}
    assert (await client.put("/v1/settings/retention", json={"months": 1})).status_code == 422
    assert (await client.put("/v1/settings/retention", json={"months": 24})).status_code == 200
    await retention.run({"session_factory": session_factory})
    assert await erased(session_factory) == set()
    await client.put("/v1/settings/retention", json={"months": 12})
    await retention.run({"session_factory": session_factory})
    async with session_factory() as ss:
        gone = (await ss.get(CandidateApplication, UUID(s["app_id"]))).candidate_id
    assert await erased(session_factory) == {str(gone)}  # not the one in play, not the one hired
    assert live


async def test_a_role_closed_long_ago_frees_everyone_in_it(client, session_factory) -> None:
    s = await seed(client, session_factory, "ret2")
    await client.put("/v1/settings/retention", json={"months": 6})
    await client.post(f"/v1/hiring-goals/{s['goal_id']}/close", json={"outcome": "stopped", "reason": "Budget", "acknowledge_loose_ends": True})
    await age(session_factory, 300)
    await retention.run({"session_factory": session_factory})
    assert await erased(session_factory) == set()  # it closed today
    async with session_factory() as ss:
        await ss.execute(update(HiringGoal).values(closed_at=datetime.now(UTC) - timedelta(days=200)))
        await ss.commit()
    await retention.run({"session_factory": session_factory})
    assert len(await erased(session_factory)) == 1


async def test_a_misspelt_name_finds_the_person_and_says_it_is_close(client, session_factory) -> None:
    """Seen live: "Nandta" found nobody while Nandita was on the list."""
    s = await seed(client, session_factory, "ppl9")
    for i, name in enumerate(("Nandita Testcase", "Amandip Sample", "Ana Sample")):
        await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": name, "email": f"n{i}@example.com"})
    for typed in ("Nandta", "nandita testcse", "Nanditha"):
        out = await people(client, q=typed)
        assert out["similar"] is True and out["partial"] is False, typed
        assert [p["name"] for p in out["people"]] == ["Nandita Testcase"], typed
    assert (await people(client, q="Nandita"))["similar"] is False  # found as typed
    assert (await people(client, q="Anu"))["total"] == 0  # too short to guess from
    assert (await people(client, q="Kubernetes"))["total"] == 0  # not a name at all
