"""Recruiter simulation 2026-12-17, problem 3: a "Backend Engineer II" with 4 of
4 must-haves was put on hold and listed below a QA lead with 0 of 4."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import select

from recruiter_ai.agents.shortlisting import ShortlistingAgent
from recruiter_ai.domain.enums import DecisionType, EligibilityStatus
from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision
from recruiter_ai.intelligence import function_taxonomy as tx
from recruiter_ai.intelligence.eligibility import EligibilityResult
from recruiter_ai.intelligence.segmentation import span_reproduces
from recruiter_ai.twin.search_room import ranking

REPO_ROOT = Path(__file__).resolve().parents[3]

RESUME = """ARJUN SYNTHETIC
Backend developer who likes payments

WORK EXPERIENCE
Backend Engineer II, Northwind Payments (2021 - present)
Built and operated Python (FastAPI) backend services handling card payments in production.
Designed PostgreSQL schemas and tuned slow queries, cutting p95 latency by 40%.
Worked with QA Engineer and Data Analyst colleagues in 2022.
Skills: Python, FastAPI, PostgreSQL
"""


# What the model offered as "function" quotes in stored live runs: a sentence
# about the work, a skills line, a title retyped in other capitals, or nothing.
@pytest.mark.parametrize("offered", [
    ["Built and operated Python (FastAPI) backend services handling card payments in production."],
    ["Skills: Python, FastAPI, PostgreSQL"],
    ["BACKEND ENGINEER II"],
    [],
])
async def test_the_title_on_the_resume_is_used_whatever_the_model_quotes(
    offered, settings, session_factory, tmp_path, monkeypatch,
) -> None:
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from evals.twinlab.run import load_cases, run_case

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    case = {**load_cases(REPO_ROOT / "evals" / "cases" / "j0")["be-01-positive"], "resume": RESUME}

    class Model(FakeProvider):
        async def complete_json(self, *, schema_name, system="", messages=(), **kwargs):
            return json.dumps({
                "ExtractResult": {
                    "spans": [
                        {"requirement_key": "R1", "verbatim_text": "Built and operated Python (FastAPI) backend services", "proposed_state": "supported"},
                        {"requirement_key": "R2", "verbatim_text": "Designed PostgreSQL schemas", "proposed_state": "supported"},
                    ],
                    "candidate_function_source_spans": offered,
                },
                "JudgeResult": {
                    "judgments": [{"requirement_key": k, "state": "supported", "reason": "x"} for k in ("R1", "R2")],
                    "function_match": "unknown", "function_reason": "x",
                },
                "SynthesizeResult": {"decision_type": "promising", "reason": "x", "next_action": "x"},
            }.get(schema_name, {}))

    llm = build_gateway(settings, {"gemini": Model("gemini", {})})
    record = await run_case(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)
    assert record["error"] is None, record["error"]
    async with session_factory() as session:
        decision = (await session.execute(select(Decision).order_by(Decision.created_at.desc()))).scalars().first()
        titles = (await session.execute(select(CandidateEvidence).where(
            CandidateEvidence.application_id == decision.application_id, CandidateEvidence.evidence_type == "function",
            CandidateEvidence.verified.is_(True), CandidateEvidence.function_relevance.is_not(None)))).scalars().all()
    assert decision.function_state["candidate_function"] == tx.SOFTWARE
    assert (decision.lane, decision.function_state["function_match"]) == ("1", "known_match")
    for t in titles:  # still a quote that can be found in the resume (D12)
        assert span_reproduces(RESUME, t.verbatim_text, t.source_locator["start"], t.source_locator["end"])


def test_only_job_titles_are_read_as_titles() -> None:
    from recruiter_ai.intelligence.work_history import find_job_titles

    assert [t.text for t in find_job_titles(RESUME)] == ["Backend Engineer II"]
    assert find_job_titles("Skills\nData Engineer, QA Engineer\n") == []
    assert find_job_titles("PROJECTS\nData Scientist (Course Project), Online Bootcamp (2023)\n") == []
    assert [t.text for t in find_job_titles("Contoso Labs | QA Lead | Jan 2020 - Present\nOwned the test plan.\n")] == ["QA Lead"]


@pytest.mark.parametrize("title,expected", [
    ("Backend Engineer II", tx.SOFTWARE), ("QA Lead", tx.QA), ("Test Lead", tx.QA), ("Lead QA", tx.QA),
    ("QA Automation Lead", tx.QA), ("Backend Lead", tx.SOFTWARE), ("Java Tech Lead", tx.SOFTWARE),
    ("Technical Lead", tx.SOFTWARE), ("Technical Lead - QA", tx.QA), ("Data Engineering Lead", tx.DATA_ENG),
    ("Data Science Lead", tx.DATA_SCIENCE), ("Analytics Lead", tx.ANALYTICS), ("Platform Lead", tx.INFRA),
    ("Engineering Lead", tx.ENG_MGMT), ("Design Lead", tx.PRODUCT_DESIGN),
    ("Network Tech Lead", None), ("Lead Generation Specialist", None), ("Quality Lead, Auto Parts", None),
    ("Machine Learning Lead (Course Project)", None),
])
def test_lead_titles(title, expected) -> None:
    assert tx.classify_title(title) == expected


@pytest.mark.parametrize("gap", ["function_only", "function_differs"])
def test_answering_a_question_never_moves_a_function_gap_to_on_hold(gap) -> None:
    pending = EligibilityResult(EligibilityStatus.PENDING, "function", **{gap: True})
    for screened in (False, True):
        assert ShortlistingAgent(None).resolve_lane(pending, "promising", completed_screening=screened) == (
            DecisionType.RECRUITER_REVIEW.value, "4")


def _person(name, lane, shown, total=4, against=0):
    states = ["supported"] * shown + ["contradicted"] * against + ["unknown"] * (total - shown - against)
    return NS(candidate_name=name, lane=lane, judgments=[
        NS(requirement_name=f"m{i}", state=s, importance="must_have") for i, s in enumerate(states)])


def test_four_of_four_never_ranks_below_none_of_four_in_any_lane() -> None:
    for full in ("1", "2", "4", "5"):
        for empty in ("2", "4", "5", "3"):
            order = [e.candidate_name for e in ranking.rank([_person("none", empty, 0), _person("all", full, 4)])]
            assert order == ["all", "none"], (full, empty)
    # Someone the evidence rules out still comes after everyone still open.
    assert [e.candidate_name for e in ranking.rank([_person("out", "3", 3, against=1), _person("open", "2", 0)])] == ["open", "out"]
