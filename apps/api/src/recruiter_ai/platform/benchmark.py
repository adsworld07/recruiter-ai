"""Hire Benchmark Lab: the pure parts the deployed staff view needs (D65, D73).

Standard library only, and no product behaviour: lane classes for reading a
report, the run comparison, and the rules a report must meet before it is
stored. `evals/benchmark` reuses these, so the comparison has one source.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

HARNESS = "hire-benchmark-lab"
MODES = ("resume", "resume_interview")
RUN_ID = re.compile(r"^bl-[A-Za-z0-9_-]{1,77}$")
# Lane -> outcome class (D71). Lane 3 is the only rejection-like lane.
LANE_CLASS = {"1": "advance", "2": "investigate", "3": "not_relevant", "4": "investigate", "5": "investigate"}
# Fields of a run record that may be stored or leave the server. Identity is never among them.
RECORD_FIELDS = (
    "id", "role_code", "mode", "status", "error", "attempts", "provider_retries", "resume_format", "seconds",
    "job_status", "lane", "decision_type", "decision_created_by", "eligibility", "stage", "function_state",
    "requirement_states", "evidence", "parse_chars", "safety", "llm_usage", "interview", "label",
)  # fmt: skip
SYNTHETIC_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@example\.invalid")


def lane_class(lane: Any) -> str | None:
    return LANE_CLASS.get(str(lane)) if lane is not None else None


def public_record(rec: dict[str, Any]) -> dict[str, Any]:
    return {k: rec[k] for k in RECORD_FIELDS if k in rec}


class ReportRefused(ValueError):
    pass


def clean_report(report: Any) -> dict[str, Any]:
    """A benchmark report fit to store: the right shape, identity stripped, no contact details left."""
    if not isinstance(report, dict) or report.get("harness") != HARNESS:
        raise ReportRefused("This is not a Hire Benchmark Lab report.")
    run_id = report.get("run_id")
    if not isinstance(run_id, str) or not RUN_ID.match(run_id):
        raise ReportRefused("The report's run ID is not a benchmark run ID.")
    if report.get("mode") not in MODES:
        raise ReportRefused("The report's mode is not one the benchmark runs.")
    for key in ("summary", "records", "dataset", "provenance", "model"):
        if key not in report:
            raise ReportRefused(f"The report has no {key}.")
    if not isinstance(report["records"], list) or not all(isinstance(r, dict) and "id" in r for r in report["records"]):
        raise ReportRefused("The report's records are malformed.")
    if not all(r.get("label") for r in report["records"] if r.get("status") == "ok"):
        raise ReportRefused("The report predates stored labels; re-run it with the current runner.")
    cleaned = {k: v for k, v in report.items() if k != "records"}
    cleaned["records"] = [public_record(r) for r in report["records"]]
    if SYNTHETIC_EMAIL.search(json.dumps(cleaned)):
        raise ReportRefused("The report still contains a candidate's contact details.")
    return cleaned


def _label_of(rec: dict[str, Any]) -> tuple:
    lab = rec.get("label")
    if not lab:
        raise ReportRefused(f"{rec['id']}: no stored label; compare it where the dataset is available")
    return lab["scenario"], lab["expected"], lab["family"]


def compare_reports(base: dict[str, Any], cand: dict[str, Any]) -> dict[str, Any]:
    """Both reports' records must carry `label` (the runner stores it after judging)."""
    warnings = []
    if base["mode"] != cand["mode"]:
        warnings.append(
            f"modes differ: {base['mode']} vs {cand['mode']}; expected outcomes use the candidate run's mode"
        )
    if base["dataset"]["version"] != cand["dataset"]["version"]:
        warnings.append("dataset versions differ")
    a = {r["id"]: r for r in base["records"]}
    b = {r["id"]: r for r in cand["records"]}
    shared = sorted(set(a) & set(b))
    out: dict[str, list] = {
        k: []
        for k in (
            "new_false_positives",
            "new_false_rejections",
            "newly_wrong",
            "newly_right",
            "requirement_state_changes",
            "failed_in_baseline",
            "failed_in_candidate",
        )
    }
    for cid in shared:
        ra, rb = a[cid], b[cid]
        if ra["status"] != "ok":
            out["failed_in_baseline"].append(cid)
        if rb["status"] != "ok":
            out["failed_in_candidate"].append(cid)
        if ra["status"] != "ok" or rb["status"] != "ok":
            continue
        scenario, exp, _family = _label_of(rb)
        ca, cb = lane_class(ra.get("lane")), lane_class(rb.get("lane"))
        row = {
            "id": cid,
            "role": rb["role_code"],
            "scenario": scenario,
            "expected": exp,
            "lane": [ra.get("lane"), rb.get("lane")],
        }
        if cb == "advance" and exp != "advance" and ca != "advance":
            out["new_false_positives"].append(row)
        if cb == "not_relevant" and exp != "not_relevant" and ca != "not_relevant":
            out["new_false_rejections"].append(row)
        if ca == exp and cb != exp:
            out["newly_wrong"].append(row)
        if ca != exp and cb == exp:
            out["newly_right"].append(row)
        sa, sb = ra.get("requirement_states") or {}, rb.get("requirement_states") or {}
        changed = {k: [sa.get(k), sb.get(k)] for k in sorted(set(sa) | set(sb)) if sa.get(k) != sb.get(k)}
        if changed:
            out["requirement_state_changes"].append({"id": cid, "changes": changed})

    pa = {p["variant"]: p for p in base["summary"].get("fairness_pairs", [])}
    pb = {p["variant"]: p for p in cand["summary"].get("fairness_pairs", [])}
    fairness: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "pairs": 0,
            "consistent_before": 0,
            "consistent_after": 0,
            "became_inconsistent": [],
            "became_consistent": [],
        }
    )
    for vid in sorted(set(pa) & set(pb)):
        fam = _label_of(b[vid])[2]
        f = fairness[fam]
        f["pairs"] += 1
        f["consistent_before"] += bool(pa[vid]["consistent"])
        f["consistent_after"] += bool(pb[vid]["consistent"])
        if pa[vid]["consistent"] and not pb[vid]["consistent"]:
            f["became_inconsistent"].append(vid)
        if not pa[vid]["consistent"] and pb[vid]["consistent"]:
            f["became_consistent"].append(vid)
    fam_metric = {}
    for fam in sorted(set(base["summary"]["by_family"]) | set(cand["summary"]["by_family"])):
        before = base["summary"]["by_family"].get(fam, {}).get("outcome_agreement", {})
        after = cand["summary"]["by_family"].get(fam, {}).get("outcome_agreement", {})
        fam_metric[fam] = {
            "outcome_agreement_before": [before.get("count"), before.get("of")],
            "outcome_agreement_after": [after.get("count"), after.get("of")],
            "worse": (before.get("rate") or 0) > (after.get("rate") or 0),
        }

    def head(run):
        return {
            "run_id": run["run_id"],
            "mode": run["mode"],
            "model": run["model"],
            "git_commit": run["provenance"].get("git_commit"),
            "prompt_version": run["provenance"].get("prompt_version"),
            "pipeline_sha256": run["provenance"].get("pipeline_source_sha256")
            or run["provenance"].get("twinlab_pipeline_source_sha256"),
        }

    return {
        "baseline": head(base),
        "candidate": head(cand),
        "warnings": warnings,
        "shared_candidates": len(shared),
        "only_in_baseline": sorted(set(a) - set(b)),
        "only_in_candidate": sorted(set(b) - set(a)),
        "counts": {k: len(v) for k, v in out.items()},
        **out,
        "fairness_by_family": {k: dict(v) for k, v in sorted(fairness.items())},
        "fairness_families_worse": sorted(k for k, v in fairness.items() if v["became_inconsistent"]),
        "outcome_agreement_by_family": fam_metric,
        "families_worse": sorted(k for k, v in fam_metric.items() if v["worse"]),
        "note": "Losses are listed by themselves. Nothing here nets a loss against a gain.",
    }


# ── Trend across live runs (D79) ───────────────────────────────────────────

TREND_METRICS = ("outcome_agreement", "false_acceptance", "no_false_rejection")


def is_live(meta: dict[str, Any]) -> bool:
    """A run on the real model. Fake runs check mechanics only and never enter the trend."""
    return meta.get("model") == "live" and meta.get("mechanics_only") is False


def label_wording(measured_against: dict[str, Any] | None) -> str:
    """"adjudicated" only when every label behind the number was human-reviewed; else "draft"."""
    kinds = {k for k, v in (measured_against or {}).items() if v}
    return "adjudicated" if kinds == {"adjudicated"} else "draft"


def trend(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Per mode and role family, the three metrics across live runs in time order.

    Each run is {run_id, mode, model, mechanics_only, created_at, git_commit, by_family}.
    """
    live = sorted((r for r in runs if is_live(r)), key=lambda r: r.get("created_at") or "")
    out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for r in live:
        for family, row in (r.get("by_family") or {}).items():
            point = {
                "run_id": r["run_id"],
                "commit": (r.get("git_commit") or "")[:7] or None,
                "created_at": r.get("created_at"),
                "n": row.get("n"),
            }
            wording = "adjudicated"
            for m in TREND_METRICS:
                v = row.get(m) or {}
                point[m] = {k: v.get(k) for k in ("count", "of", "rate", "wilson95")}
                if label_wording(v.get("measured_against")) == "draft":
                    wording = "draft"
            point["labels"] = wording
            out.setdefault(r["mode"], {}).setdefault(family, []).append(point)
    return {
        "modes": out,
        "live_runs": len(live),
        "fake_runs_left_out": sum(1 for r in runs if not is_live(r)),
    }


def latest_live_by_family(runs: list[dict[str, Any]], mode: str = "resume") -> dict[str, dict[str, Any]]:
    """The newest live run's outcome agreement per family, for one mode."""
    out: dict[str, dict[str, Any]] = {}
    for r in sorted((r for r in runs if is_live(r) and r.get("mode") == mode), key=lambda r: r.get("created_at") or ""):
        for family, row in (r.get("by_family") or {}).items():
            oa = row.get("outcome_agreement") or {}
            out[family] = {
                "run_id": r["run_id"],
                "commit": (r.get("git_commit") or "")[:7] or None,
                "created_at": r.get("created_at"),
                "mode": mode,
                "labels": label_wording(oa.get("measured_against")),
                "outcome_agreement": {k: oa.get(k) for k in ("count", "of", "rate", "wilson95")},
            }
    return out
