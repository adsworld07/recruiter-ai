"""Recruiter simulation, problem 4: "Who should I send to the client today?" put first the person the
client had just turned down. The Twin now answers from client replies, stage, interviews and pay, or
says what it cannot see."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from tests.test_auto_feedback import held
from tests.test_candidate_journey import fake_provider, seed
from tests.test_interviewer_link import judged
from tests.test_next_steps_api import decide
from tests.test_role_review import advance, share
from tests.test_twin_next_step_questions import ask
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.twin.search_room import journey


@pytest.fixture
def mail(monkeypatch):
    provider = fake_provider()
    monkeypatch.setattr("recruiter_ai.http.routes.role_reviews.ResendEmailProvider", lambda _s: provider)
    return provider


@pytest.mark.parametrize("asked, kind", [
    ("Who should I send to the client today?", "send"),
    ("who should I send to the client today", "send"),
    ("Which candidates can I put forward to the hiring manager?", "send"),
    ("Who is ready to share with the client?", "send"),
    ("What did the client say about Arjun and Rahul?", "client"),
    ("Has the hiring manager replied?", "client"),
    ("Any feedback from the client?", "client"),
    ("Which interviews are coming up, and when?", "upcoming"),
    ("When is Rahul's interview?", "upcoming"),
    ("What interviews do I have tomorrow?", "upcoming"),
    ("Is Karan's resume genuine?", "genuine"),
    ("Does Karan's experience look exaggerated?", "genuine"),
])
def test_ordinary_questions_are_recognised(asked, kind) -> None:
    q = journey.match(asked)
    assert q is not None and q.kind == kind


@pytest.mark.parametrize("asked", [
    "Who has client-facing experience?", "Who has real-time systems experience?", "Send Rahul to the client",
    "What did Dev say in the interview?", "Who has built fake data generators?", "Which candidates interviewed clients?",
    "Who has handled client feedback?", "Which client projects did Rahul respond to?",
])
def test_other_questions_are_left_alone(asked) -> None:
    q = journey.match(asked)
    assert q is None or q.kind not in ("send", "client", "upcoming", "genuine")


async def add(client, s, name: str) -> str:
    return (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={
        "name": name, "email": f"{name.lower()}@example.com"})).json()["application_id"]


async def test_a_budget_in_pounds_is_said_not_denied(client, session_factory, mail) -> None:
    """The job page states £85,000–105,000: the Twin must not say there is no budget on record."""
    s = await seed(client, session_factory, "gbp1")
    async with session_factory() as ss:
        goal = await ss.get(HiringGoal, UUID(s["goal_id"]))
        ss.add(PublicJob(id=uuid4(), organization_id=goal.organization_id, hiring_goal_id=goal.id, slug=f"gbp-{uuid4().hex[:6]}",
                         public_token=uuid4().hex, public_title="Backend Engineer", public_description="x", status="published",
                         pay="£85,000–105,000 a year"))
        await ss.commit()
    await client.put(f"/v1/applications/{s['app_id']}/pay", json={"expected_ctc": "£95,000"})
    said = await ask(session_factory, s, "Who fits the budget?")
    assert "£85,000–105,000 a year" in said and "£95,000" in said
    assert "no budget on record" not in said and "LPA" not in said
    await advance(client, s, s["app_id"])
    said = await ask(session_factory, s, "Who should I send to the client today?")
    assert "£85,000–105,000 a year" in said and "no budget on record" not in said


async def test_who_to_send_uses_what_the_client_said(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "ad1")  # Asha
    for name in ("Arjun", "Rahul", "Sneha", "Meera", "Gone"):
        s[name] = await add(client, s, name)
    sent = [s["Arjun"], s["Rahul"], s["Sneha"]]
    for name in ("Arjun", "Meera"):
        await judged(session_factory, {**s, "app_id": s[name]}, "supported")
    await client.put(f"/v1/applications/{s['Meera']}/pay", json={"expected_ctc": "58 LPA", "notice_period": "90 days"})
    await advance(client, s, *sent, s["Meera"])
    await decide(client, s["Gone"], "reject")
    token, _ = await share(client, s, mail, application_ids=sent)
    for name, verdict, note in (("Arjun", "no", "Not deep enough"), ("Rahul", "yes", "")):
        await client.post(f"/v1/public/reviews/{token}/responses", json={"application_id": s[name], "verdict": verdict, "note": note})

    said = await ask(session_factory, s, "Who should I send to the client today?")
    ready, _, rest = said.partition("Already with the client")
    assert "Meera" in ready and "58 LPA" in ready and "90 days" in ready and "no budget on record" in said
    assert "Arjun" not in ready and "Rahul" not in ready and "Sneha" not in ready
    assert "Priya said yes" in rest and "Sneha: no answer yet" in rest
    assert "Priya said no: “Not deep enough”" in rest and "Gone" not in said


async def test_nobody_left_to_send_is_said_plainly(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "ad2")
    said = await ask(session_factory, s, "Who should I send to the client today?")
    assert "haven't shortlisted anyone" in said


async def test_what_the_client_said(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "ad3")
    assert "No client or hiring manager has been sent" in await ask(session_factory, s, "What did the client say?")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    assert "No answer yet" in await ask(session_factory, s, "What did the client say?")
    await client.post(f"/v1/public/reviews/{token}/responses", json={"application_id": s["app_id"], "verdict": "no", "note": "Too junior"})
    said = await ask(session_factory, s, "What did the client say?")
    assert "Asha Testcase: Priya said no: “Too junior”" in said and "decision is still yours" in said


async def test_a_client_asked_about_by_name_is_the_client(client, session_factory, mail) -> None:
    """Recruiter run, 176: "What did Owen say about Charlotte, and have I replied?" was answered
    with "There is no interview on record"."""
    s = await seed(client, session_factory, "ad7")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    question = "What did Priya say about Asha, and have I replied?"
    assert "No answer yet" in await ask(session_factory, s, question)
    await client.post(f"/v1/public/reviews/{token}/responses", json={"application_id": s["app_id"], "verdict": "question", "note": "What is her notice?"})
    said = await ask(session_factory, s, question)
    assert "Priya asked: “What is her notice?”" in said and "You haven't replied yet." in said
    [r] = (await client.get(f"/v1/applications/{s['app_id']}/client-replies")).json()
    assert (await client.post(f"/v1/role-review-responses/{r['id']}/reply", json={"text": "Thirty days."})).status_code in (200, 201)
    assert "You replied: “Thirty days.”" in await ask(session_factory, s, question)
    # Someone who isn't a client here, and anything said in an interview, stay interview questions.
    for other in ("What did Dev say about Asha?", "What did Priya say about Asha in the interview?"):
        assert "Priya asked" not in await ask(session_factory, s, other)


async def test_coming_interviews_are_found(client, session_factory) -> None:
    s = await seed(client, session_factory, "ad4")
    await held(client, session_factory, s, ended=datetime.now(UTC) + timedelta(days=2))
    said = await ask(session_factory, s, "Which interviews are coming up, and when?")
    assert "Asha Testcase" in said and "Dev Interviewer" in said


async def test_it_does_not_vouch_for_a_resume(client, session_factory) -> None:
    s = await seed(client, session_factory, "ad5")
    said = await ask(session_factory, s, "Is Asha's resume genuine?")
    assert "I can't tell whether a resume is genuine" in said


async def test_the_strongest_list_carries_what_is_on_record(client, session_factory, mail) -> None:
    from recruiter_ai.domain.repositories import TenantRepository

    s = await seed(client, session_factory, "ad6")
    await client.put(f"/v1/applications/{s['app_id']}/pay", json={"notice_period": "90 days"})
    await advance(client, s)
    token, _ = await share(client, s, mail)
    await client.post(f"/v1/public/reviews/{token}/responses", json={"application_id": s["app_id"], "verdict": "no"})
    async with session_factory() as ss:
        repo = TenantRepository(ss, UUID(s["org_id"]))
        [line] = (await journey.on_record(repo, [UUID(s["app_id"])])).values()
    assert "Priya said no." in line and "Notice period 90 days" in line


async def test_the_chat_says_it_beside_the_ranking(client, session_factory, mail, app) -> None:
    """The strongest person's line is followed by the client's No."""
    from tests.test_search_room_pool_questions import Recorder, _ask, _classify
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.llm.gateway import build_gateway

    s = await seed(client, session_factory, "ad7")
    await judged(session_factory, s, "supported")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    await client.post(f"/v1/public/reviews/{token}/responses", json={"application_id": s["app_id"], "verdict": "no"})
    provider = Recorder()
    provider.by_schema = {"ClassificationResult": _classify("candidate_search")}
    app.dependency_overrides[get_llm] = lambda: build_gateway(app.state.settings, {"gemini": provider})
    _, text = await _ask(client, s["goal_id"], "Who are the strongest candidates?")
    assert "Strongest first" in text and "Priya said no" in text
