"""Problem 5 (UX polish 2026-12-18): one line saying what the Twin did since the
recruiter last looked. Counted from the timeline, never estimated; nothing
when nothing happened; people counted once per kind; never another
organisation's work, never an erased person."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select

from tests.test_candidate_journey import fake_provider, seed
from tests.test_role_review import advance, share
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import RequirementJudgment, ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.twin_run import TimelineEvent, TwinRun


def iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


async def add_person(client, s) -> str:
    body = {"name": f"Person {uuid4().hex[:6]}", "email": f"{uuid4().hex[:8]}@example.com"}
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json=body)
    return res.json()["application_id"]


async def events(
    session_factory, s, app_id: str, titles: list[str], *, by_twin=True, automatic=False, at: datetime | None = None,
) -> None:
    org = {"organization_id": UUID(s["org_id"]), "application_id": UUID(app_id)}
    async with session_factory() as ss:
        run_id = None
        if by_twin:
            run = TwinRun(id=uuid4(), **org, status="completed", runtime_version="t", model_config_version="t",
                          prompt_version="t", context_snapshot={})
            ss.add(run)
            await ss.flush()
            run_id = run.id
        for i, t in enumerate(titles):
            ss.add(TimelineEvent(**org, twin_run_id=run_id, title=t, why="w", sort_key=i, actor="twin" if by_twin or automatic else "recruiter",
                                 event_data={"automatic": True} if automatic else None,
                                 created_at=at or datetime.now(UTC)))
        await ss.commit()


async def since(client, when: datetime, **params) -> dict:
    res = await client.get("/v1/twin-since", params={"since": iso(when), **params})
    assert res.status_code == 200, res.text
    return res.json()


async def test_nothing_happened_says_nothing(client, session_factory) -> None:
    await seed(client, session_factory, "ts1")
    body = await since(client, datetime.now(UTC) - timedelta(hours=1))
    assert body["total"] == 0
    assert set(body["counts"].values()) == {0}


async def test_counts_people_once_per_kind_from_the_record(client, session_factory) -> None:
    s = await seed(client, session_factory, "ts2")
    visit = datetime.now(UTC) - timedelta(hours=2)
    a, b = s["app_id"], await add_person(client, s)
    # Read twice (a re-read after an answer) is still one person read.
    await events(session_factory, s, a, ["Role Fit Assessed", "Role Fit Assessed", "Screening Question Prepared"])
    await events(session_factory, s, b, ["Role Fit Assessed", "Screening Answer Inconclusive"])
    # Agreed automatic work counts; the same title written by a person does not.
    await events(session_factory, s, a, ["Feedback Requested"], by_twin=False, automatic=True)
    await events(session_factory, s, b, ["Feedback Requested"], by_twin=False)
    # Before the visit: not counted.
    await events(session_factory, s, b, ["Screening Question Prepared"], at=visit - timedelta(minutes=5))
    body = await since(client, visit)
    assert body["counts"] == {"read": 2, "questions": 1, "answers": 1, "feedback": 1, "rejection_drafts": 0,
                              "meets_all": 0, "client_replies": 0, "interview_replies": 0, "interviewer_feedback": 0}
    assert body["total"] == 5 and body["clamped"] is False


async def test_a_role_counts_only_its_own_people(client, session_factory) -> None:
    s = await seed(client, session_factory, "ts3")
    other = (await client.post("/v1/hiring-goals", json={"title": "Designer", "description_raw": "R."})).json()["id"]
    async with session_factory() as ss:
        (await ss.get(HiringGoal, UUID(other))).status = "published"
        await ss.commit()
    neha = {"name": "Neha Other", "email": "neha@example.com"}
    there = (await client.post(f"/v1/hiring-goals/{other}/candidates", json=neha)).json()["application_id"]
    await events(session_factory, s, s["app_id"], ["Role Fit Assessed"])
    await events(session_factory, s, there, ["Role Fit Assessed"])
    visit = datetime.now(UTC) - timedelta(hours=1)
    assert (await since(client, visit))["counts"]["read"] == 2
    assert (await since(client, visit, hiring_goal_id=s["goal_id"]))["counts"]["read"] == 1


async def test_never_another_organisations_work_or_an_erased_person(client, session_factory) -> None:
    mine = await seed(client, session_factory, "ts4")
    gone = await add_person(client, mine)
    await events(session_factory, mine, gone, ["Role Fit Assessed"])
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(gone))
        (await ss.get(Candidate, app.candidate_id)).pii_cleared_at = datetime.now(UTC)
        await ss.commit()
    theirs = await seed(client, session_factory, "ts4other")  # now signed in as the other organisation
    await events(session_factory, theirs, theirs["app_id"], ["Role Fit Assessed"])
    visit = datetime.now(UTC) - timedelta(hours=1)
    assert (await since(client, visit))["counts"]["read"] == 1
    # The other organisation's role id gives nothing away either.
    assert (await since(client, visit, hiring_goal_id=mine["goal_id"]))["counts"]["read"] == 0


async def test_an_old_visit_counts_the_last_90_days_and_says_so(client, session_factory) -> None:
    await seed(client, session_factory, "ts5")
    body = await since(client, datetime.now(UTC) - timedelta(days=400))
    assert body["clamped"] is True
    assert datetime.fromisoformat(body["since"]) > datetime.now(UTC) - timedelta(days=91)


async def test_refuses_a_future_or_naive_time(client, session_factory) -> None:
    await seed(client, session_factory, "ts6")
    future = await client.get("/v1/twin-since", params={"since": iso(datetime.now(UTC) + timedelta(hours=1))})
    assert future.status_code == 422
    naive = await client.get("/v1/twin-since", params={"since": "2026-12-01T10:00:00"})
    assert naive.status_code == 422


# ── Twin-first Home (D48): who meets every must-have, client replies, what is running now ──


async def judge(session_factory, s, app_id: str, states: dict[str, str]) -> None:
    """The Twin's per-requirement judgments for one person: {requirement name: state}."""
    org = UUID(s["org_id"])
    async with session_factory() as ss:
        reqs = {r.name: r for r in (await ss.execute(
            select(Requirement).where(Requirement.hiring_goal_id == UUID(s["goal_id"])))).scalars()}
        run = TwinRun(id=uuid4(), organization_id=org, application_id=UUID(app_id), status="completed", runtime_version="t",
                      model_config_version="t", prompt_version="t", context_snapshot={})
        ss.add(run)
        await ss.flush()
        for name, state in states.items():
            ss.add(RequirementJudgment(organization_id=org, application_id=UUID(app_id), requirement_id=reqs[name].id,
                                       twin_run_id=run.id, state=state, evidence_ids=[], reason="r"))
        await ss.commit()


async def test_counts_who_read_since_meets_every_must_have(client, session_factory) -> None:
    s = await seed(client, session_factory, "ts7")
    async with session_factory() as ss:
        ss.add(Requirement(organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(s["goal_id"]), version=1, name="Kafka",
                           description="Kafka in production", importance="must_have", type="skill", source="recruiter",
                           confirmation_state="confirmed"))
        ss.add(Requirement(organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(s["goal_id"]), version=1, name="Go",
                           description="Go", importance="nice_to_have", type="skill", source="recruiter",
                           confirmation_state="confirmed"))
        await ss.commit()
    visit = datetime.now(UTC) - timedelta(hours=1)
    asha, ben, chen = s["app_id"], await add_person(client, s), await add_person(client, s)
    for a in (asha, ben, chen):
        await events(session_factory, s, a, ["Role Fit Assessed"])
    await judge(session_factory, s, asha, {"Python": "supported", "Kafka": "confirmed"})  # meets both: counted
    await judge(session_factory, s, ben, {"Python": "supported", "Kafka": "unknown", "Go": "supported"})  # one open: not
    await judge(session_factory, s, chen, {"Python": "adjacent", "Kafka": "supported"})  # related is not shown: not
    # Someone who meets every must-have but was read before the visit is not news.
    dev = await add_person(client, s)
    await events(session_factory, s, dev, ["Role Fit Assessed"], at=visit - timedelta(minutes=5))
    await judge(session_factory, s, dev, {"Python": "supported", "Kafka": "supported"})
    body = await since(client, visit)
    assert body["counts"]["read"] == 3 and body["counts"]["meets_all"] == 1
    # meets_all is a part of "read", so it never adds to the total.
    assert body["total"] == 3


async def test_counts_client_replies_with_who_said_what(client, session_factory, monkeypatch) -> None:
    mail = fake_provider()
    monkeypatch.setattr("recruiter_ai.http.routes.role_reviews.ResendEmailProvider", lambda _s: mail)
    s = await seed(client, session_factory, "ts8")
    await advance(client, s)
    visit = datetime.now(UTC) - timedelta(minutes=1)
    token, _ = await share(client, s, mail)
    res = await client.post(f"/v1/public/reviews/{token}/responses", json={"application_id": s["app_id"], "verdict": "yes", "note": ""})
    assert res.status_code == 200, res.text
    body = await since(client, visit)
    assert body["counts"]["client_replies"] == 1 and body["total"] >= 1
    [said] = body["client_replies"]
    assert said["verdict"] == "yes" and said["reviewer"] == "Priya" and said["candidate_name"] == "Asha Testcase"
    assert said["application_id"] == s["app_id"]
    # Before the visit: not news.
    assert (await since(client, datetime.now(UTC)))["counts"]["client_replies"] == 0


async def test_now_counts_resumes_still_being_read_per_role(client, session_factory) -> None:
    s = await seed(client, session_factory, "ts9")
    other = await add_person(client, s)
    async with session_factory() as ss:
        org, goal = UUID(s["org_id"]), UUID(s["goal_id"])
        for app_id, status in ((s["app_id"], "running"), (other, "completed")):
            app = await ss.get(CandidateApplication, UUID(app_id))
            art = ResumeArtifact(organization_id=org, candidate_id=app.candidate_id, application_id=UUID(app_id), file_name="cv.pdf",
                                 mime_type="application/pdf", s3_key=f"k/{uuid4()}", content_sha256=uuid4().hex, parse_status="parsed")
            ss.add(art)
            await ss.flush()
            ss.add(CandidateProcessingJob(organization_id=org, hiring_goal_id=goal, application_id=UUID(app_id),
                                          resume_artifact_id=art.id, status=status))
        await ss.commit()
    roles = (await client.get("/v1/next-steps")).json()["roles"]
    [role] = [r for r in roles if r["hiring_goal_id"] == s["goal_id"]]
    assert role["reading"] == 1
