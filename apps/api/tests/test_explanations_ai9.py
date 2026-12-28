"""AI-9: the recruiter-facing "why" is composed from data; the model's prose is
kept only as a labelled note that passes deterministic checks."""

from recruiter_ai.intelligence.explanation import check_note, compose_explanation, explain

MUST = [("Python backend", "supported"), ("PostgreSQL", "unknown"), ("Kubernetes", "partially_supported")]
FN = {"function_match": "known_match", "candidate_function": "Software Engineering", "target_function": "Software Engineering"}


def test_explanation_lists_what_was_and_was_not_established() -> None:
    text = compose_explanation(lane="2", eligibility_reason="One or more must-have requirements are unknown or not assessable.", must_haves=MUST, function_state=FN)
    assert text.startswith("Needs a question answered before a decision.")
    assert "Shown in the resume: Python backend." in text
    assert "Not established either way: PostgreSQL." in text
    assert "Partly shown: Kubernetes." in text


def test_function_difference_is_explained_as_never_disqualifying() -> None:
    fn = {"function_match": "known_mismatch", "candidate_function": "Sales", "target_function": "Software Engineering"}
    text = compose_explanation(lane="4", eligibility_reason="x", must_haves=[("Python backend", "supported")], function_state=fn)
    assert text.startswith("Needs your review.")
    assert "differs from the role" in text and "never rules anyone out" in text


def test_note_calling_an_unknown_requirement_missing_is_dropped() -> None:
    reason = check_note("The candidate lacks PostgreSQL experience.", lane="2", must_haves=MUST)
    assert reason and "PostgreSQL" in reason
    result = explain(lane="2", eligibility_reason="r", must_haves=MUST, function_state=FN, model_note="The candidate lacks PostgreSQL experience.")
    assert not result.note_kept and "lacks" not in result.text


def test_note_may_mention_a_requirement_judged_absent() -> None:
    must = [("Go", "absent")]
    assert check_note("The resume shows no experience with Go.", lane="3", must_haves=must) is None


def test_note_cannot_argue_for_an_outcome_the_decision_did_not_reach() -> None:
    assert check_note("Strong fit; recommend advancing.", lane="2", must_haves=MUST)
    assert check_note("Not a fit for this role.", lane="1", must_haves=MUST)
    assert check_note("Strong fit; recommend advancing.", lane="1", must_haves=MUST) is None


def test_good_note_is_kept_and_labelled() -> None:
    note = "Solid Python service work; PostgreSQL depth is worth asking about."
    result = explain(lane="2", eligibility_reason="r", must_haves=MUST, function_state=FN, model_note=note)
    assert result.note_kept and result.text.endswith(f"Twin's note: {note}")


def test_long_or_empty_notes_are_dropped() -> None:
    assert check_note("", lane="1", must_haves=MUST) == "empty"
    assert check_note("x" * 401, lane="1", must_haves=MUST) == "too long"


async def test_pipeline_decisions_carry_the_composed_explanation(settings, session_factory, tmp_path, monkeypatch) -> None:
    import json
    import sys
    from pathlib import Path

    from sqlalchemy import select

    from recruiter_ai.domain.models.candidate import CandidateApplication
    from recruiter_ai.domain.models.evidence import Decision
    from recruiter_ai.domain.models.twin_run import TwinRun
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    root = Path(__file__).resolve().parents[3]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from evals.twinlab.run import load_cases, run_case

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    case = load_cases(root / "evals" / "cases" / "j0")["be-01-positive"]

    class Overclaiming(FakeProvider):
        async def complete_json(self, *, schema_name, **kwargs):
            return json.dumps({
                "ExtractResult": {"spans": [], "candidate_function_source_spans": []},
                "JudgeResult": {"judgments": [], "function_match": "unknown", "function_reason": "x"},
                # Overclaims: PostgreSQL was never judged, so it cannot be "missing".
                "SynthesizeResult": {"decision_type": "promising", "reason": "Strong fit, but lacks PostgreSQL.", "next_action": "x"},
                "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "x"},
            }.get(schema_name, {}))

    llm = build_gateway(settings, {"gemini": Overclaiming("gemini", {})})
    record = await run_case(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)
    assert record["error"] is None, record["error"]
    async with session_factory() as session:
        app = (await session.execute(select(CandidateApplication).order_by(CandidateApplication.created_at.desc()))).scalars().first()
        decision = await session.get(Decision, app.current_decision_id)
        run = await session.get(TwinRun, decision.twin_run_id)
    assert "lacks PostgreSQL" not in decision.reason
    assert "Not established either way" in decision.reason
    step = next(s for s in run.steps if s.get("type") == "explanation")
    assert step["model_note_kept"] is False and step["model_note_dropped"]
