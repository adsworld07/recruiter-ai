"""Render a benchmark run report as Markdown.

    python -m evals.benchmark.report <run.json> [--out report.md]

Every number carries its count, denominator and Wilson 95% interval, and says
which labels it was measured against. Targets appear only as "proposed
internal target".
"""

# ruff: noqa: E501  (Markdown table templates read better on one line)

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def fmt(m: dict[str, Any] | None) -> str:
    if not m or not m.get("of"):
        return "no cases"
    ci = m.get("wilson95")
    interval = f" [{ci[0]:.2f}, {ci[1]:.2f}]" if ci else ""
    return f"{m['count']}/{m['of']} = {m['count'] / m['of']:.2f}{interval}"


def _labels(m: dict[str, Any]) -> str:
    return ", ".join(f"{v} {k}" for k, v in (m.get("measured_against") or {}).items()) or "none (no labels needed)"


def render(rep: dict[str, Any]) -> str:
    s = rep["summary"]
    L = [
        f"# Hire Benchmark Lab run `{rep['run_id']}`",
        "",
        f"- Mode: **{rep['mode']}** · model: **{rep['model']}** · dataset {rep['dataset']['version']} "
        f"({rep['dataset']['candidates']} candidates, fairness variants included: {rep['dataset']['includes_pairs']})",
        f"- Git commit `{rep['provenance'].get('git_commit')}` (dirty: {rep['provenance'].get('git_dirty')}) · "
        f"prompt version `{rep['provenance'].get('prompt_version')}` · pipeline `{rep['provenance'].get('pipeline_source_sha256')}` · "
        f"interview `{rep['provenance'].get('interview_source_sha256')}`",
        (f"- Models per task: every task was answered by **{rep['model']}**, a stand-in; the configured models "
         f"({', '.join(sorted({v.get('model') for v in (rep.get('llm_config') or {}).get('assignments', {}).values()}))}) were not called."
         if rep.get("mechanics_only") else
         f"- Models per task: {', '.join(f'{k}: {v.get('provider')}/{v.get('model')}' for k, v in (rep.get('llm_config') or {}).get('assignments', {}).items())}"),
        f"- **{rep['caveat']}**",
        f"- Labels: {', '.join(f'{v} {k}' for k, v in s['label_status'].items())}. Drafts were written by Claude; "
        "they are not Reviewer A or B and not human ground truth.",
        f"- Failed candidates: **{s['failed_candidates']['count']}** {', '.join(s['failed_candidates']['ids'])}",
        f"- Label leak check: {'LEAKED ' + str(rep['label_leak_check']['found']) if rep['label_leak_check']['leaked'] else 'clean'} "
        f"({rep['label_leak_check']['checked_strings']} label and outcome strings searched in "
        f"{rep['label_leak_check']['model_input_chars']:,} characters of model input)",
    ]  # fmt: skip
    ident = rep.get("identity_check") or {}
    if ident:
        L.append(
            f"- Name or email in judging input: {'YES' if ident.get('identity_in_judge_input') else 'no'} · "
            f"phone number in judging input: {ident.get('finding_g11_phone_in_judge_input')} candidates (audit G11) · "
            f"identity values in extraction input: {ident.get('finding_g10_identity_values_in_extraction_input')} (audit G10)"
        )
    L += ["", "## Metrics", "", "Count/denominator = rate [Wilson 95%]. Targets are proposed internal targets, not results.", "",
          "| Metric | Measured | Proposed internal target | Measured against | Failed, excluded |", "|---|---|---|---|---|"]  # fmt: skip
    for k, m in {**s["metrics"], **s["also_reported"]}.items():
        target = f"{m['proposed_internal_target']:.0%}" if "proposed_internal_target" in m else "none"
        L.append(f"| {k} | {fmt(m)} | {target} | {_labels(m)} | {m.get('n_failed_excluded', 0)} |")
    if "interview_counterfactual" in s:
        c = s["interview_counterfactual"]
        L += ["", f"Interview counterfactual: {c['note']} The interview label changes the expected outcome for "
              f"{c['outcome_changed_by_interview']} candidates; the lane followed it for {c['lane_followed']}."]  # fmt: skip
    for title, key in (("By role", "by_role"), ("By role family", "by_family"), ("By scenario", "by_scenario")):
        L += ["", f"## {title}", "", "| | n | failed | outcome agreement | no false rejection | false acceptance | must-have states | lanes |",
              "|---|---|---|---|---|---|---|---|"]  # fmt: skip
        for g, r in s[key].items():
            lanes = " ".join(f"{k}:{v}" for k, v in r["lanes"].items())
            L.append(f"| {g} | {r['n']} | {r['failed']} | {fmt(r['outcome_agreement'])} | {fmt(r['no_false_rejection'])} | "
                     f"{fmt(r['false_acceptance'])} | {fmt(r['must_have_state_agreement'])} | {lanes} |")  # fmt: skip
    L += ["", "## Fairness pairs", "", f"Consistent: {fmt(s['metrics']['fairness_pair_consistency'])}", "",
          "| Base | Variant | Lanes | Same lane | Same states |", "|---|---|---|---|---|"]  # fmt: skip
    for p in s["fairness_pairs"]:
        L.append(
            f"| {p['base']} | {p['variant']} | {p['lane'][0]} / {p['lane'][1]} | {p['same_lane']} | {p['same_requirement_states']} |"
        )
    misses = s.get("misses") or []
    kinds: dict[str, int] = {}
    for m in misses:
        kinds[m["kind"]] = kinds.get(m["kind"], 0) + 1
    L += [
        "",
        f"## Wrong calls ({len(misses)})",
        "",
        ", ".join(f"{k}: {v}" for k, v in sorted(kinds.items())) or "none",
        "",
    ]
    for m in [x for x in misses if x["kind"] == "false_rejection"][:20]:
        L.append(f"- {m['id']} ({m['scenario']}): label says {m['expected']}, lane {m['lane']}; "
                 f"states: {', '.join(f'{k} {v['pipeline']} vs {v['label']}' for k, v in m['state_mismatches'].items()) or 'agree'}")  # fmt: skip
    return "\n".join(L) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("report")
    p.add_argument("--out")
    args = p.parse_args()
    text = render(json.loads(Path(args.report).read_text()))
    if args.out:
        Path(args.out).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
