"""Hire Benchmark Lab runner: real pipeline, fake model. Checks mechanics and the
safety walls, never model quality.

- Labels never reach model input (a planted leak is caught; a real run has none).
- Names and contact details never reach the judging step.
- Nothing is contacted, invited or rejected.
- A candidate that fails is recorded as failed, never skipped.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.benchmark import run as runner  # noqa: E402
from evals.benchmark.inputs import DATASET_DIR, load_inputs  # noqa: E402
from evals.benchmark.rubric import load_rubrics  # noqa: E402

JUDGE_BOUNDARY = "# Judging is over. Only now are the labels read."
LABEL_MODULES = {
    "evals.benchmark.labels",
    "evals.benchmark.ground_truth",
    "evals.benchmark.metrics",
    "evals.benchmark.compare",
}


def _imports(node: ast.AST) -> set[str]:
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.ImportFrom) and n.module:
            out.add(n.module)
        elif isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
    return out


def test_labels_are_imported_only_after_judging() -> None:
    """Statically: the modules that feed the pipeline never import labels, and the
    runner imports them only past the judging loop."""
    for name in ("inputs.py", "fakes.py", "make_example.py", "pdf.py", "rubric.py"):
        tree = ast.parse((REPO_ROOT / "evals" / "benchmark" / name).read_text())
        if name == "make_example.py":
            continue  # it writes the labels; it is never imported by the runner
        assert not (_imports(tree) & LABEL_MODULES), name
    src = (REPO_ROOT / "evals" / "benchmark" / "run.py").read_text()
    assert src.count(JUDGE_BOUNDARY) == 1
    before, after = src.split(JUDGE_BOUNDARY)
    assert not (_imports(ast.parse(before)) & LABEL_MODULES)
    assert "from evals.benchmark.labels import load_labels" in after
    assert "from evals.benchmark.metrics import expected_for, summarize" in after
    assert "make_example" not in "".join(_imports(ast.parse(src)))


def test_leak_check_catches_a_planted_label() -> None:
    from evals.benchmark.ground_truth import load_outcomes
    from evals.benchmark.labels import load_labels

    labels, outcomes = load_labels(DATASET_DIR), load_outcomes(DATASET_DIR)
    clean = runner.label_leaks([("JudgeResult", "A resume about refunds services.")], labels, outcomes)
    assert clean["leaked"] is False and clean["checked_strings"] > 20
    note = next(lab.notes for lab in labels.values() if len(lab.notes) >= 12)
    for planted in ("scenario: keyword_stuffed", "draft_author: Claude", note, next(iter(outcomes.values())).note):
        assert runner.label_leaks([("ExtractResult", f"resume text {planted}")], labels, outcomes)["leaked"], planted


async def _run(settings, session_factory, ids, mode, fake="lexical"):
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider

    inputs, rubrics = load_inputs(DATASET_DIR), load_rubrics()
    sink: list[tuple[str, str]] = []
    llm = runner.build_llm(settings, session_factory, False, fake, sink)
    emb = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    records = [
        await runner.run_candidate(
            session_factory, llm, emb, rubrics[inputs[i]["role_code"]], inputs[i], mode, "bl-test"
        )
        for i in ids
    ]
    return records, sink, inputs


async def test_labels_never_reach_model_input(settings, session_factory, tmp_path, monkeypatch) -> None:
    """One candidate of every scenario plus a fairness variant, with transcripts:
    nothing a label or outcome says is in anything sent to a model."""
    from evals.benchmark.ground_truth import load_outcomes
    from evals.benchmark.labels import load_labels

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    ids = [f"BE-X{n:03d}" for n in range(1, 11)] + ["BE-V001"]
    records, sink, inputs = await _run(settings, session_factory, ids, "resume_interview")
    assert all(r["status"] == "ok" for r in records), [r["error"] for r in records]
    assert sink, "the capture saw no model input"
    labels, outcomes = load_labels(DATASET_DIR), load_outcomes(DATASET_DIR)
    leak = runner.label_leaks(sink, {i: labels[i] for i in ids}, outcomes)
    assert leak == {**leak, "leaked": False, "found": []}
    # Every field a label adds that the inputs do not carry, checked by value.
    blob = "\n".join(t for _s, t in sink)
    for i in ids:
        assert f"scenario: {labels[i].scenario}" not in blob
        assert labels[i].notes not in blob
    ident = runner.identity_check(sink, inputs, ids)
    assert ident["identity_in_judge_input"] is False and ident["judge_inputs_chars"] > 0
    # Audit G11, fixed by D72 (fair-v3): the judge is no longer sent the phone number.
    assert ident["finding_g11_phone_in_judge_input"] == 0


async def test_nothing_is_contacted_and_failures_are_recorded(settings, session_factory, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    records, _sink, _ = await _run(settings, session_factory, ["PM-X003", "PM-X004"], "resume_interview")
    for r in records:
        assert r["status"] == "ok"
        assert not any(
            r["safety"][k]
            for k in (
                "messages_not_draft",
                "screening_sent",
                "interviews",
                "feedback_requests",
                "outbound_events",
                "rejected_stage",
            )
        ), r["safety"]
        assert r["decision_created_by"] != "user"

    # A provider that always breaks: the candidate is retried, then recorded as failed.
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider

    class Broken:
        name = "gemini"

        async def complete_json(self, **_):
            raise RuntimeError("boom")

    inputs, rubrics = load_inputs(DATASET_DIR), load_rubrics()
    llm = runner.build_llm(settings, session_factory, False, "empty", [])
    llm.providers = {"gemini": Broken()}
    rec = await runner.run_candidate(
        session_factory,
        llm,
        EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"),
        rubrics["PM"],
        inputs["PM-X001"],
        "resume",
        "bl-test",
    )
    assert rec["status"] == "failed" and rec["error"] and rec["attempts"] == runner.WHOLE_CANDIDATE_ATTEMPTS


@pytest.mark.parametrize("mode", ["resume", "resume_interview"])
async def test_summary_reports_failures_and_intervals(settings, session_factory, tmp_path, monkeypatch, mode) -> None:
    from evals.benchmark.labels import load_labels
    from evals.benchmark.metrics import summarize

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    records, _, _ = await _run(settings, session_factory, ["BE-X001", "BE-X006"], mode)
    records.append({"id": "BE-X002", "role_code": "BE", "status": "failed", "error": "x"})
    s = summarize(records, load_labels(DATASET_DIR), load_rubrics(), mode)
    assert s["failed_candidates"] == {"count": 1, "ids": ["BE-X002"], "errors": {"BE-X002": "x"}}
    m = s["metrics"]["outcome_agreement"]
    assert m["of"] == 2 and m["n_failed_excluded"] == 1 and m["measured_against"] == {"draft": 2}
    assert "proposed_internal_target" in m and s["by_role"]["BE"]["n"] == 3
