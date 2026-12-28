"""Recruiter run (23 Dec 2026): jobs left out of a sum without a word, columns read across, a
question labelled with the wrong requirement, and a requirement that moved though nobody spoke to it.

Every resume here is made up for the test; none is from the recruiter run."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from tests.test_candidate_journey import seed
from tests.test_candidate_story import quoted
from tests.test_interviewer_link import judged as store_judgment
from tests.test_sim_p10_experience_sum import TODAY, apply, judged, req
from recruiter_ai.agents.investigation import EvidenceGap, InvestigationAgent
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision
from recruiter_ai.intelligence import work_history as wh
from recruiter_ai.intelligence.resume import extract_text_from_pdf
from recruiter_ai.llm.schemas import PlanScreeningResult

# ------------------------------------------------------------------ years

VAGUE = """TARA TESTCASE
Pune

EXPERIENCE
Senior Engineer, Harbourline Insurance
Aug 2022 - Present
Runs the policy service in Java.
Software Engineer, Fjordtrip
Nov 2019 - Jul 2022
Booking APIs.
"""


def settle(text, name, state="unknown", function="Software Engineering"):
    r = req(name, "")
    j = judged(r, state)
    quotes = wh.apply_work_dates([r], [j], text, role_function=function, today=TODAY)
    return j, quotes


def test_a_job_left_out_of_the_sum_is_named_with_the_reason() -> None:
    j, _ = settle(VAGUE, "5+ years of backend engineering experience")
    assert j.state == "unknown"
    assert j.reason == ("Jobs on the resume add up to 2 years 9 months: Nov 2019 to Jul 2022 (2 years 9 months). "
                        "Not counted: Aug 2022 to now (4 years 5 months) as Senior Engineer, because the title doesn't say it was "
                        "software engineering work. You asked for 5 or more.")


def test_a_job_in_another_field_is_named_too() -> None:
    text = VAGUE.replace("Senior Engineer, Harbourline", "Product Manager, Harbourline")
    j, _ = settle(text, "5+ years of backend engineering experience")
    assert "Not counted: Aug 2022 to now (4 years 5 months) as Product Manager." in j.reason


SELLER = """NOOR TESTCASE
Leeds

EXPERIENCE
Account Executive, Quillstack, Leeds
Feb 2026 - Present
Closing new contracts.
Business Development Representative, Quillstack, Leeds
Jan 2023 - Jan 2026
Booked meetings for the closing team.
"""


@pytest.mark.parametrize("state", ["unknown", "supported"])
def test_booking_meetings_is_not_counted_as_closing(state) -> None:
    j, _ = settle(SELLER, "3+ years as an Account Executive", state, function="Sales")
    assert j.state == ("partially_supported" if state == "supported" else "unknown")  # asked about, never ruled out on a title
    assert "add up to 11 months" in j.reason
    assert "Not counted: Jan 2023 to Jan 2026 (3 years 1 month) as Business Development Representative, because that is booking meetings, not closing." in j.reason


def test_years_in_sales_still_count_every_sales_job() -> None:
    j, _ = settle(SELLER, "3+ years of sales experience", function="Sales")
    assert j.state == "supported" and "Not counted" not in j.reason


def test_a_year_inside_an_email_address_is_not_an_undated_job() -> None:
    text = """OMAR TESTCASE
Pune | omar.t1998@example.com | linkedin.com/in/omar-2019-sample-000

EXPERIENCE
Software Engineer, Fjordtrip
Jan 2025 - Present
Booking APIs.
"""
    j, _ = settle(text, "5+ years of backend engineering experience")
    assert j.state == "contradicted"


# ------------------------------------------------------------------ two columns


def pdf(*lines: tuple[float, float, str]) -> bytes:
    """A one-page PDF with each piece of text at (x, distance from the top)."""
    def esc(t: str) -> str:
        return t.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
    stream = "\n".join(f"BT /F1 9 Tf {x} {800 - y} Td ({esc(t)}) Tj ET" for x, y, t in lines).encode("latin-1")
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
            b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, at = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (i, o)
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % xref


LEFT = ["Skills", "Kotlin", "Java", "PostgreSQL", "Kafka", "Education", "B.E., 2017", "Languages", "Marathi"]
RIGHT = ["Experience", "Senior Software Engineer, Pebble Lending", "Mar 2022 - Present", "Loan ledger in Kotlin for five teams.",
         "Software Engineer, Pebble Lending", "Feb 2019 - Feb 2022", "Java services for credit checks."]


def two_columns(right_x: float = 230) -> bytes:
    return pdf((40, 40, "TARA TESTCASE"), (40, 56, "Backend engineer in lending, Kotlin first and Java when it is needed, based in Pune and open to travel"),
               *((40, 90 + 14 * i, t) for i, t in enumerate(LEFT)), *((right_x, 90 + 17 * i, t) for i, t in enumerate(RIGHT)))


def test_two_columns_are_read_one_after_the_other() -> None:
    text = extract_text_from_pdf(two_columns())
    lines = text.split("\n")
    assert lines[0] == "TARA TESTCASE" and lines[1].startswith("Backend engineer in lending")
    assert "\n".join(LEFT) in text and "\n".join(RIGHT) in text
    assert wh.work_dates(text, TODAY).jobs[1].title == "Software Engineer"


@pytest.mark.parametrize("rows", [
    # Dates set against the right margin belong to the line they are on.
    [("Experience", ""), ("Senior Software Engineer, Pebble", "Mar 2022 - Present"), ("Loan ledger in Kotlin", ""),
     ("Software Engineer, Pebble", "Feb 2019 - Feb 2022"), ("Education", ""), ("B.E., Pune", "2015 - 2019"), ("Skills", ""), ("Kotlin", "")],
    # Headings in the margin, with what they head beside them.
    [("Experience", "Senior Software Engineer, Pebble, Mar 2022 - Present"), ("", "Loan ledger in Kotlin"), ("", "Payments in Java"),
     ("Education", "B.E., Pune"), ("Skills", "Kotlin, Java")],
])
def test_a_page_that_is_not_in_columns_is_read_across(rows) -> None:
    text = extract_text_from_pdf(pdf((40, 40, "TARA TESTCASE"), *(
        (x, 80 + 15 * i, t) for i, row in enumerate(rows) for x, t in zip((40, 330), row, strict=True) if t)))
    for left, right in rows:
        assert " ".join(x for x in (left, right) if x) in text


# ------------------------------------------------------------------ the question


class Planner:
    def __init__(self, asks_about):
        self.asks_about, self.seen = asks_about, ""

    async def complete_structured(self, *, messages, **_):
        self.seen = "\n".join(m.text for m in messages)
        return SimpleNamespace(output=PlanScreeningResult(purpose="p", first_question="Which streaming tools have you run yourself?", reason="r",
                                                          asks_about=self.asks_about), trace=None)


def gap(name: str) -> EvidenceGap:
    return EvidenceGap(requirement_id=uuid4(), requirement_name=name, importance="must_have", current_state="unknown", reason="Not mentioned.")


@pytest.mark.parametrize("said, index", [("G2", 1), ("g2", 1), ("G1", 0), ("G9", 0), (None, 0)])
async def test_the_question_is_filed_under_what_it_asks(said, index) -> None:
    gaps = [gap("Pune office"), gap("Event streaming")]
    planner = Planner(said)
    plan = await InvestigationAgent(planner).plan_screening_session(gaps)
    assert plan.target_requirement_id == gaps[index].requirement_id
    assert "G1: Pune office" in planner.seen and "G2: Event streaming" in planner.seen


# ------------------------------------------------------------------ what the page says


async def test_two_readings_that_disagree_are_said_to_and_the_words_are_shown(client, session_factory) -> None:
    from uuid import UUID

    from sqlalchemy import update

    from recruiter_ai.domain.models.evidence import CandidateEvidence, RequirementJudgment
    s = await seed(client, session_factory, "rrj1")
    await store_judgment(session_factory, s, "unknown")
    await quoted(session_factory, s, "I will not move and can visit once a week")
    async with session_factory() as ss:
        await ss.execute(update(CandidateEvidence).where(CandidateEvidence.application_id == UUID(s["app_id"])).values(state="contradicted"))
        await ss.execute(update(RequirementJudgment).where(RequirementJudgment.application_id == UUID(s["app_id"])).values(
            unknowns=[{"text": "Two readings disagreed on Python; a recruiter or a question should settle it."}]))
        await ss.commit()
    [r] = (await client.get(f"/v1/applications/{s['app_id']}/story")).json()["requirements"]
    assert r["verdict"] == "open" and r["resume"] == ["I will not move and can visit once a week"]
    assert r["note"] == "I read this line two ways, so I haven't settled it. Please decide from their words."


# ------------------------------------------------------------------ after an answer


@pytest.mark.parametrize("settles", [True, False])
async def test_an_answer_changes_only_what_it_speaks_to(client, settings, session_factory, monkeypatch, tmp_path, settles) -> None:
    import json

    from sqlalchemy import select

    from tests.safety_support import ScriptedModel, gateways
    from tests.test_repeat_reads import ANSWER, _asked
    from recruiter_ai.domain.models.evidence import RequirementJudgment
    from recruiter_ai.domain.models.hiring import Requirement
    from recruiter_ai.domain.models.twin_run import TimelineEvent
    from recruiter_ai.domain.repositories import TenantRepository
    from recruiter_ai.twin.runtime import process_candidate_job

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    from tests import test_repeat_reads
    made = test_repeat_reads.make_reading

    async def two_requirements(factory):
        r = await made(factory)
        async with factory() as ss:
            ss.add(Requirement(id=uuid4(), organization_id=r.organization_id, hiring_goal_id=r.goal_id, version=1, name="Pune office",
                               description="In the Pune office", importance="must_have", type="constraint", source="recruiter",
                               confirmation_state="confirmed"))
            await ss.commit()
        return r

    monkeypatch.setattr(test_repeat_reads, "make_reading", two_requirements)
    r, token = await _asked(settings, session_factory)
    async with session_factory() as ss:
        names = {q.id: q.name for q in (await ss.execute(select(Requirement))).scalars()}
    assert (await client.post(f"/v1/s/{token}", json={"response_text": ANSWER})).status_code == 200

    class Both(ScriptedModel):
        async def complete_json(self, *, schema_name, **kwargs):
            reply = json.loads(await super().complete_json(schema_name=schema_name, **kwargs))
            if schema_name == "ExtractScreeningEvidenceResult":
                says = "supported" if settles else "unknown"
                reply["evidence_spans"] = [
                    *[{"requirement_name": "Python", "verbatim_text": "I ran Python at Contoso Data", "proposed_state": says}] * 2,
                    *[{"requirement_name": "Pune office", "verbatim_text": "I ran Python at Contoso Data", "proposed_state": "unknown"}] * 3]
            if schema_name == "JudgeResult":
                reply["judgments"] = [{"requirement_name": n, "state": "supported", "reason": "Read again."} for n in ("Python", "Pune office")]
            return json.dumps(reply)

    llm, emb = gateways(settings, Both())
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    async with session_factory() as ss:
        judged = (await ss.execute(select(RequirementJudgment).order_by(RequirementJudgment.created_at))).scalars().all()
        latest = {names[j.requirement_id]: j.state for j in judged}
        whys = (await ss.execute(select(TimelineEvent.why).where(TimelineEvent.application_id == r.application_id))).scalars().all()
        report = await InvestigationAgent(llm).build_investigation_report(ss, TenantRepository(ss, r.organization_id), r.application_id)
    assert latest["Pune office"] != "supported"  # nobody asked about the office, and nothing was said about it
    assert ("I took verified evidence from their answer." in whys) is settles
    if settles:
        assert latest["Python"] == "supported"
        assert [(f.requirement_name, f.proposed_state) for f in report.findings] == [("Python", "supported")]
        assert "I verified 1 piece of evidence" in report.summary
    else:
        # Said once, under what was asked, and never counted as evidence.
        assert [(f.requirement_name, f.proposed_state) for f in report.findings] == [("Python", "unknown")]
        assert "I verified" not in report.summary
        assert "Their answer doesn't settle anything on the list." in whys


# ------------------------------------------- a headline the jobs don't bear out

HEADLINE = """RAVI TESTCASE
Senior Java Backend Engineer, 9+ years

EXPERIENCE
Office Coordinator, Harbourline Insurance
Aug 2022 - Present
Runs the front desk.
Store Assistant, Fjordtrip
Nov 2019 - Jul 2022
Stock counts.
"""


def test_years_taken_from_a_headline_say_that_the_job_titles_do_not_show_them() -> None:
    j, quotes = settle(HEADLINE, "5+ years of backend engineering experience", state="supported")
    assert j.reason == ("Jobs on the resume add up to 7 years 2 months, but the job titles (Office Coordinator, Store Assistant) don't say it "
                        "was software engineering work. You asked for 5 or more.")
    assert j.state == "supported" and quotes == []  # it says what it saw; what follows from it is unchanged


async def test_the_story_names_the_job_titles_that_made_it_the_recruiters_call(client, session_factory) -> None:
    s = await seed(client, session_factory, "calls1")
    await store_judgment(session_factory, s, "supported")
    async with session_factory() as ss:
        ids = [uuid4(), uuid4()]
        for i, title in zip(ids, ["Office Coordinator", "Store Assistant"], strict=True):
            ss.add(CandidateEvidence(id=i, organization_id=UUID(s["org_id"]), application_id=UUID(s["app_id"]), source_type="resume",
                                     evidence_type="function", verbatim_text=title, state="supported", verified=True,
                                     extraction_version="t", verifier_version="t"))
        await ss.flush()
        d = Decision(id=uuid4(), organization_id=UUID(s["org_id"]), application_id=UUID(s["app_id"]), hiring_goal_id=UUID(s["goal_id"]),
                     decision_type="recruiter_review", lane="4", eligibility_status="pending", reason="r", evidence_ids=[], requirement_states={},
                     function_state={"function_match": "unknown", "evidence_ids": [str(i) for i in ids]}, next_action="n",
                     decision_policy_version="t", created_by="twin")
        ss.add(d)
        await ss.flush()
        (await ss.get(CandidateApplication, UUID(s["app_id"]))).current_decision_id = d.id
        await ss.commit()
    got = (await client.get(f"/v1/applications/{s['app_id']}/story")).json()
    assert got["your_call_because"] == {"job_titles": ["Office Coordinator", "Store Assistant"], "another_field": False}


async def test_nothing_is_said_about_job_titles_when_they_were_not_the_reason(client, session_factory) -> None:
    s = await seed(client, session_factory, "calls2")
    await store_judgment(session_factory, s, "supported")
    assert (await client.get(f"/v1/applications/{s['app_id']}/story")).json()["your_call_because"] is None


# ------------------------------------------- "Senior Developer, Company", and a break between jobs

DEVELOPER = """MIRA TESTCASE
Pune

EXPERIENCE
Senior Developer, Harbourline Insurance, Pune
Apr 2024 - Present
Runs the policy service in Java.
Career break
Mar 2022 - Mar 2024
Travelled.
Developer, Fjordtrip, Pune
Jan 2017 - Feb 2022
Booking APIs.
"""


def test_a_plain_developer_title_beside_the_employer_is_a_title() -> None:
    assert [t.text for t in wh.find_job_titles(DEVELOPER)] == ["Senior Developer", "Developer"]
    j, _ = settle(DEVELOPER, "5+ years of backend engineering experience")
    assert j.state == "supported"
    assert j.reason.startswith("Jobs on the resume add up to 7 years 11 months: Apr 2024 to now")


def test_a_career_break_on_the_line_above_its_dates_is_not_a_job() -> None:
    assert [w.title for w in wh.work_dates(DEVELOPER, TODAY).jobs] == ["Senior Developer", "Developer"]


@pytest.mark.parametrize("line", ["Business Developer, Harbourline", "Reported to the Lead Developer, Harbourline", "Property Developer, Harbourline"])
def test_other_lines_with_the_word_developer_are_not_software_titles(line) -> None:
    text = DEVELOPER.replace("Senior Developer, Harbourline Insurance, Pune", line)
    assert [t.text for t in wh.find_job_titles(text)] == ["Developer"]
