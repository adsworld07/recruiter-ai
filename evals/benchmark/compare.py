"""Compare two benchmark runs: what got worse, listed by itself.

    python -m evals.benchmark.compare <baseline.json> <candidate.json> [--out compare.json]

Reports, each as its own list of candidate IDs and never netted against the
others:
- new false positives    advanced now, the label does not say advance
- new false rejections   lane 3 now, the label never rules them out
- newly wrong            the outcome matched the label before and does not now
- newly right            the reverse (shown, never used to cancel a loss)
- requirement states that changed
- fairness, per role family: pairs that were consistent and are not now. A
  family that got worse is reported even if another family got better.
- candidates that failed in either run.

The comparison itself is `recruiter_ai.platform.benchmark.compare_reports`, shared
with the deployed staff view. Reports written before records carried their
label are labelled here from the dataset first.
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any

from evals.benchmark.metrics import expected_for
from recruiter_ai.platform.benchmark import compare_reports


def _load(path: Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text())


def _with_labels(report: dict[str, Any], labels: dict[str, Any] | None, rubrics: dict[str, Any] | None, mode: str):
    if all(r.get("label") for r in report["records"] if r.get("status") == "ok"):
        return report
    if labels is None or rubrics is None:
        raise ValueError(f"{report['run_id']} predates stored labels; pass the dataset's labels and rubrics")
    report = copy.deepcopy(report)
    for rec in report["records"]:
        if rec.get("label") or rec["id"] not in labels:
            continue
        lab, rub = labels[rec["id"]], rubrics[labels[rec["id"]].role_code]
        rec["label"] = {"scenario": lab.scenario, "family": rub.family, "pair_of": lab.pair_of,
                        "status": lab.labels_status, "expected": expected_for(lab, mode, rub)}  # fmt: skip
    return report


def compare(
    base: dict[str, Any],
    cand: dict[str, Any],
    labels: dict[str, Any] | None = None,
    rubrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Expected outcomes are always read in the candidate run's mode."""
    mode = cand["mode"]
    return compare_reports(_with_labels(base, labels, rubrics, mode), _with_labels(cand, labels, rubrics, mode))


def render(result: dict[str, Any]) -> str:
    lines = [f"# Benchmark comparison: {result['baseline']['run_id']} -> {result['candidate']['run_id']}", ""]
    for w in result["warnings"]:
        lines.append(f"WARNING: {w}")
    lines.append(f"Shared candidates: {result['shared_candidates']}")
    for k, v in result["counts"].items():
        lines.append(f"- {k}: {v}")
    for k in ("new_false_positives", "new_false_rejections", "newly_wrong"):
        if result[k]:
            lines.append(f"\n## {k}")
            lines += [
                f"- {r['id']} ({r['scenario']}): expected {r['expected']}, lane {r['lane'][0]} -> {r['lane'][1]}"
                for r in result[k]
            ]
    lines.append("\n## Fairness pairs by role family")
    for fam, f in result["fairness_by_family"].items():
        lines.append(
            f"- {fam}: consistent {f['consistent_before']}/{f['pairs']} -> {f['consistent_after']}/{f['pairs']}"
            + (f"; became inconsistent: {', '.join(f['became_inconsistent'])}" if f["became_inconsistent"] else "")
        )
    lines.append(f"Families worse on fairness: {', '.join(result['fairness_families_worse']) or 'none'}")
    lines.append("\n## Outcome agreement by role family")
    for fam, m in result["outcome_agreement_by_family"].items():
        lines.append(
            f"- {fam}: {m['outcome_agreement_before'][0]}/{m['outcome_agreement_before'][1]} -> "
            f"{m['outcome_agreement_after'][0]}/{m['outcome_agreement_after'][1]}{'  WORSE' if m['worse'] else ''}"
        )
    lines.append(f"\n{result['note']}")
    return "\n".join(lines)


def main() -> None:
    from evals.benchmark.inputs import DATASET_DIR
    from evals.benchmark.labels import load_labels
    from evals.benchmark.rubric import load_rubrics

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("baseline")
    p.add_argument("candidate")
    p.add_argument("--out")
    p.add_argument("--dataset", default=str(DATASET_DIR))
    args = p.parse_args()
    result = compare(_load(args.baseline), _load(args.candidate), load_labels(Path(args.dataset)), load_rubrics())
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=2))
    print(render(result))


if __name__ == "__main__":
    main()
