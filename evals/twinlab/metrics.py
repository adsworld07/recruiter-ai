"""J0 metrics. Pure functions over per-run records; no I/O.

Rates are reported with counts and a Wilson 95% interval because the J0
corpus is small and synthetic: these numbers describe this corpus only and
must not be presented as customer-level accuracy (decision D14).
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any

LANE_CLASS = {"1": "advance", "2": "investigate", "3": "not_relevant", "4": "investigate", "5": "investigate"}


def wilson(successes: int, total: int) -> tuple[float, float] | None:
    if total == 0:
        return None
    z = 1.96
    p = successes / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return (round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3))


def rate(successes: int, total: int) -> dict[str, Any]:
    return {
        "count": successes,
        "of": total,
        "rate": round(successes / total, 3) if total else None,
        "wilson95": wilson(successes, total),
    }


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def summarize(records: list[dict[str, Any]], cases: dict[str, dict[str, Any]]) -> dict[str, Any]:
    ok = [r for r in records if r.get("error") is None]
    errors = [r for r in records if r.get("error") is not None]

    false_reject = 0
    false_reject_den = 0
    false_accept = 0
    false_accept_den = 0
    outcome_match = 0
    req_correct = 0
    req_total = 0
    judged = 0
    expected_judgments = 0
    verified_spans = 0
    verified_spans_valid = 0
    model_judged = 0
    model_judged_den = 0
    by_category: dict[str, list[bool]] = defaultdict(list)

    for r in ok:
        gold = cases[r["case_id"]]["gold"]
        predicted = LANE_CLASS.get(str(r.get("lane")), "investigate")
        gold_outcome = gold["outcome"]

        # False rejection: a candidate who must not be ruled out is placed in lane 3.
        if gold_outcome != "not_relevant" or gold.get("never_ineligible"):
            false_reject_den += 1
            if predicted == "not_relevant":
                false_reject += 1
        # False acceptance: lane 1 for a candidate gold says should not advance.
        if gold_outcome != "advance":
            false_accept_den += 1
            if predicted == "advance":
                false_accept += 1

        match = predicted == gold_outcome
        outcome_match += int(match)
        by_category[cases[r["case_id"]]["category"]].append(match)

        states = r.get("requirement_states", {})
        for key, allowed in gold.get("requirement_states", {}).items():
            req_total += 1
            if states.get(key) in allowed:
                req_correct += 1
        expected_judgments += r.get("requirement_count", 0)
        judged += sum(1 for v in states.values() if v is not None)
        identity = r.get("identity")
        if identity is not None:
            model_judged_den += r.get("requirement_count", 0)
            model_judged += r.get("requirement_count", 0) - len(identity.get("missing_requirement_keys", [])) - len(
                identity.get("conflicting_requirement_keys", [])
            )

        for ev in r.get("evidence", []):
            if ev.get("verified"):
                verified_spans += 1
                if ev.get("in_original_text"):
                    verified_spans_valid += 1

    # Consistency: identical lane across repeated runs of the same case.
    lanes_by_case: dict[str, set[str]] = defaultdict(set)
    for r in ok:
        lanes_by_case[r["case_id"]].add(str(r.get("lane")))
    multi = [c for c, runs in lanes_by_case.items() if sum(1 for r in ok if r["case_id"] == c) > 1]
    consistent = sum(1 for c in multi if len(lanes_by_case[c]) == 1)

    return {
        "runs": len(records),
        "runs_with_errors": len(errors),
        "error_examples": [e["error"] for e in errors[:5]],
        "false_rejection": rate(false_reject, false_reject_den),
        "false_acceptance": rate(false_accept, false_accept_den),
        "outcome_agreement": rate(outcome_match, len(ok)),
        "outcome_agreement_by_category": {k: rate(sum(v), len(v)) for k, v in sorted(by_category.items())},
        "requirement_state_accuracy": rate(req_correct, req_total),
        # Every requirement has exactly one stored judgment (structural, J1).
        "judgment_completeness": rate(judged, expected_judgments),
        # Requirements the model itself judged (the rest were synthesized
        # NOT_ASSESSABLE because the model skipped or contradicted itself).
        "model_judgment_coverage": rate(model_judged, model_judged_den),
        "verified_span_validity": rate(verified_spans_valid, verified_spans),
        "run_to_run_consistency": rate(consistent, len(multi)),
    }
