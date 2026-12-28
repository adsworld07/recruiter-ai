"""Problem 1 (recruiter simulation, 17 Dec 2026): current CTC, expected CTC and notice
period were dropped on import and the Twin said they were "not on record"."""

from __future__ import annotations

import io
import json
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from tests.conftest import register_user
from tests.test_candidate_journey import seed
from tests.test_twin_next_step_questions import ask
from recruiter_ai.domain import compensation as pay
from recruiter_ai.domain.erasure import erase_candidate, export_candidate
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.user import Membership
from recruiter_ai.sourcing import csv_import
from recruiter_ai.twin.search_room import journey

# ------------------------------------------------------------------ resumes


@pytest.mark.parametrize("line, key, text", [
    ("Current CTC: 18 LPA", "current_ctc", "18 LPA"),
    ("Current CTC - INR 18.5 Lacs p.a.", "current_ctc", "INR 18.5 Lacs p.a."),
    ("CCTC: ₹18,00,000 per annum", "current_ctc", "₹18,00,000 per annum"),
    ("Expected CTC (fixed): 24-26 LPA", "expected_ctc", "24-26 LPA"),
    ("ECTC: Negotiable", "expected_ctc", "Negotiable"),
    ("Expected salary is 30 lakhs", "expected_ctc", "30 lakhs"),
    ("Notice Period: 60 days (negotiable)", "notice_period", "60 days (negotiable)"),
    ("Notice period - 2 months", "notice_period", "2 months"),
    ("Immediate joiner", "notice_period", "Immediate joiner"),
    ("Serving notice period, last working day 15 Jan 2027", "notice_period", "Serving notice period, last working day 15 Jan 2027"),
    # Pay outside India (D88): pounds, euros and dollars, however they are written.
    ("Current salary: £85,000", "current_ctc", "£85,000"),
    ("Current salary: £85,000 per annum", "current_ctc", "£85,000 per annum"),
    ("Current base salary: £72k", "current_ctc", "£72k"),
    ("Current pay: GBP 64,500 p.a.", "current_ctc", "GBP 64,500 p.a."),
    ("Expected salary: £90,000 - £100,000", "expected_ctc", "£90,000 - £100,000"),
    ("Desired salary: £90k–£100k a year", "expected_ctc", "£90k–£100k a year"),
    ("Salary expectation: €95,000", "expected_ctc", "€95,000"),
    ("Salary expectations: 95.000 € per year", "expected_ctc", "95.000 € per year"),
    ("Expected salary: 95 000 EUR", "expected_ctc", "95 000 EUR"),
    ("Expected pay: 80k-90k EUR", "expected_ctc", "80k-90k EUR"),
    ("Current compensation: $145,000 per year", "current_ctc", "$145,000 per year"),
    ("Expected salary: USD 150k to 165k", "expected_ctc", "USD 150k to 165k"),
])
def test_stated_on_a_resume(line, key, text) -> None:
    resume = f"ASHA TESTCASE\nBengaluru\n{line}\nEXPERIENCE\nBackend Engineer, Northwind (2019 - 2024)"
    found = pay.from_resume(resume)
    assert list(found) == [key]
    assert found[key]["text"] == text and found[key]["source"] == "resume"
    # The quote is the resume's own words, at the place recorded.
    q = found[key]
    assert resume[q["start"]:q["start"] + len(q["quote"])] == q["quote"] and text in q["quote"]


@pytest.mark.parametrize("line", [
    "Managed a CTC budget of 18 LPA per hire for the team",
    "Reduced salary processing from 3 days to 4 hours",
    "Saved 30 lakhs a year in cloud spend",
    "Built the notice board service with 30 days of history",
    "CTC: 18 LPA",  # current or expected? It doesn't say.
    "Salary: £85,000",  # the same, in pounds
    "Cut cloud spend by £120,000 per year",
    "Senior Engineer, Halewood Pay (March 2022 - Present)",
    "Moved €4.2 million a day between current accounts",
])
def test_nothing_is_guessed_from_a_resume(line) -> None:
    assert pay.from_resume(f"ASHA\n{line}\n") == {}


def test_amounts_compare_only_when_they_are_clear() -> None:
    assert pay.lakhs("18 LPA") == (18, 18)
    assert pay.lakhs("24-26 LPA") == (24, 26)
    assert pay.lakhs("₹18,00,000 per annum") == (18, 18)
    assert pay.lakhs("1.2 Cr") == (120, 120)
    assert pay.lakhs("1,50,000 per month") == (18, 18)
    for unclear in ("18", "Negotiable", "$120,000", "", None,
                    # Never read as rupees: there is no exchange rate here.
                    "£85,000", "£85k", "85k GBP", "€95,000", "95.000 €", "95,000 EUR", "Eur 95,000", "85,000 pounds", "95,000 euros"):
        assert pay.lakhs(unclear) is None


# ------------------------------------------------------------- spreadsheets


NAUKRI = ("Name,Email ID,Mobile No,Current Designation,Key Skills,Current CTC,Expected CTC,Notice Period\n"
          "Asha Testcase,asha@example.com,9876543210,Backend Engineer,Python,18 LPA,24 LPA,60 days\n"
          "Bo Testcase,bo@example.com,9876543211,Backend Engineer,Go,,,\n")


async def _role(client, org="PayCo") -> str:
    await register_user(client, email=f"r@{org.lower()}.example.com", organization_name=org)
    goal = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "R."})).json()["id"]
    return goal


async def _publish(session_factory, goal_id) -> None:
    from recruiter_ai.domain.models.hiring import HiringGoal

    async with session_factory() as s:
        (await s.get(HiringGoal, UUID(goal_id))).status = "published"
        await s.commit()


async def _import(client, goal_id, text=NAUKRI) -> dict:
    files = {"file": ("naukri.csv", io.BytesIO(text.encode()), "text/csv")}
    preview = (await client.post(f"/v1/hiring-goals/{goal_id}/candidates/csv/preview", files=files)).json()
    files = {"file": ("naukri.csv", io.BytesIO(text.encode()), "text/csv")}
    res = await client.post(f"/v1/hiring-goals/{goal_id}/candidates/csv/import", files=files,
                            data={"mapping": json.dumps(preview["suggested_mapping"])})
    assert res.status_code == 201, res.text
    return {"preview": preview, "result": res.json()}


def test_the_usual_column_names_are_recognised() -> None:
    m = csv_import.suggest_mapping(["Name", "Annual Salary", "Expected Salary", "Notice period/ Availability to join"])
    assert m["current_ctc"] == "Annual Salary" and m["expected_ctc"] == "Expected Salary"
    assert m["notice_period"] == "Notice period/ Availability to join"


async def test_pay_in_pounds_is_shown_and_never_compared_as_rupees(client, session_factory) -> None:
    s = await seed(client, session_factory, "gbp")
    await client.put(f"/v1/applications/{s['app_id']}/pay", json={"current_ctc": "£85,000", "expected_ctc": "£95,000"})
    said = await ask(session_factory, s, "What is Asha's expected pay?")
    assert "expected pay £95,000" in said and "CTC" not in said
    said = await ask(session_factory, s, "Who fits a budget of 25 LPA?")
    assert "£95,000" in said.split("Not stated, or not clear enough to compare")[1]


async def test_a_spreadsheet_import_keeps_them(client, session_factory) -> None:
    goal = await _role(client)
    await _publish(session_factory, goal)
    out = await _import(client, goal)
    assert {"current_ctc", "expected_ctc", "notice_period"} <= set(out["preview"]["suggested_mapping"])
    rows = {r["candidate"]["name"]: r["candidate"]["pay"] for r in (await client.get(f"/v1/hiring-goals/{goal}/applications")).json()}
    asha = rows["Asha Testcase"]
    assert (asha["current_ctc"]["text"], asha["expected_ctc"]["text"], asha["notice_period"]["text"]) == ("18 LPA", "24 LPA", "60 days")
    assert asha["current_ctc"]["source_label"] == "From the spreadsheet you imported"
    assert rows["Bo Testcase"] == {"current_ctc": None, "expected_ctc": None, "notice_period": None, "mentioned": None}

    # Not in what the Twin reads to judge them.
    async with session_factory() as s:
        for text in (await s.execute(select(ResumeArtifact.extracted_text))).scalars():
            assert "18 LPA" not in (text or "") and "60 days" not in (text or "")


async def test_importing_again_fills_what_was_missing(client, session_factory) -> None:
    """People imported before these fields existed get them from the same file."""
    goal = await _role(client)
    await _publish(session_factory, goal)
    await _import(client, goal, "Name,Email\nAsha Testcase,asha@example.com\n")
    again = await _import(client, goal)
    assert again["result"]["already_on_role"] == 1
    rows = {r["candidate"]["name"]: r["candidate"]["pay"] for r in (await client.get(f"/v1/hiring-goals/{goal}/applications")).json()}
    assert rows["Asha Testcase"]["notice_period"]["text"] == "60 days"


# ------------------------------------------------------------------ editing


async def test_the_recruiter_can_edit_and_clear_them(client, session_factory) -> None:
    s = await seed(client, session_factory, "pay1")
    url = f"/v1/applications/{s['app_id']}"
    assert (await client.get(url)).json()["pay"]["current_ctc"] is None
    res = await client.put(f"{url}/pay", json={"current_ctc": " 18 LPA ", "notice_period": "60 days"})
    assert res.status_code == 200, res.text
    got = (await client.get(url)).json()["pay"]
    assert got["current_ctc"]["text"] == "18 LPA" and got["current_ctc"]["source"] == "recruiter" and got["expected_ctc"] is None
    # Clearing one leaves the others; what was not sent is untouched.
    got = (await client.put(f"{url}/pay", json={"current_ctc": ""})).json()
    assert got["current_ctc"] is None and got["notice_period"]["text"] == "60 days"
    assert (await client.put(f"{url}/pay", json={"current_ctc": "x" * 81})).status_code == 422


def test_what_the_recruiter_wrote_is_never_overwritten() -> None:
    old = pay.merge({}, {"current_ctc": {"text": "20 LPA", "source": "recruiter"}, "notice_period": {"text": None, "source": "recruiter"}})
    new = pay.merge(old, {"current_ctc": {"text": "18 LPA", "source": "resume"}, "notice_period": {"text": "60 days", "source": "resume"}})
    assert new["current_ctc"]["text"] == "20 LPA" and new["notice_period"]["text"] is None


async def test_another_workspace_can_neither_see_nor_change_them(client, session_factory) -> None:
    s = await seed(client, session_factory, "pay2")
    await client.put(f"/v1/applications/{s['app_id']}/pay", json={"current_ctc": "18 LPA"})
    await register_user(client, email="o@payother.example.com", organization_name="payother")
    assert (await client.put(f"/v1/applications/{s['app_id']}/pay", json={"current_ctc": "1 LPA"})).status_code == 404
    assert (await client.get(f"/v1/applications/{s['app_id']}")).status_code == 404
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(s["app_id"]))
        assert (await ss.get(Candidate, app.candidate_id)).pay["current_ctc"]["text"] == "18 LPA"


async def test_compare_shows_them(client, session_factory) -> None:
    s = await seed(client, session_factory, "pay3")
    other = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Bo", "email": "bo@example.com"})).json()
    await client.put(f"/v1/applications/{s['app_id']}/pay", json={"expected_ctc": "24 LPA"})
    res = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/compare", params={"ids": [s["app_id"], other["application_id"]]})).json()
    assert res["people"][0]["pay"]["expected_ctc"]["text"] == "24 LPA" and res["people"][1]["pay"]["expected_ctc"] is None


async def test_export_and_erasure_cover_them(client, session_factory) -> None:
    s = await seed(client, session_factory, "pay4")
    await client.put(f"/v1/applications/{s['app_id']}/pay", json={"current_ctc": "18.75 LPA", "notice_period": "47 days"})
    org = UUID(s["org_id"])
    async with session_factory() as ss:
        cid = (await ss.get(CandidateApplication, UUID(s["app_id"]))).candidate_id
        actor = (await ss.execute(select(Membership.user_id).where(Membership.organization_id == org))).scalar_one()
        dumped = json.dumps(await export_candidate(ss, organization_id=org, candidate_id=cid))
        assert "18.75 LPA" in dumped and "47 days" in dumped
        await erase_candidate(ss, organization_id=org, candidate_id=cid, actor_user_id=actor)
        await ss.commit()
    async with session_factory() as ss:
        assert (await ss.get(Candidate, cid)).pay == {}
        assert "18.75 LPA" not in json.dumps(await export_candidate(ss, organization_id=org, candidate_id=cid))
    assert (await client.put(f"/v1/applications/{s['app_id']}/pay", json={"current_ctc": "1 LPA"})).status_code == 409


# ------------------------------------------------------ resumes already read


async def test_resumes_read_before_this_existed_are_filled_in(client, session_factory) -> None:
    s = await seed(client, session_factory, "pay5")
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(s["app_id"]))
        ss.add(ResumeArtifact(
            id=uuid4(), organization_id=UUID(s["org_id"]), candidate_id=app.candidate_id, application_id=app.id, s3_key="k",
            content_sha256="0" * 64, file_name="r.pdf", mime_type="application/pdf", parse_status="success",
            extracted_text="ASHA\nCurrent CTC: 18 LPA\n"))
        await ss.commit()
    assert await pay.read_older_resumes(session_factory) == 1
    assert (await client.get(f"/v1/applications/{s['app_id']}")).json()["pay"]["current_ctc"]["quote"] == "Current CTC: 18 LPA"
    assert await pay.read_older_resumes(session_factory) == 0  # each person once


# ----------------------------------------------------------------- the Twin


@pytest.mark.parametrize("asked", [
    "What is Asha's current CTC?", "Who can join within 30 days?", "What is the notice period for everyone?",
    "Who fits a budget of 25 LPA?", "Is Asha within our budget?", "what salary does she expect", "Who is an immediate joiner?",
])
def test_questions_about_pay_are_recognised(asked) -> None:
    q = journey.match(asked)
    assert q is not None and q.kind == "pay"


@pytest.mark.parametrize("asked", ["Who has worked on payments?", "Who has payroll experience?", "Who has managed a budget?"])
def test_work_about_money_is_not_a_question_about_pay(asked) -> None:
    q = journey.match(asked)
    assert q is None or q.kind != "pay"


async def test_the_twin_answers_from_the_record_or_says_not_stated(client, session_factory) -> None:
    s = await seed(client, session_factory, "pay6")
    await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Bo Testcase", "email": "bo@example.com"})
    await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Cy Testcase", "email": "cy@example.com"})
    await client.put(f"/v1/applications/{s['app_id']}/pay", json={"current_ctc": "18 LPA", "expected_ctc": "24 LPA", "notice_period": "60 days"})
    bo = next(r for r in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/applications")).json() if r["candidate"]["name"].startswith("Bo"))
    await client.put(f"/v1/applications/{bo['application_id']}/pay", json={"expected_ctc": "32 LPA", "notice_period": "Immediate"})

    said = await ask(session_factory, s, "What is everyone's current CTC?")
    assert "Asha Testcase: current pay 18 LPA" in said and "Bo Testcase: current pay not stated" in said

    said = await ask(session_factory, s, "Who fits a budget of 25 LPA?")
    within, rest = said.split("Above 25 LPA")
    assert "Asha Testcase" in within and "Bo Testcase" in rest and "Cy Testcase" in rest.split("Nothing on record")[1]

    said = await ask(session_factory, s, "Who can join within 30 days?")
    within, rest = said.split("Longer than 30 days")
    assert "Bo Testcase" in within and "Asha Testcase" in rest

    # A question about both gets both.
    said = await ask(session_factory, s, "What is Asha's notice period and expected CTC?")
    assert "expected pay 24 LPA" in said and "notice period 60 days" in said and "current pay" not in said
    said = await ask(session_factory, s, "What is the salary and notice period for everyone?")
    assert "Bo Testcase: current pay not stated, expected pay 32 LPA, notice period Immediate" in said
    said = await ask(session_factory, s, "Who can join within 30 days, and what is their expected CTC?")
    assert "Bo Testcase: notice period Immediate, expected pay 32 LPA" in said.split("Longer than 30 days")[0]
    said = await ask(session_factory, s, "What is the notice period for everyone?")
    assert "CTC" not in said and "pay" not in said

    # No budget is kept on a role, and the Twin doesn't pretend there is one.
    assert "no budget on record" in (await ask(session_factory, s, "Who is within our budget?")).lower()


async def test_reading_a_resume_keeps_what_it_states(client, session_factory) -> None:
    from recruiter_ai.domain.models.candidate import CandidateProcessingJob
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.twin.runtime import _stage_parsing

    s = await seed(client, session_factory, "pay7")
    async with session_factory() as ss:
        app = await ss.get(CandidateApplication, UUID(s["app_id"]))
        artifact = ResumeArtifact(
            id=uuid4(), organization_id=UUID(s["org_id"]), candidate_id=app.candidate_id, application_id=app.id, s3_key="k",
            content_sha256="1" * 64, file_name="r.pdf", mime_type="application/pdf", parse_status="pending",
            extracted_text="ASHA TESTCASE\nBackend Engineer, Northwind (2019 - 2024)\nBuilt Python services for payments.\n"
                           "Expected CTC: 24 LPA | Notice Period: 60 days\n")
        ss.add(artifact)
        await ss.flush()
        job = CandidateProcessingJob(id=uuid4(), organization_id=UUID(s["org_id"]), hiring_goal_id=UUID(s["goal_id"]),
                                     application_id=app.id, resume_artifact_id=artifact.id, status="running", current_stage="parsing")
        ss.add(job)
        await ss.commit()
    assert await _stage_parsing(session_factory, None, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), job.id)
    got = (await client.get(f"/v1/applications/{s['app_id']}")).json()["pay"]
    assert got["expected_ctc"]["text"] == "24 LPA" and got["notice_period"]["quote"] == "Notice Period: 60 days"


@pytest.mark.parametrize("q", ["What notice period can we accept?", "what salary can we offer?", "How far can the client stretch on CTC?"])
def test_what_the_role_allows_is_not_a_candidate_pay_question(q) -> None:
    """Merged with the Twin chat: what the role allows is not on any candidate's record."""
    from recruiter_ai.twin.search_room import journey

    assert journey.match(q) is None or journey.match(q).kind != "pay"


async def test_the_jobs_own_pay_is_the_budget_on_record(client, session_factory) -> None:
    """Simulation 2026-12-20: with "₹32–45 lakh a year" on the job page the Twin said "This role has no budget on record"."""
    from recruiter_ai.domain.models.public_job import PublicJob

    s = await seed(client, session_factory, "pay7")
    await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Bo Testcase", "email": "bo@example.com"})
    await client.put(f"/v1/applications/{s['app_id']}/pay", json={"expected_ctc": "24 LPA"})
    bo = next(r for r in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/applications")).json() if r["candidate"]["name"].startswith("Bo"))
    await client.put(f"/v1/applications/{bo['application_id']}/pay", json={"expected_ctc": "32 LPA"})
    from recruiter_ai.domain.public_jobs import CreatePublicJobInput, create_public_job
    from recruiter_ai.domain.repositories import TenantRepository

    async with session_factory() as db:
        assert not (await db.execute(select(PublicJob).where(PublicJob.hiring_goal_id == UUID(s["goal_id"])))).scalars().first()
        await create_public_job(db, TenantRepository(db, UUID(s["org_id"])), hiring_goal_id=UUID(s["goal_id"]),
                                data=CreatePublicJobInput(public_title="Backend Engineer", public_description="Build it.", pay="₹20–26 lakh a year"))
        await db.commit()
    said = await ask(session_factory, s, "Who is within our budget?")
    assert "no budget on record" not in said.lower()
    within, rest = said.split("Above the job's pay of ₹20–26 lakh a year")
    assert "Asha Testcase" in within and "Bo Testcase" in rest


def test_hinglish_days_are_days() -> None:
    assert pay.days("60 din mein") == 60 and pay.days("2 hafte") == 14 and pay.days("3 mahine") == 90


async def test_a_question_with_a_pay_limit_and_a_notice_limit_applies_both(client, session_factory) -> None:
    """Simulation 2026-12-20: "Kaun kaun 45 LPA ke andar hai aur 60 din mein join kar sakta hai?" listed everyone, unfiltered."""
    s = await seed(client, session_factory, "pay8")
    for name in ("Bo Testcase", "Cy Testcase", "Di Testcase"):
        await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": name, "email": f"{name[:2].lower()}@example.com"})
    rows = {r["candidate"]["name"][:2]: r["application_id"] for r in (await client.get(f"/v1/hiring-goals/{s['goal_id']}/applications")).json()}
    await client.put(f"/v1/applications/{rows['As']}/pay", json={"expected_ctc": "40 LPA", "notice_period": "45 days"})  # both fit
    await client.put(f"/v1/applications/{rows['Bo']}/pay", json={"expected_ctc": "55 LPA", "notice_period": "30 days"})  # pay over
    await client.put(f"/v1/applications/{rows['Cy']}/pay", json={"expected_ctc": "36 LPA", "notice_period": "90 days"})  # notice over
    await client.put(f"/v1/applications/{rows['Di']}/pay", json={"expected_ctc": "36 LPA"})  # notice unstated
    said = await ask(session_factory, s, "Kaun kaun 45 LPA ke andar hai aur 60 din mein join kar sakta hai?")
    fits, rest = said.split("Outside one or both")
    outside, unsaid = rest.split("Not stated")
    assert "Within 45 LPA (expected pay) and can join within 60 days" in fits and "Asha Testcase" in fits
    assert "Bo Testcase" in outside and "Cy Testcase" in outside and "Di Testcase" in unsaid
