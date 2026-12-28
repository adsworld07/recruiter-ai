"""The benchmark regression gate: a loss fails it, and is never netted against a gain."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.benchmark.compare import compare  # noqa: E402
from evals.benchmark.inputs import DATASET_DIR  # noqa: E402
from evals.benchmark.labels import load_labels  # noqa: E402
from evals.benchmark.metrics import summarize  # noqa: E402
from evals.benchmark.regress import problems  # noqa: E402
from evals.benchmark.report import render  # noqa: E402
from evals.benchmark.rubric import load_rubrics  # noqa: E402

LABELS, RUBRICS = load_labels(DATASET_DIR), load_rubrics()
SAFE = {"messages_not_draft": 0, "screening_sent": 0}


def _report(run_id: str, lanes: dict[str, str]) -> dict:
    records = [{"id": i, "role_code": LABELS[i].role_code, "status": "ok", "lane": lane, "requirement_states": {},
                "evidence": [], "safety": dict(SAFE)} for i, lane in lanes.items()]  # fmt: skip
    return {"run_id": run_id, "mode": "resume", "model": "fake", "caveat": "fake", "dataset": {"version": "example-v1",
            "candidates": len(records), "includes_pairs": True}, "provenance": {}, "llm_config": {},
            "label_leak_check": {"leaked": False, "found": [], "checked_strings": 1, "model_input_chars": 1},
            "identity_check": {"identity_in_judge_input": False},
            "summary": summarize(records, LABELS, RUBRICS, "resume"), "records": records}  # fmt: skip


def test_a_loss_in_one_family_fails_even_when_another_improves() -> None:
    # Engineering: BE-X001 (ideal, label advance) goes 1 -> 3. Product: PM-X002 (transferable) goes 3 -> 2.
    base = _report("bl-a", {"BE-X001": "1", "BE-V001": "1", "PM-X002": "3"})
    cand = _report("bl-b", {"BE-X001": "3", "BE-V001": "1", "PM-X002": "2"})
    comp = compare(base, cand, LABELS, RUBRICS)
    assert comp["counts"]["newly_wrong"] == 1 and comp["counts"]["newly_right"] == 1
    assert comp["families_worse"] == ["engineering"]
    assert comp["fairness_families_worse"] == ["engineering"]  # BE-X001 and its variant now differ
    found = problems(base, cand, comp)
    assert any("new false rejections: BE-X001" in f for f in found)
    assert any("fairness pairs got worse in engineering" in f for f in found)


def test_identical_runs_pass_and_the_report_renders() -> None:
    base = _report("bl-a", {"BE-X001": "1", "BE-V001": "1"})
    assert problems(base, base, compare(base, base, LABELS, RUBRICS)) == []
    text = render(base)
    assert "proposed internal target" in text.lower() and "draft" in text and "Wilson" in text


def test_safety_and_failures_fail_the_gate() -> None:
    base = _report("bl-a", {"BE-X001": "1"})
    cand = _report("bl-b", {"BE-X001": "1"})
    cand["records"][0]["safety"]["screening_sent"] = 1
    cand["label_leak_check"] = {"leaked": True, "found": ["keyword_stuffed"]}
    cand["summary"]["failed_candidates"] = {"count": 1, "ids": ["BE-X002"], "errors": {}}
    found = problems(base, cand, compare(base, cand, LABELS, RUBRICS))
    assert len(found) == 3


def test_publish_attaches_labels_and_strips_identity() -> None:
    from evals.benchmark.publish import prepare

    rep = _report("bl-20261221T000000Z-resume-pub001", {"BE-X001": "1", "BE-X006": "3"})
    rep["harness"] = "hire-benchmark-lab"
    rep["records"][0]["identity"] = {"name": "Someone Real", "email": "someone@example.invalid"}
    ready = prepare(rep)
    assert [r["label"]["expected"] for r in ready["records"]] == ["advance", "not_relevant"]
    assert ready["records"][0]["label"]["family"] == "engineering"
    assert "identity" not in ready["records"][0] and "Someone Real" not in str(ready)
