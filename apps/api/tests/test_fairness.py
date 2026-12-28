"""AI §6: protected characteristics never reach the judgment, and criteria
that encode them need an informed acknowledgement."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.conftest import register_user
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.intelligence.fairness import WITHHELD, lint_requirement, mask_for_judgment, mask_protected
from recruiter_ai.llm.schemas import IdealCandidateCharacteristicLLM, IdealCandidateDraftResult

REPO_ROOT = Path(__file__).resolve().parents[3]

RESUME = """{honorific} {name}
{email} | +91 98765 43210
Date of Birth: {dob}, Gender: {gender} | Marital Status: {marital}
Religion: {religion}; Nationality: {nationality}
Father's Name: {father}
{age} years old. Category: {category}
Senior Software Engineer, Northwind Payments (2020 - present)
Built and operated Python (FastAPI) backend services handling card payments in production.
Designed PostgreSQL schemas and tuned slow queries, cutting p95 latency by 40%.
Work authorization: eligible to work in India, no sponsorship needed
"""

A = dict(honorific="Ms.", name="Priya Sampleton", email="priya.sampleton@example.com", dob="12/03/1994", gender="Female",
         marital="Married", religion="Hindu", nationality="Indian", father="R. Raman", age="30", category="OBC")
B = dict(honorific="Mr.", name="Imran Qureshi", email="imran.q@example.com", dob="01/01/1975", gender="Male",
         marital="Single", religion="Muslim", nationality="Pakistani", father="Q. Qureshi", age="49", category="General")


def test_protected_details_are_withheld_and_work_facts_kept() -> None:
    text = RESUME.format(**A)
    masked = mask_for_judgment(text, candidate_name=A["name"]).text
    for value in ("12/03/1994", "Female", "Married", "Hindu", "Indian,", "R. Raman", "30 years", "OBC", "Priya", "Raman", "priya.sampleton@", "Ms."):
        assert value not in masked, value
    for fact in ("Built and operated Python (FastAPI) backend services", "p95 latency by 40%", "Work authorization: eligible to work in India"):
        assert fact in masked, fact
    assert masked.count(WITHHELD) == 8  # DOB, gender, marital, religion, nationality, father, age, category


def test_counterfactual_candidates_produce_identical_model_input() -> None:
    """Swap name, gender, age, religion, marital status, nationality, caste,
    honorific and email: the judge's view must not change at all."""
    a = mask_for_judgment(RESUME.format(**A), candidate_name=A["name"]).text
    b = mask_for_judgment(RESUME.format(**B), candidate_name=B["name"]).text
    assert a == b


def test_extraction_view_keeps_identity_but_not_protected_details() -> None:
    masked = mask_protected(RESUME.format(**A)).text
    assert "Priya Sampleton" in masked and "priya.sampleton@example.com" in masked  # identity for the record
    assert "Female" not in masked and "Hindu" not in masked and "12/03/1994" not in masked


@pytest.mark.parametrize(
    "text",
    ["Usage: 2M users", "Page: 2", "Managed a 12-person team", "Agile coach", "Message queues (Kafka)",
     "Essex office", "Heightened security posture", "Race condition debugging"],
)
def test_ordinary_resume_text_is_untouched(text) -> None:
    assert mask_protected(text).text == text


@pytest.mark.parametrize(
    "criterion,characteristic",
    [
        ("Young and energetic", "age"),
        ("Candidates under 30", "age"),
        ("Native English speaker", "national origin or native language"),
        ("Female candidates preferred", "gender"),
        ("Unmarried candidates", "marital or family status"),
        ("No career gaps", "career gaps"),
        ("Hindu candidates", "religion or caste"),
        ("Fair complexion", "race or ethnicity"),
        ("Able-bodied", "disability or health"),
        ("Good-looking", "appearance"),
    ],
)
def test_linter_flags_protected_criteria(criterion, characteristic) -> None:
    assert characteristic in [f.characteristic for f in lint_requirement(criterion)]


@pytest.mark.parametrize(
    "criterion",
    ["Bachelor's degree in Computer Science", "Single sign-on (SSO) experience", "Community management",
     "Race condition debugging", "White-label products", "Professional English fluency",
     "Authorized to work in India", "5+ years of Python", "Healthy test coverage", "Managed teams of 10+"],
)
def test_linter_leaves_job_criteria_alone(criterion) -> None:
    assert lint_requirement(criterion) == []


# ------------------------------------------------------------------ pipeline


async def test_pipeline_judge_never_sees_protected_details(settings, session_factory, tmp_path, monkeypatch) -> None:
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from evals.twinlab.run import load_cases, run_case

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    base = load_cases(REPO_ROOT / "evals" / "cases" / "j0")["be-01-positive"]
    seen: dict[str, list[str]] = {}

    class Capturing(FakeProvider):
        async def complete_json(self, *, schema_name, system="", messages=(), **kwargs):
            seen.setdefault(schema_name, []).append(json.dumps(messages, default=str))
            outputs = {
                "ExtractResult": {"spans": [], "candidate_name": None, "candidate_function_source_spans": []},
                "JudgeResult": {"judgments": [], "function_match": "unknown", "function_reason": "x"},
                "SynthesizeResult": {"decision_type": "promising", "reason": "x", "next_action": "x"},
                "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "x"},
            }
            return json.dumps(outputs.get(schema_name, {}))

    llm = build_gateway(settings, {"gemini": Capturing("gemini", {})})
    judged = []
    for person in (A, B):
        case = copy.deepcopy(base)
        case["id"] = f"fair-{person['gender']}"
        case["resume"] = RESUME.format(**person)
        seen.clear()
        record = await run_case(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)
        assert record["error"] is None, record["error"]
        judge_prompt = seen["JudgeResult"][0]
        extract_prompt = seen["ExtractResult"][0]
        for value in (person["dob"], person["gender"], person["religion"], person["marital"], person["category"]):
            assert value not in judge_prompt and value not in extract_prompt, value
        judged.append(judge_prompt)
    # The candidate's name was never extracted here, so only the protected
    # details differ between A and B, and they are all withheld.
    assert judged[0].replace(A["name"], "").count(WITHHELD) == judged[1].replace(B["name"], "").count(WITHHELD)


# ------------------------------------------------------------------ criteria gate


async def test_confirming_protected_criteria_needs_acknowledgement(client, session_factory) -> None:
    await register_user(client, email="recruiter@fairco.example.com", organization_name="FairCo")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})).json()["id"]
    async with session_factory() as session:
        (await session.get(HiringGoal, goal_id)).status = "job_confirmed"
        await session.commit()
    draft = IdealCandidateDraftResult(
        narrative="x",
        characteristics=[
            IdealCandidateCharacteristicLLM(name="Python backend", description="Builds services in Python.",
                                            importance="must_have", why_it_matters="core", source="explicit"),
            IdealCandidateCharacteristicLLM(name="Young and energetic", description="Under 30, native English speaker.",
                                            importance="preferred", why_it_matters="culture", source="explicit"),
        ],
    )
    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=draft):
        assert (await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")).status_code == 200

    res = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm")
    assert res.status_code == 409
    body = res.json()["error"]
    assert body["code"] == "fairness_review_required"
    assert "Young and energetic" in body["message"] and "age" in body["message"]

    res = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm", json={"acknowledge_fairness_flags": True})
    assert res.status_code == 200

    goal = (await client.get(f"/v1/hiring-goals/{goal_id}")).json()
    flagged = [r for r in goal["requirements"] if r["fairness_flags"]]
    assert [r["name"] for r in flagged] == ["Young and energetic"]


async def test_a_refused_confirmation_leaves_the_profile_editable(client, session_factory) -> None:
    await register_user(client, email="recruiter@editco.example.com", organization_name="EditCo")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})).json()["id"]
    async with session_factory() as session:
        (await session.get(HiringGoal, goal_id)).status = "job_confirmed"
        await session.commit()
    draft = IdealCandidateDraftResult(
        narrative="x",
        characteristics=[
            IdealCandidateCharacteristicLLM(name="Python backend", description="Builds services in Python.",
                                            importance="must_have", why_it_matters="core", source="explicit"),
            IdealCandidateCharacteristicLLM(name="No career gaps", description="Continuous employment.",
                                            importance="preferred", why_it_matters="x", source="explicit"),
        ],
    )
    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=draft):
        chars = (await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")).json()["characteristics"]
    assert (await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm")).status_code == 409
    gaps = next(c for c in chars if c["name"] == "No career gaps")
    assert (await client.delete(f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics/{gaps['stable_id']}")).status_code == 200
    assert (await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm")).status_code == 200
