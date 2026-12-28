"""D40 (founder, approved as "d39", 17 Dec 2026): complete job dates may show that a number of years isn't met.
Anything short of complete leaves the requirement open, as before (D36)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.test_sim_p10_experience_sum import TODAY, apply, judged, req
from recruiter_ai.intelligence import work_history as wh

SHORT = """MEERA SYNTHETIC
Backend Engineer | Bengaluru

EXPERIENCE
Backend Engineer, Northwind (Jan 2025 - Present)
Built payment services in Python.
Software Engineer, Contoso (July 2023 - Dec 2024)
Ran PostgreSQL and Redis.
Career break, family (Jan 2023 - June 2023)

EDUCATION
B.Tech, Some College
2018 - 2022
"""
YEARS = "5+ years of backend engineering experience"


def settle(text: str, name: str = YEARS, state: str = "unknown", description: str = ""):
    r = req(name, description)
    j = judged(r, state)
    return j, apply(r, j, text)


@pytest.mark.parametrize("state", ["unknown", "partially_supported", "supported"])
@pytest.mark.parametrize("name", [YEARS, "5+ years of experience"])
def test_complete_dates_show_it_is_not_met(name, state) -> None:
    j, quotes = settle(SHORT, name, state)
    assert j.state == "contradicted" and j.unknowns == []
    assert j.reason.startswith("Jobs on the resume add up to 3 years 6 months") and j.reason.endswith("You asked for 5 or more.")
    assert [(q.state, SHORT[q.start:q.end]) for q in quotes] == [
        ("contradicted", "Backend Engineer, Northwind (Jan 2025 - Present)"),
        ("contradicted", "Software Engineer, Contoso (July 2023 - Dec 2024)")]


@pytest.mark.parametrize("change", [
    ("(July 2023 - Dec 2024)", "(2023 - 2024)"),  # a job without months
    ("Career break", "Freelance Consultant, Self (2016 - 2021)\nCareer break"),  # a job written another way
    ("Career break", "Backend Engineer, Initech\nCareer break"),  # a job with no dates
    ("Career break", "Worked on billing at Initech since 2017\nCareer break"),
    ("Career break", "Research Assistant, University of Pune (Jan 2015 - Dec 2018)\nCareer break"),
    ("Career break", "Earlier roles at Initech, '16 to '19\nCareer break"),
    ("| Bengaluru", "| 8+ years of experience"),  # the resume says more than its dates
    ("EDUCATION", "SKILLS\nPython\nCAREER BEFORE 2020\nEngineer, Initech (Jan 2015 - Dec 2018)\nEDUCATION"),  # under a heading we don't know
])
def test_anything_the_dates_leave_out_keeps_it_open(change) -> None:
    text = SHORT.replace(*change)
    assert text != SHORT
    j, quotes = settle(text)
    assert j.state == "unknown" and quotes == []


def test_years_in_a_nearby_field_are_for_a_person_to_weigh() -> None:
    nearby = SHORT.replace("Career break", "QA Engineer, Initech (Jan 2018 - Dec 2022)\nCareer break")
    assert settle(nearby)[0].state == "unknown"
    far = SHORT.replace("Career break", "Sales Manager, Initech (Jan 2018 - Dec 2022)\nCareer break")
    assert settle(far)[0].state == "contradicted"
    assert settle(far, "5+ years of experience")[0].state == "supported"  # any work counts here


def test_years_of_one_skill_and_upper_limits_are_never_ruled_out_by_dates() -> None:
    for name in ("5+ years of Python", "5 years of Kafka in production", "Fewer than 5 years of experience", "No more than 5 years of experience"):
        assert settle(SHORT, name)[0].state == "unknown", name


async def _read(settings, session_factory, tmp_path, monkeypatch, *, name: str, second: dict | None = None):
    from sqlalchemy import select

    from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision, RequirementJudgment
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    root = Path(__file__).resolve().parents[3]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from evals.twinlab.run import load_cases, run_case

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    case = dict(load_cases(root / "evals" / "cases" / "j0")["be-01-positive"])
    case["resume"] = SHORT
    first = case["role"]["requirements"][0]
    case["role"] = {**case["role"], "requirements": [{**first, "name": name, "description": "", "type": "experience"}]}

    class Model(FakeProvider):
        async def complete_json(self, *, schema_name, system="", messages=(), **kwargs):
            return json.dumps({
                "ExtractResult": {"spans": [], "candidate_function_source_spans": []},
                "JudgeResult": {"judgments": [{"requirement_key": "R1", "state": "unknown", "reason": "x"}],
                                "function_match": "unknown", "function_reason": "x"},
                "SecondOpinionResult": {"state": "supported", "quote": "", "reason": "Looks like five years to me."},
                "SynthesizeResult": {"decision_type": "promising", "reason": "x", "next_action": "x"},
            }.get(schema_name, {}))

    llm = build_gateway(settings, {"gemini": Model("gemini", {})})
    record = await run_case(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)
    assert record["error"] is None, record["error"]
    async with session_factory() as s:
        j = (await s.execute(select(RequirementJudgment))).scalar_one()
        d = (await s.execute(select(Decision))).scalar_one()
        cited = (await s.execute(select(CandidateEvidence).where(CandidateEvidence.id.in_(j.evidence_ids or [])))).scalars().all()
        return j, d, cited


async def test_the_twins_view_is_not_a_match_and_the_decision_stays_the_recruiters(settings, session_factory, tmp_path, monkeypatch) -> None:
    j, d, cited = await _read(settings, session_factory, tmp_path, monkeypatch, name=YEARS)
    # The sum is arithmetic: a model that thinks otherwise doesn't change it.
    assert j.state == "contradicted" and "3 years 6 months" in j.reason
    assert d.lane == "3" and d.eligibility_status == "ineligible" and d.created_by == "twin" and d.next_action != "recruiter_reject"
    assert len(cited) == 2 and all(e.verified and e.state == "contradicted" and e.verbatim_text in SHORT for e in cited)
    async with session_factory() as s:
        from sqlalchemy import func, select

        from recruiter_ai.domain.models.investigation import Investigation
        from recruiter_ai.domain.models.journey import CandidateMessage
        assert (await s.execute(select(func.count()).select_from(CandidateMessage))).scalar_one() == 0
        assert (await s.execute(select(func.count()).select_from(Investigation))).scalar_one() == 0  # nothing left to ask


async def test_years_of_a_skill_still_go_to_a_question(settings, session_factory, tmp_path, monkeypatch) -> None:
    j, d, _ = await _read(settings, session_factory, tmp_path, monkeypatch, name="5+ years of Python")
    assert j.state == "unknown" and d.lane != "3"


def test_no_one_is_told_the_resume_denied_it() -> None:
    from recruiter_ai.domain.interview_plan import question_for
    from recruiter_ai.intelligence.explanation import compose_explanation

    assert "haven't done it" not in question_for(YEARS, "contradicted")["why"]
    said = compose_explanation(lane="3", eligibility_reason="", must_haves=[(YEARS, "contradicted")], function_state={})
    assert f"Not met, going by the resume: {YEARS}." in said


def test_the_labelled_resumes_are_never_wrongly_ruled_out() -> None:
    """Every J0 resume that states or shows enough: asked for one year, none is said to fall short."""
    import yaml

    root = Path(__file__).resolve().parents[3] / "evals" / "cases" / "j0"
    for f in sorted(root.glob("*-01-positive.yaml")):
        text = yaml.safe_load(f.read_text())["resume"]
        r = req("1+ years of experience")
        j = judged(r, "unknown")
        wh.apply_work_dates([r], [j], text, role_function=None, today=TODAY)
        assert j.state != "contradicted", f.name
