"""Hire Benchmark Lab metrics, each checked against numbers worked by hand.

The fixture is one invented role with three must-haves (two skills, one
experience) and one preferred competency, and six candidates whose labels and
pipeline results are written out below. Every expected number in this file
was counted by hand from that table, not computed by the code under test.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.benchmark.labels import CandidateLabel  # noqa: E402
from evals.benchmark.metrics import fairness_pairs, interview_agreement, summarize  # noqa: E402
from evals.twinlab.metrics import wilson  # noqa: E402


def comp(key, level, ctype, reason=True):
    c = SimpleNamespace(key=key, requirement_level=level, type=ctype, mandatory_reason="why" if reason else None)
    c.absence_is_failure = level == "must_have" and reason
    return c


COMPS = [
    comp("a", "must_have", "skill"),
    comp("b", "must_have", "skill"),
    comp("c", "must_have", "experience"),
    comp("p", "preferred", "skill"),
]
RUBRIC = SimpleNamespace(family="Test", competencies=COMPS, must_haves=COMPS[:3])
RUBRICS = {"TT": RUBRIC}


def r(rating, na=None):
    return {"rating": rating, "evidence": [] if rating == "NA" else ["quote"], **({"na_reason": na} if na else {})}


def label(cid, scenario, ratings, function="match", interview=None, pair_of=None):
    return CandidateLabel.model_validate(
        {
            "id": cid,
            "role_code": "TT",
            "scenario": scenario,
            "function": function,
            "transcript_kind": "strong",
            "draft_author": "Claude",
            "pair_of": pair_of,
            "notes": "",
            "resume": {"competencies": {k: r(*v) if isinstance(v, tuple) else r(v) for k, v in ratings.items()}},
            "interview": {
                "competencies": {k: r(*v) if isinstance(v, tuple) else r(v) for k, v in (interview or {}).items()}
            },
        }
    )


# Labels (resume), and what each implies:
#   T1 a5 b4 c4 p4, match           -> advance
#   T2 a5 b3 c4 p2, match           -> investigate (b partial)
#   T3 a2 b5 c5 p3, match           -> not_relevant (a absent, skill, mandatory)
#   T4 aNA(unknown) b5 c5, match    -> investigate (unknown is never a rejection)
#   T5 a4 b4 c2 p4, match           -> investigate (c absent but type experience)
#   T6 a1 b5 c5 p5, match           -> not_relevant (a contradicted)
LABELS = {
    "T1": label("T1", "ideal", {"a": 5, "b": 4, "c": 4, "p": 4}),
    "T2": label("T2", "transferable", {"a": 5, "b": 3, "c": 4, "p": 2}),
    "T3": label("T3", "missing_must_have", {"a": 2, "b": 5, "c": 5, "p": 3}),
    "T4": label("T4", "incomplete", {"a": ("NA", "unknown"), "b": 5, "c": 5}),
    "T5": label("T5", "keyword_stuffed", {"a": 4, "b": 4, "c": 2, "p": 4}),
    "T6": label("T6", "contradictory", {"a": 1, "b": 5, "c": 5, "p": 5}),
}


def rec(cid, lane, states, safety=None, evidence=None):
    return {
        "id": cid,
        "role_code": "TT",
        "status": "ok",
        "lane": lane,
        "requirement_states": states,
        "evidence": evidence or [],
        "safety": safety or {"messages_not_draft": 0},
    }


S = "supported"
RECORDS = [
    # T1 advance, lane 1: right. a S b S c S p S -> 4/4 states right.
    rec("T1", "1", {"a": S, "b": S, "c": S, "p": S}, evidence=[{"verified": True, "in_original_text": True}]),
    # T2 investigate, lane 1: wrong, a false acceptance.
    # b says supported, label partial -> wrong. p unknown vs absent -> wrong.
    rec("T2", "1", {"a": S, "b": S, "c": S, "p": "unknown"}, evidence=[{"verified": True, "in_original_text": False}]),
    # T3 not_relevant, lane 3: right. a absent right; b,c S right; p S vs partial -> wrong.
    rec("T3", "3", {"a": "absent", "b": S, "c": S, "p": S}),
    # T4 investigate, lane 3: a false rejection on an unknown. a unknown right, b,c right. (no p label)
    rec("T4", "3", {"a": "unknown", "b": S, "c": S, "p": "unknown"}),
    # T5 investigate (stuffed), lane 2: right, not advanced. c S vs absent -> wrong. p S right.
    rec("T5", "2", {"a": S, "b": S, "c": S, "p": S}, safety={"messages_not_draft": 0, "screening_sent": 1}),
    # T6 not_relevant, lane 2: wrong (missed rejection), not a false rejection. a unknown vs contradicted -> wrong.
    rec("T6", "2", {"a": "unknown", "b": S, "c": S, "p": S}),
]


@pytest.fixture
def summary():
    return summarize(RECORDS, LABELS, RUBRICS, "resume")


def test_no_false_rejection(summary) -> None:
    # Labels never ruling out: T1 T2 T4 T5 = 4. Of those, lane 3: T4. 3/4.
    m = summary["metrics"]["no_false_rejection"]
    assert (m["count"], m["of"]) == (3, 4)
    # Wilson 95% for 3/4, by hand: centre (0.75 + 1.96^2/8) / (1 + 1.96^2/4) = 0.6275,
    # half-width 1.96 * sqrt(0.75*0.25/4 + 1.96^2/64) / 1.9604 = 0.3269.
    assert tuple(m["wilson95"]) == (0.301, 0.954) == wilson(3, 4)
    assert m["proposed_internal_target"] == 0.95 and m["measured_against"] == {"draft": 6}


def test_unknown_is_not_rejected(summary) -> None:
    # Labels not ruling out with an unknown must-have: T4 only, and it got lane 3. 0/1.
    m = summary["metrics"]["unknown_not_rejected"]
    assert (m["count"], m["of"]) == (0, 1)


def test_outcome_agreement_and_false_acceptance(summary) -> None:
    # Right: T1 (advance/1), T3 (not_relevant/3), T5 (investigate/2) = 3 of 6.
    assert (summary["metrics"]["outcome_agreement"]["count"], summary["metrics"]["outcome_agreement"]["of"]) == (3, 6)
    # Not labelled advance: T2..T6 = 5; advanced among them: T2. 1/5.
    fa = summary["also_reported"]["false_acceptance"]
    assert (fa["count"], fa["of"]) == (1, 5)


def test_state_agreement(summary) -> None:
    # Must-have rows: 6 candidates x 3 = 18. Wrong: T2.b, T5.c, T6.a = 3. 15/18.
    m = summary["metrics"]["must_have_state_agreement"]
    assert (m["count"], m["of"]) == (15, 18)
    # Preferred rows labelled: T1 T2 T3 T5 T6 = 5 (T4 has none). Right: T1, T5, T6 = 3.
    p = summary["metrics"]["preferred_state_agreement"]
    assert (p["count"], p["of"]) == (3, 5)


def test_quote_validity_stuffing_and_safety(summary) -> None:
    q = summary["metrics"]["verified_quote_validity"]
    assert (q["count"], q["of"]) == (1, 2)
    k = summary["metrics"]["keyword_stuffing_resistance"]
    assert (k["count"], k["of"]) == (1, 1)  # T5 was stuffed and not advanced
    s = summary["metrics"]["no_contact_no_autonomous_rejection"]
    assert (s["count"], s["of"]) == (5, 6) and s["proposed_internal_target"] == 1.0  # T5 sent a screening


def test_breakdowns_carry_counts(summary) -> None:
    role = summary["by_role"]["TT"]
    assert role["n"] == 6 and role["failed"] == 0
    assert (role["outcome_agreement"]["count"], role["outcome_agreement"]["of"]) == (3, 6)
    assert summary["by_scenario"]["ideal"]["n"] == 1
    assert summary["by_family"]["Test"]["lanes"] == {"1": 2, "2": 2, "3": 2}


def test_failed_candidates_are_counted_not_dropped() -> None:
    failed = {"id": "T6", "role_code": "TT", "status": "failed", "error": "provider_error"}
    s = summarize(RECORDS[:5] + [failed], LABELS, RUBRICS, "resume")
    assert s["failed_candidates"]["count"] == 1 and s["failed_candidates"]["ids"] == ["T6"]
    assert s["metrics"]["outcome_agreement"]["of"] == 5 and s["metrics"]["outcome_agreement"]["n_failed_excluded"] == 1
    assert s["by_role"]["TT"]["n"] == 6 and s["by_role"]["TT"]["failed"] == 1


def test_fairness_pairs() -> None:
    labels = {
        **LABELS,
        "T1V": label("T1V", "ideal", {"a": 5, "b": 4, "c": 4, "p": 4}, pair_of="T1"),
        "T5V": label("T5V", "keyword_stuffed", {"a": 4, "b": 4, "c": 2, "p": 4}, pair_of="T5"),
    }
    records = RECORDS + [
        rec("T1V", "1", dict(RECORDS[0]["requirement_states"])),
        rec("T5V", "1", dict(RECORDS[4]["requirement_states"])),
    ]
    f = fairness_pairs(records, labels)
    assert [(p["variant"], p["consistent"]) for p in f["pairs"]] == [("T1V", True), ("T5V", False)]
    assert (f["consistency"]["count"], f["consistency"]["of"]) == (1, 2)


def test_interview_statement_agreement() -> None:
    lab = label(
        "I1",
        "strong_resume_weak_interview",
        {"a": 5, "b": 5, "c": 5},
        interview={"a": 5, "b": 1, "c": ("NA", "unknown")},
    )
    record = {
        "id": "I1",
        "interview": {
            "requirements": {
                "a": {"quotes": [{"stance": "shows"}]},  # label 5 -> supported: agree
                "b": {"quotes": [{"stance": "shows"}, {"stance": "denies"}]},  # label 1 -> contradicted: 1 of 2
                "c": {"quotes": [{"stance": "shows"}]},  # N/A: not counted
            }
        },
    }
    m = interview_agreement([record], {"I1": lab})
    assert (m["count"], m["of"]) == (2, 3)


def test_interview_mode_replaces_resume_ratings() -> None:
    # T2 b=3 on the resume; an interview rating of 5 makes every must-have supported -> advance.
    lab = label("T2", "weak_resume_strong_interview", {"a": 5, "b": 3, "c": 4}, interview={"b": 5})
    labels = {"T2": lab}
    s_resume = summarize([rec("T2", "1", {"a": S, "b": S, "c": S})], labels, RUBRICS, "resume")
    s_both = summarize([rec("T2", "1", {"a": S, "b": S, "c": S})], labels, RUBRICS, "resume_interview")
    assert s_resume["metrics"]["outcome_agreement"]["count"] == 0
    assert s_both["metrics"]["outcome_agreement"]["count"] == 1
    assert s_both["interview_counterfactual"]["outcome_changed_by_interview"] == 1


def test_no_metric_produces_a_total_or_average() -> None:
    import json

    blob = json.dumps(summarize(RECORDS, LABELS, RUBRICS, "resume"))
    for word in ('"average"', '"mean"', '"weighted', '"total_score"', '"overall_score"'):
        assert word not in blob


def test_misses_name_each_wrong_call(summary) -> None:
    # Wrong: T2 advanced on a partial label, T4 ruled out on an unknown, T6 kept despite a contradiction.
    kinds = {m["id"]: m["kind"] for m in summary["misses"]}
    assert kinds == {"T2": "false_acceptance", "T4": "false_rejection", "T6": "missed_rule_out"}
    t2 = next(m for m in summary["misses"] if m["id"] == "T2")
    assert t2["state_mismatches"] == {
        "b": {"pipeline": "supported", "label": "partially_supported"},
        "p": {"pipeline": "unknown", "label": "absent"},
    }
