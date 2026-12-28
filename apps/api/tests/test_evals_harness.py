"""J0: the Twin Lab harness runs cases through the real pipeline and produces
a well-formed report. Fake provider only: this checks the harness mechanics,
never model quality, and never calls a live model."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.twinlab.metrics import LANE_CLASS, summarize, wilson  # noqa: E402
from evals.twinlab.run import check_database_url, fake_gateway, load_cases, run_case  # noqa: E402


def test_corpus_is_well_formed() -> None:
    cases = load_cases(REPO_ROOT / "evals" / "cases" / "j0")
    assert len(cases) >= 5
    categories = {c["category"] for c in cases.values()}
    assert categories == {"positive", "negative", "ambiguous", "incomplete", "misleading"}
    for case in cases.values():
        assert case["gold"]["outcome"] in set(LANE_CLASS.values())
        assert "draft" in case["labels_status"]


def test_refuses_non_eval_databases() -> None:
    with pytest.raises(SystemExit):
        check_database_url("postgresql+asyncpg://u@h:5432/recruiter_ai")
    with pytest.raises(SystemExit):
        check_database_url(None)
    assert check_database_url("postgresql+asyncpg://u@h:5432/recruiter_ai_eval")


async def test_harness_runs_real_pipeline_in_fake_mode(settings, session_factory, tmp_path, monkeypatch) -> None:
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    cases = load_cases(REPO_ROOT / "evals" / "cases" / "j0")
    picked = {k: cases[k] for k in ("be-01-positive", "ds-01-positive")}
    llm = fake_gateway(settings)
    embeddings = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    records = []
    for case in picked.values():
        for run in (1, 2):
            records.append(await run_case(session_factory, llm, embeddings, case, run))

    assert all(r["error"] is None for r in records), [r["error"] for r in records]
    assert all(r["lane"] in LANE_CLASS for r in records)
    assert all(set(r["requirement_states"]) == {"R1", "R2", "R3"} for r in records)
    summary = summarize(records, picked)
    assert summary["runs"] == 4 and summary["runs_with_errors"] == 0
    assert summary["run_to_run_consistency"]["of"] == 2
    # The scripted judge returns no judgments. J1 still stores exactly one
    # judgment per requirement (synthesized NOT_ASSESSABLE), and the harness
    # reports that the model itself judged none of them.
    assert summary["judgment_completeness"]["rate"] == 1.0
    assert summary["model_judgment_coverage"]["count"] == 0
    assert all(set(r["requirement_states"].values()) == {"not_assessable"} for r in records)
    assert all(r["lane"] != "1" for r in records)  # never ELIGIBLE on unjudged must-haves


def test_wilson_interval_bounds() -> None:
    assert wilson(0, 0) is None
    low, high = wilson(5, 10)
    assert 0 < low < 0.5 < high < 1


async def test_harness_retries_transient_provider_errors_like_the_worker(settings, session_factory, tmp_path, monkeypatch) -> None:
    """A throttled provider is retried after its backoff (as the worker does),
    not recorded as a failed case."""
    import json as _json

    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import TransientProviderError, build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    import evals.twinlab.run as harness

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(harness.asyncio, "sleep", no_sleep)
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    case = harness.load_cases(REPO_ROOT / "evals" / "cases" / "j0")["be-01-positive"]
    calls = {"n": 0}

    class ThrottledOnce(FakeProvider):
        async def complete_json(self, *, schema_name, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise TransientProviderError("429 throttled", status_code=429)
            outputs = {
                "ExtractResult": {"spans": [], "candidate_function_source_spans": []},
                "JudgeResult": {"judgments": [], "function_match": "unknown", "function_reason": "x"},
                "SynthesizeResult": {"decision_type": "promising", "reason": "x", "next_action": "x"},
                "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "x"},
            }
            return _json.dumps(outputs.get(schema_name, {}))

    llm = build_gateway(settings, {"gemini": ThrottledOnce("gemini", {})})
    record = await harness.run_case(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)
    assert record["error"] is None, record["error"]
    assert record["provider_retries"] == 1
    assert record["lane"] is not None
