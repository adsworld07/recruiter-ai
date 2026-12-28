"""Hire Benchmark Lab ground truth: two reviewers, disagreement, adjudication,
the final label, CSV/YAML round trips, and the synthetic-outcome fence (D62, D63, D66)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.benchmark import ground_truth as gt  # noqa: E402
from evals.benchmark.inputs import DATASET_DIR  # noqa: E402
from evals.benchmark.labels import load_labels  # noqa: E402
from evals.benchmark.rubric import load_rubrics  # noqa: E402

LABELS = load_labels(DATASET_DIR)
RUBRICS = load_rubrics()


def _fill(rows, reviewer, slot, rating_for):
    out = []
    for row in rows:
        cells = dict(row, reviewer=reviewer, slot=slot)
        if row["source"] == "function":
            cells["function_view"] = "match"
        else:
            cells["rating"] = rating_for(row)
            cells["evidence_refs"] = "" if cells["rating"] == "NA" else "Built the parcel tracker alone"
            cells["na_reason"] = "unknown" if cells["rating"] == "NA" else ""
        out.append(cells)
    return out


def test_the_draft_author_is_never_a_reviewer() -> None:
    base = {
        "candidate_id": "BE-X001",
        "role_code": "BE",
        "source": "resume",
        "competency_key": "sql_databases",
        "slot": "A",
        "rating": 4,
        "evidence_refs": ["x"],
    }
    with pytest.raises(ValueError, match="draft author"):
        gt.ReviewRow.model_validate({**base, "reviewer": "draft-author: Claude"})
    with pytest.raises(ValueError, match="draft author"):
        gt.Adjudication(
            candidate_id="BE-X001",
            source="resume",
            competency_key="sql_databases",
            adjudicator="Claude",
            rating=4,
            evidence_refs=["x"],
            reason="r",
        )
    with pytest.raises(ValueError, match="evidence"):
        gt.ReviewRow.model_validate({**base, "reviewer": "Priya", "evidence_refs": []})
    assert gt.ReviewRow.model_validate({**base, "reviewer": "Priya"}).state == "supported"


def test_sheet_round_trip_csv_and_yaml(tmp_path) -> None:
    for suffix in (".csv", ".yaml"):
        path = gt.export_sheet(LABELS, RUBRICS, "BE", tmp_path / f"be{suffix}")
        blank = gt.import_sheet(path)
        assert blank == []  # an unfilled sheet holds no reviews
    rows = gt.sheet_rows(LABELS, RUBRICS, "BE")
    assert len(rows) == 11 * (1 + 2 * 5)  # 10 candidates + 1 variant; function + 5 competencies x 2 sources
    assert all(r["rating"] == "" for r in rows), "drafts must not be shown to reviewers"
    filled = _fill(rows, "Priya", "A", lambda r: 4)
    path = tmp_path / "a.csv"
    import csv

    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=gt.SHEET_COLUMNS)
        w.writeheader()
        w.writerows(filled)
    back = gt.import_sheet(path)
    assert len(back) == len(rows) and {r.reviewer for r in back} == {"Priya"}


def test_disagreement_adjudication_and_final_label() -> None:
    rows = [r for r in gt.sheet_rows(LABELS, RUBRICS, "BE") if r["candidate_id"] == "BE-X001"]
    a = [gt._row_from_cells(c) for c in _fill(rows, "Priya", "A", lambda r: 5)]
    # B agrees on state everywhere (4 is also "supported") except postgresql on the resume, rated 2 (absent).
    b = [
        gt._row_from_cells(c)
        for c in _fill(
            rows, "Tomas", "B", lambda r: 2 if (r["source"], r["competency_key"]) == ("resume", "sql_databases") else 4
        )
    ]
    agreements, disagreements, single = gt.compare_reviews(a + b)
    assert len(agreements) == 10 and len(disagreements) == 1 and single == []
    d = disagreements[0]
    assert (d.competency_key, d.a_state, d.b_state) == ("sql_databases", "supported", "absent")
    assert gt.agreement_rate(a + b)["count"] == 10 and gt.agreement_rate(a + b)["of"] == 11

    finals, report = gt.final_labels({"BE-X001": LABELS["BE-X001"]}, RUBRICS, a + b, [])
    assert report["per_candidate"]["BE-X001"] == "open_disagreement" and finals["BE-X001"].labels_status == "draft"

    adj = gt.Adjudication(
        candidate_id="BE-X001",
        source="resume",
        competency_key="sql_databases",
        adjudicator="Lead",
        rating=3,
        evidence_refs=["Designed the PostgreSQL tables"],
        reason="Partial depth",
    )
    finals, report = gt.final_labels({"BE-X001": LABELS["BE-X001"]}, RUBRICS, a + b, [adj])
    f = finals["BE-X001"]
    assert f.labels_status == "adjudicated" and (f.reviewer_a, f.reviewer_b) == ("Priya", "Tomas")
    assert f.resume.competencies["sql_databases"].state == "partially_supported"
    # Agreed rows keep A's number and both notes; nothing is averaged (5 and 4 never become 4.5).
    assert f.resume.competencies["api_services"].rating == 5
    assert f.resume.competencies["api_services"].note == "A=5 B=4"


def test_a_candidate_reviewed_by_one_reviewer_stays_a_draft() -> None:
    rows = [r for r in gt.sheet_rows(LABELS, RUBRICS, "BE") if r["candidate_id"] == "BE-X002"]
    a = [gt._row_from_cells(c) for c in _fill(rows, "Priya", "A", lambda r: 4)]
    finals, report = gt.final_labels({"BE-X002": LABELS["BE-X002"]}, RUBRICS, a, [])
    assert finals["BE-X002"].labels_status == "draft" and report["single_reviewer_rows"] == 11


def test_synthetic_outcomes_cannot_enter_a_predictive_metric() -> None:
    outcomes = gt.load_outcomes(DATASET_DIR)
    assert len(outcomes) == 16 and all(o.synthetic and o.kind == "synthetic" for o in outcomes.values())
    preds = {i: "advance" for i in outcomes}
    with pytest.raises(gt.SyntheticOutcomeRefused):
        gt.predictive_validity(preds, list(outcomes.values()))
    # Stripping the type does not get one through: the flag is checked too, and an unmarked one is refused.
    raw = next(iter(outcomes.values())).model_dump()
    for sneaky in (
        raw,
        {**raw, "kind": "observed"},
        {k: v for k, v in raw.items() if k != "synthetic"} | {"kind": "observed"},
    ):
        with pytest.raises(gt.SyntheticOutcomeRefused):
            gt.predictive_validity(preds, [sneaky])
    observed = {
        "id": "X-1",
        "kind": "observed",
        "synthetic": False,
        "outcome": "hired_performing",
        "months_observed": 6,
        "source": "test",
    }
    assert gt.predictive_validity({"X-1": "advance"}, [observed])["advance"]["n"] == 1


def test_no_report_path_reads_outcomes() -> None:
    """The metrics and comparison modules never import outcomes; the runner reads them only for the leak check."""

    for name in ("metrics.py", "compare.py"):
        src = (REPO_ROOT / "evals" / "benchmark" / name).read_text()
        for forbidden in ("ground_truth", "load_outcomes", "SyntheticOutcome", "predictive", "/outcomes"):
            assert forbidden not in src, (name, forbidden)
    run_src = (REPO_ROOT / "evals" / "benchmark" / "run.py").read_text()
    assert "summarize(records, labels, rubrics, mode)" in run_src  # outcomes are not an argument
    assert "label_leaks(sink, labels, outcomes)" in run_src


def test_adjudicated_labels_replace_drafts(tmp_path) -> None:
    import shutil

    import yaml

    shutil.copytree(DATASET_DIR, tmp_path / "example")
    draft = LABELS["BE-X001"]
    final = draft.model_copy(update={"labels_status": "adjudicated", "reviewer_a": "Priya", "reviewer_b": "Tomas"})
    (tmp_path / "example" / "reviewed").mkdir()
    (tmp_path / "example" / "reviewed" / "be.yaml").write_text(yaml.safe_dump({"labels": [final.model_dump(mode="json")]}))
    loaded = load_labels(tmp_path / "example")
    assert loaded["BE-X001"].labels_status == "adjudicated" and loaded["BE-X002"].labels_status == "draft"
    (tmp_path / "example" / "reviewed" / "be.yaml").write_text(yaml.safe_dump({"labels": [draft.model_dump(mode="json")]}))
    with pytest.raises(ValueError, match="not an adjudicated"):
        load_labels(tmp_path / "example")


# -- per-source verification (recruiter label review; PENDING product decision) --


def _resume_only(cid, reviewer, slot, rating_for=lambda r: 4):
    rows = [r for r in gt.sheet_rows(LABELS, RUBRICS, "BE") if r["candidate_id"] == cid and r["source"] != "interview"]
    return [gt._row_from_cells(c) for c in _fill(rows, reviewer, slot, rating_for)]


def test_a_resume_only_review_verifies_the_resume_and_keeps_the_interview_draft() -> None:
    draft = LABELS["BE-X001"]
    rows = _resume_only("BE-X001", "Recruiter a1", "A") + _resume_only("BE-X001", "Recruiter b2", "B")
    finals, report = gt.final_labels({"BE-X001": draft}, RUBRICS, rows, [])
    f = finals["BE-X001"]
    assert report["per_candidate"]["BE-X001"] == "resume_adjudicated"
    assert report["adjudicated_by_source"] == {"resume": 1, "interview": 0}
    assert f.resume_status == "adjudicated" and f.labels_status == "draft"
    assert (f.reviewer_a, f.reviewer_b) == ("Recruiter a1", "Recruiter b2") and f.draft_author == "Claude"
    assert f.function == "match" and f.resume.competencies["sql_databases"].note == "A=4 B=4"
    assert f.interview == draft.interview  # untouched: still Claude's draft
    # Resume metrics count it as human-verified; resume-plus-interview metrics still say draft (D63).
    assert f.status_for("resume") == "adjudicated" and f.status_for("resume_interview") == "draft"


def test_a_resume_disagreement_blocks_resume_verification_until_adjudicated() -> None:
    draft = LABELS["BE-X001"]
    b = _resume_only("BE-X001", "Recruiter b2", "B", lambda r: 2 if r["competency_key"] == "teaching" else 4)
    rows = _resume_only("BE-X001", "Recruiter a1", "A") + b
    finals, report = gt.final_labels({"BE-X001": draft}, RUBRICS, rows, [])
    assert report["per_candidate"]["BE-X001"] == "open_disagreement" and finals["BE-X001"].resume_status == "draft"
    adj = gt.Adjudication(
        candidate_id="BE-X001", source="resume", competency_key="teaching", adjudicator="Lead", rating=3,
        evidence_refs=["Helped two students with their projects."], reason="Some mentoring, informal",
    )  # fmt: skip
    finals, report = gt.final_labels({"BE-X001": draft}, RUBRICS, rows, [adj])
    assert report["per_candidate"]["BE-X001"] == "resume_adjudicated"
    assert finals["BE-X001"].resume.competencies["teaching"].note.startswith("adjudicated by Lead")


def test_a_half_reviewed_resume_is_incomplete_and_whole_adjudication_still_works() -> None:
    a = _resume_only("BE-X001", "Recruiter a1", "A")
    b = [r for r in _resume_only("BE-X001", "Recruiter b2", "B") if r.competency_key != "teaching"]
    finals, report = gt.final_labels({"BE-X001": LABELS["BE-X001"]}, RUBRICS, a + b, [])
    assert report["per_candidate"]["BE-X001"] == "incomplete_review"
    rows = [r for r in gt.sheet_rows(LABELS, RUBRICS, "BE") if r["candidate_id"] == "BE-X002"]
    whole = [gt._row_from_cells(c) for s in (("Priya", "A"), ("Tomas", "B")) for c in _fill(rows, *s, lambda r: 4)]
    finals, report = gt.final_labels({"BE-X002": LABELS["BE-X002"]}, RUBRICS, whole, [])
    f = finals["BE-X002"]
    assert report["per_candidate"]["BE-X002"] == "adjudicated" and f.labels_status == f.resume_status == "adjudicated"
    assert f.status_for("resume_interview") == "adjudicated"


def test_extra_reviewer_rows_are_ignored_by_finalize(tmp_path) -> None:
    import csv

    rows = [r for r in gt.sheet_rows(LABELS, RUBRICS, "BE") if r["candidate_id"] == "BE-X001"]
    filled = _fill(rows, "Priya", "A", lambda r: 4) + _fill(rows, "Third", "extra", lambda r: 4)
    path = tmp_path / "x.csv"
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=gt.SHEET_COLUMNS)
        w.writeheader()
        w.writerows(filled)
    assert {r.reviewer for r in gt.import_sheet(path)} == {"Priya"}


def test_resume_adjudicated_labels_load_and_measure_per_mode(tmp_path) -> None:
    import shutil

    import yaml

    from evals.benchmark.metrics import _label_status

    shutil.copytree(DATASET_DIR, tmp_path / "example")
    rows = _resume_only("BE-X001", "Recruiter a1", "A") + _resume_only("BE-X001", "Recruiter b2", "B")
    finals, _ = gt.final_labels({"BE-X001": LABELS["BE-X001"]}, RUBRICS, rows, [])
    (tmp_path / "example" / "reviewed").mkdir()
    doc = {"labels": [finals["BE-X001"].model_dump(mode="json")]}
    (tmp_path / "example" / "reviewed" / "be.yaml").write_text(yaml.safe_dump(doc))
    loaded = load_labels(tmp_path / "example")
    assert loaded["BE-X001"].resume_status == "adjudicated"
    two = [loaded["BE-X001"], loaded["BE-X002"]]
    assert _label_status(two, "resume") == {"adjudicated": 1, "draft": 1}
    assert _label_status(two, "resume_interview") == {"draft": 2}
