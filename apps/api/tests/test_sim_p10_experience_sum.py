"""Recruiter simulation, problem 10: jobs from June 2018 to November 2022 and March 2024 to now were
called "under the five-year requirement when accounting for gaps". They add up to about seven."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from recruiter_ai.intelligence import work_history as wh

TODAY = date(2026, 12, 17)
SURESH = """SURESH SYNTHETIC
Bengaluru

WORK EXPERIENCE
Senior Backend Engineer, Northwind (Mar 2024 - Present)
Built payment services in Python.
Backend Engineer, Contoso (June 2018 - Nov 2022)
Ran PostgreSQL and Redis.
Career break, family (Dec 2022 - Feb 2024)

EDUCATION
B.Tech, Some College, 2014 - 2018
"""


def total(text: str) -> str | None:
    h = wh.work_dates(text, TODAY)
    return wh.spoken_months(h.months) if h.jobs else None


def test_the_jobs_are_added_up_and_the_gap_is_not_counted_against_them() -> None:
    h = wh.work_dates(SURESH, TODAY)
    assert [SURESH[j.start:j.end] for j in h.jobs] == ["Mar 2024 - Present", "June 2018 - Nov 2022"]
    assert h.months == 34 + 54  # 2 years 10 months and 4 years 6 months
    assert total(SURESH) == "7 years 4 months"


@pytest.mark.parametrize("lines, months", [
    ("Engineer, A (Jan 2020 - Dec 2020)", 12),
    ("Engineer, A | 01/2020 - 12/2020", 12),
    ("Engineer, A (Jan 2020 – Dec 2021)\nEngineer, B (Jan 2021 – Dec 2021)", 24),  # at the same time: counted once
    ("Engineer, A, 2019 to 2021", 24),
    ("Engineer, A (July 2026 till date)", 6),
    ("Engineer, A (Sept'20 - Aug'21)", 12),
    ("Built Python services since 2019", 0),
    ("Cut costs by 20% (2019 to 2021 plan)", 0),
])
def test_ways_a_resume_writes_dates(lines, months) -> None:
    assert wh.work_dates(f"EXPERIENCE\n{lines}\n", TODAY).months == months


@pytest.mark.parametrize("name, description, asked", [
    ("5+ years of backend engineering experience", "", 5), ("Backend experience", "At least 5 years building backend systems", 5),
    ("3-6 years experience", "", 3), ("Python", "Strong Python", None), ("Works well with a 10 year old codebase", "", None),
])
def test_the_years_asked_for(name, description, asked) -> None:
    assert wh.years_asked(name, description) == asked


def req(name: str, description: str = ""):
    return NS(id=uuid4(), name=name, description=description, type="experience", importance="must_have")


def judged(r, state: str, reason: str = "Totals under the five-year requirement when accounting for gaps."):
    return NS(requirement_id=r.id, state=state, reason=reason, unknowns=[{"text": "years"}], evidence_ids=[])


def apply(r, j, text=SURESH, role="Software Engineering"):
    return wh.apply_work_dates([r], [j], text, role_function=role, today=TODAY)


@pytest.mark.parametrize("state", ["unknown", "partially_supported", "not_assessable"])
def test_enough_years_are_established_from_the_dates(state) -> None:
    r = req("5+ years of backend engineering experience")
    j = judged(r, state)
    quotes = apply(r, j)
    assert j.state == "supported" and j.unknowns == []
    assert j.reason == ("Jobs on the resume add up to 7 years 4 months: Mar 2024 to now (2 years 10 months), "
                        "Jun 2018 to Nov 2022 (4 years 6 months). You asked for 5 or more.")
    assert "gap" not in j.reason
    assert [(q.requirement_id, SURESH[q.start:q.end]) for q in quotes] == [
        (r.id, "Senior Backend Engineer, Northwind (Mar 2024 - Present)"), (r.id, "Backend Engineer, Contoso (June 2018 - Nov 2022)")]


def test_too_few_years_is_said_plainly_and_stays_open_when_the_dates_may_not_be_everything() -> None:
    """D36 as amended by D40: only complete dates count against anyone (test_sim_d40_dates_rule_out.py)."""
    text = "EXPERIENCE\nBackend Engineer, A (July 2025 - Present)\nBuilt payments.\nBackend Engineer, B\n"
    for state, after in (("unknown", "unknown"), ("partially_supported", "partially_supported"), ("supported", "partially_supported")):
        r = req("5+ years of backend engineering experience")
        j = judged(r, state)
        assert apply(r, j, text) == []
        assert j.state == after and j.reason.startswith("Jobs on the resume add up to 1 year 6 months") and "You asked for 5 or more." in j.reason


def test_only_what_the_dates_can_show_is_changed() -> None:
    other_field = "EXPERIENCE\nSales Manager, A (Jan 2010 - Present)\nBackend Engineer, B (Jan 2009 - Dec 2009)\n"
    for r, j, text in (
        (q := req("5+ years of Python"), judged(q, "unknown"), SURESH),  # years of one skill: the dates can't say
        (q := req("5+ years of backend engineering experience"), judged(q, "contradicted"), SURESH),  # a denial stands
        (q := req("5+ years of backend engineering experience"), judged(q, "unknown"), "EXPERIENCE\nBackend Engineer, A\n"),  # no dates
        (q := req("5+ years of backend engineering experience"), judged(q, "unknown"), "EXPERIENCE\nBackend Engineer, A (2019 - 2024)\n"),  # could be 4 and a bit
    ):
        before = (j.state, j.reason)
        assert apply(r, j, text) == []
        assert j.state == before[0]
        if text is SURESH or "(" not in text:
            assert j.reason == before[1]
    r = req("5+ years of backend engineering experience")
    j = judged(r, "unknown")
    apply(r, j, other_field)
    assert j.state == "contradicted" and "1 year" in j.reason  # D40: the dates are complete, and years in another field aren't counted
    r = req("5+ years of experience")
    j = judged(r, "unknown")
    apply(r, j, other_field)
    assert j.state == "supported"


async def test_the_twin_reads_seven_years(settings, session_factory, tmp_path, monkeypatch) -> None:
    """Through the whole reading, with a model that gets the sum wrong."""
    import json

    from sqlalchemy import select

    from recruiter_ai.domain.models.evidence import CandidateEvidence, RequirementJudgment
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    root = Path(__file__).resolve().parents[3]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from evals.twinlab.run import load_cases, run_case

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    case = dict(load_cases(root / "evals" / "cases" / "j0")["be-01-positive"])
    case["resume"] = SURESH
    first = case["role"]["requirements"][0]
    case["role"] = {**case["role"], "requirements": [
        {**first, "name": "5+ years of backend engineering experience", "description": "", "type": "experience"}]}

    class Model(FakeProvider):
        async def complete_json(self, *, schema_name, system="", messages=(), **kwargs):
            return json.dumps({
                "ExtractResult": {"spans": [], "candidate_function_source_spans": []},
                "JudgeResult": {"judgments": [{"requirement_key": "R1", "state": "unknown", "reason": "Under five years when accounting for gaps."}],
                                "function_match": "unknown", "function_reason": "x"},
                "SynthesizeResult": {"decision_type": "promising", "reason": "x", "next_action": "x"},
            }.get(schema_name, {}))

    llm = build_gateway(settings, {"gemini": Model("gemini", {})})
    record = await run_case(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)
    assert record["error"] is None, record["error"]
    async with session_factory() as session:
        j = (await session.execute(select(RequirementJudgment))).scalar_one()
        assert j.state == "supported" and "add up to" in j.reason and "gaps" not in j.reason
        cited = (await session.execute(select(CandidateEvidence).where(CandidateEvidence.id.in_(j.evidence_ids)))).scalars().all()
        assert len(cited) == 2 and all(e.verified and SURESH[e.source_locator["start"]:e.source_locator["end"]] == e.verbatim_text for e in cited)


@pytest.mark.parametrize("description", [
    "5+ years in production",
    "Professional backend work for 5 or more years",
    "At least 5 years building backend services",
    "",
])
def test_a_description_repeating_the_years_in_other_words_still_lets_the_dates_count(description) -> None:
    """Simulation 2026-12-20: "5+ years of backend engineering experience" described as "5+ years in
    production" read "Nothing on the resume settles this" over nine years of dated jobs."""
    r = req("5+ years of backend engineering experience", description)
    j = judged(r, "unknown")
    apply(r, j)
    assert j.state == "supported" and j.reason.startswith("Jobs on the resume add up to 7 years 4 months")


@pytest.mark.parametrize(("name", "description", "kind"), [
    ("5+ years of backend engineering experience", "5+ years in production", "Software Engineering"),
    ("5+ years of experience", "5 years in data engineering", "Data Engineering"),  # a description may narrow "any work"
    ("5+ years of backend engineering", "5 years in data engineering", None),  # two fields: the recruiter decides
    ("5+ years of Python", "5+ years of backend engineering", None),  # years of one tool: dates can't show it
    ("5+ years", "5+ years of Python", None),
    ("5+ years", None, ""),
])
def test_the_name_says_which_work_the_years_are_in(name, description, kind) -> None:
    assert wh._what_kind(name, description) == kind


def test_dates_under_titles_that_name_no_field_are_counted_out_loud_and_left_open() -> None:
    """Simulation 2026-12-20: eleven years as "Staff Engineer" read "Nothing on the resume settles this"."""
    text = "EXPERIENCE\nStaff Engineer, Woodgrove Bank (May 2015 - Present)\nLed the Java payment platform.\n"
    r = req("5+ years of backend engineering experience")
    j = judged(r, "unknown")
    assert apply(r, j, text) == []
    assert j.state == "unknown"
    assert j.reason == ("Jobs on the resume add up to 11 years 8 months, but the job titles (Staff Engineer) don't say it was "
                        "software engineering work. You asked for 5 or more.")


@pytest.mark.parametrize(("title", "kind"), [
    ("Senior Developer", "Software Engineering"), ("Developer", "Software Engineering"), ("Programmer Analyst", "Software Engineering"),
    ("Sr. Developer", "Software Engineering"), ("Business Developer", None), ("Real Estate Developer", None), ("Staff Engineer", None),
])
def test_a_bare_developer_title_is_software_work(title, kind) -> None:
    """D58 (PENDING, built as recommended)."""
    from recruiter_ai.intelligence.function_taxonomy import classify_title
    assert classify_title(title) == kind
