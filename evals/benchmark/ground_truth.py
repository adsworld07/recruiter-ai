"""Ground truth: two human reviewers, their disagreements, adjudication, the final label.
Also the synthetic-outcome fence.

The workflow (D62, D63):

1. `export_sheet` writes a blank review sheet (CSV or YAML) per role: one row
   per candidate, source (resume, interview) and competency, plus one
   function row. Drafts are NOT shown, so a reviewer is not anchored by them.
2. Reviewer A and Reviewer B fill it independently: a 1-5 rating or N/A with
   a reason, and the exact words their rating rests on (evidence refs).
3. `import_sheet` reads the sheets back. A row signed by the draft author
   (Claude) is refused: a draft is never Reviewer A or B.
4. `compare_reviews` maps each rating to an evidence state through the one
   tested function, `labels.rating_to_state`. Two ratings that land on the
   same state agree; ratings are never averaged. Every other pair is a
   `Disagreement`, kept with both reviewers' evidence.
5. An `Adjudication` settles one disagreement, with a reason.
6. `final_labels` produces a label marked `adjudicated` only for a candidate
   whose every row was rated by both reviewers and whose every disagreement
   was settled. Verification is also per source: a candidate whose function
   row and every resume row are agreed or settled, with the interview not
   (yet) reviewed, gets its resume adjudicated (`resume_status`) and keeps the
   interview draft. Anything short of that stays a draft and is reported.

Rows whose slot is `extra` (a third or later reviewer, as the recruiter
survey exports them) are read by the adjudicator and ignored here.

Outcomes: every outcome in this dataset is synthetic. `predictive_validity`
is the only door to an outcome metric and refuses anything synthetic, by type
and by flag, so a synthetic outcome cannot enter one (D66).
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from evals.benchmark.labels import (
    CandidateLabel,
    CompetencyRating,
    FunctionView,
    NaReason,
    Rating,
    SourceLabels,
    rating_to_state,
)

Source = Literal["resume", "interview", "function"]
Slot = Literal["A", "B"]
DRAFT_AUTHORS = ("claude",)
FUNCTION_KEY = "function"
EXTRA_SLOT = "extra"
SHEET_COLUMNS = [
    "candidate_id",
    "role_code",
    "source",
    "competency_key",
    "competency_name",
    "reviewer",
    "slot",
    "rating",
    "na_reason",
    "function_view",
    "evidence_refs",
    "note",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _is_draft_author(name: str) -> bool:
    return any(a in name.lower() for a in DRAFT_AUTHORS)


class ReviewRow(_Strict):
    candidate_id: str
    role_code: str
    source: Source
    competency_key: str
    reviewer: str
    slot: Slot
    rating: Rating | None = None
    na_reason: NaReason | None = None
    function_view: FunctionView | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    note: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> ReviewRow:
        if not self.reviewer.strip():
            raise ValueError("a review row names its reviewer")
        if _is_draft_author(self.reviewer):
            raise ValueError("the draft author cannot be Reviewer A or B (D63)")
        if self.source == "function":
            if self.function_view is None or self.rating is not None:
                raise ValueError("a function row carries function_view and no rating")
            return self
        if self.rating is None:
            raise ValueError("a competency row needs a rating: 1 to 5 or NA")
        rating_to_state(self.rating, self.na_reason)
        if self.rating != "NA" and not self.evidence_refs:
            raise ValueError("a rating needs the words it rests on (evidence_refs)")
        return self

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.candidate_id, self.source, self.competency_key)

    @property
    def state(self) -> str:
        return self.function_view if self.source == "function" else rating_to_state(self.rating, self.na_reason)


class Disagreement(_Strict):
    candidate_id: str
    source: Source
    competency_key: str
    a: ReviewRow
    b: ReviewRow
    a_state: str
    b_state: str


class Adjudication(_Strict):
    candidate_id: str
    source: Source
    competency_key: str
    adjudicator: str
    rating: Rating | None = None
    na_reason: NaReason | None = None
    function_view: FunctionView | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    reason: str

    @model_validator(mode="after")
    def _shape(self) -> Adjudication:
        if _is_draft_author(self.adjudicator):
            raise ValueError("the draft author cannot adjudicate (D63)")
        if not self.reason.strip():
            raise ValueError("an adjudication gives its reason")
        if self.source == "function":
            if self.function_view is None:
                raise ValueError("a function adjudication carries function_view")
        else:
            if self.rating is None:
                raise ValueError("an adjudication gives a rating")
            rating_to_state(self.rating, self.na_reason)
            if self.rating != "NA" and not self.evidence_refs:
                raise ValueError("an adjudicated rating needs evidence_refs")
        return self

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.candidate_id, self.source, self.competency_key)


# -- sheets ------------------------------------------------------------------


def sheet_rows(labels: dict[str, CandidateLabel], rubrics: dict[str, Any], role_code: str) -> list[dict[str, str]]:
    """Blank rows for one role. Drafts are deliberately not included."""
    rubric = rubrics[role_code]
    rows = []
    for cid in sorted(i for i, lab in labels.items() if lab.role_code == role_code):
        rows.append(
            {
                "candidate_id": cid,
                "role_code": role_code,
                "source": "function",
                "competency_key": FUNCTION_KEY,
                "competency_name": f"Function: {rubric.function_label}",
            }
        )
        for source in ("resume", "interview"):
            for c in rubric.competencies:
                rows.append(
                    {
                        "candidate_id": cid,
                        "role_code": role_code,
                        "source": source,
                        "competency_key": c.key,
                        "competency_name": c.name,
                    }
                )
    return [{col: r.get(col, "") for col in SHEET_COLUMNS} for r in rows]


def export_sheet(labels: dict[str, CandidateLabel], rubrics: dict[str, Any], role_code: str, path: Path) -> Path:
    rows = sheet_rows(labels, rubrics, role_code)
    if path.suffix in (".yaml", ".yml"):
        path.write_text(yaml.safe_dump({"role_code": role_code, "synthetic": True, "reviews": rows}, sort_keys=False))
    else:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=SHEET_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
        path.write_text(buf.getvalue())
    return path


def _row_from_cells(cells: dict[str, Any]) -> ReviewRow | None:
    rating = str(cells.get("rating") or "").strip()
    view = str(cells.get("function_view") or "").strip()
    if not rating and not view:
        return None  # an unfilled row is not a review
    if str(cells.get("slot") or "").strip().lower() == EXTRA_SLOT:
        return None  # a third or later reviewer: for the adjudicator to read, never Reviewer A or B
    refs = cells.get("evidence_refs") or []
    if isinstance(refs, str):
        refs = [r.strip() for r in refs.split("|") if r.strip()]
    return ReviewRow(
        candidate_id=cells["candidate_id"],
        role_code=cells["role_code"],
        source=cells["source"],
        competency_key=cells["competency_key"],
        reviewer=str(cells.get("reviewer") or ""),
        slot=cells.get("slot"),
        rating=(None if not rating else "NA" if rating.upper() in ("NA", "N/A") else int(rating)),
        na_reason=(cells.get("na_reason") or None),
        function_view=(view or None),
        evidence_refs=refs,
        note=(cells.get("note") or None),
    )


def import_sheet(path: Path) -> list[ReviewRow]:
    if path.suffix in (".yaml", ".yml"):
        cells = yaml.safe_load(path.read_text())["reviews"]
    else:
        cells = list(csv.DictReader(io.StringIO(path.read_text())))
    rows = [r for r in (_row_from_cells(c) for c in cells) if r is not None]
    seen = set()
    for r in rows:
        if (r.key, r.slot) in seen:
            raise ValueError(f"two {r.slot} reviews for {r.key}")
        seen.add((r.key, r.slot))
    return rows


# -- comparison, adjudication, final labels ----------------------------------


def compare_reviews(
    rows: list[ReviewRow],
) -> tuple[dict[tuple, tuple[ReviewRow, ReviewRow]], list[Disagreement], list[tuple]]:
    """Pairs A with B. Returns (agreements, disagreements, rows rated by only one reviewer)."""
    by_key: dict[tuple, dict[str, ReviewRow]] = defaultdict(dict)
    for r in rows:
        if r.slot in by_key[r.key]:
            raise ValueError(f"two {r.slot} reviews for {r.key}")
        by_key[r.key][r.slot] = r
    agreements, disagreements, single = {}, [], []
    for key, pair in sorted(by_key.items()):
        if set(pair) != {"A", "B"}:
            single.append(key)
            continue
        a, b = pair["A"], pair["B"]
        if a.reviewer == b.reviewer:
            raise ValueError(f"Reviewer A and Reviewer B are the same person for {key}")
        if a.state == b.state:
            agreements[key] = (a, b)
        else:
            disagreements.append(
                Disagreement(
                    candidate_id=key[0],
                    source=key[1],
                    competency_key=key[2],
                    a=a,
                    b=b,
                    a_state=a.state,
                    b_state=b.state,
                )
            )
    return agreements, disagreements, single


def agreement_rate(rows: list[ReviewRow]) -> dict[str, Any]:
    """Inter-reviewer agreement on evidence state (not on the number)."""
    from evals.twinlab.metrics import rate

    agreements, disagreements, single = compare_reviews(rows)
    return {**rate(len(agreements), len(agreements) + len(disagreements)), "single_reviewer_rows": len(single)}


def final_labels(
    drafts: dict[str, CandidateLabel], rubrics: dict[str, Any], rows: list[ReviewRow], adjudications: list[Adjudication]
) -> tuple[dict[str, CandidateLabel], dict[str, Any]]:
    """Adjudicated labels where the review is complete; drafts, unchanged, everywhere else.

    Per candidate, per source: the whole label (function, resume, interview)
    when every row is reviewed and settled; else the function and resume
    alone when those are (resume_status "adjudicated", interview still the
    draft); else the draft.
    """
    agreements, disagreements, single = compare_reviews(rows)
    settled = {a.key: a for a in adjudications}
    disagreed = {(d.candidate_id, d.source, d.competency_key): d for d in disagreements}
    open_keys = {k for k in disagreed if k not in settled}
    out: dict[str, CandidateLabel] = {}
    status: dict[str, str] = {}
    for cid, draft in drafts.items():
        rubric = rubrics[draft.role_code]
        resume_keys = [(cid, "function", FUNCTION_KEY)] + [(cid, "resume", c.key) for c in rubric.competencies]
        keys = resume_keys + [(cid, "interview", c.key) for c in rubric.competencies]
        reviewed = {k for k in keys if k in agreements or k in disagreed}
        if not reviewed:
            out[cid], status[cid] = draft, "draft"
            continue
        if reviewed >= set(keys) and not open_keys & set(keys):
            used = keys
        elif reviewed >= set(resume_keys) and not open_keys & set(resume_keys):
            used = resume_keys
        else:
            complete = reviewed >= set(keys) or reviewed >= set(resume_keys)
            out[cid], status[cid] = draft, ("open_disagreement" if complete else "incomplete_review")
            continue
        a_name = b_name = None
        function = draft.function
        sources: dict[str, dict[str, CompetencyRating]] = {"resume": {}, "interview": {}}
        for k in used:
            if k in agreements:
                a, b = agreements[k]
                a_name, b_name = a.reviewer, b.reviewer
                if k[1] == "function":
                    function = a.function_view
                else:
                    # Same state from both: keep A's rating, carry both reviewers' evidence. Never averaged.
                    refs = list(dict.fromkeys(a.evidence_refs + b.evidence_refs))
                    sources[k[1]][k[2]] = CompetencyRating(
                        rating=a.rating, na_reason=a.na_reason, evidence=refs, note=f"A={a.rating} B={b.rating}"
                    )
            else:
                adj, d = settled[k], disagreed[k]
                a_name, b_name = d.a.reviewer, d.b.reviewer
                if k[1] == "function":
                    function = adj.function_view
                else:
                    sources[k[1]][k[2]] = CompetencyRating(
                        rating=adj.rating,
                        na_reason=adj.na_reason,
                        evidence=adj.evidence_refs,
                        note=f"adjudicated by {adj.adjudicator}: {adj.reason}",
                    )
        whole = used is keys
        update: dict[str, Any] = {
            "reviewer_a": a_name,
            "reviewer_b": b_name,
            "function": function,
            "resume": SourceLabels(competencies=sources["resume"]),
            "resume_status": "adjudicated",
        }
        if whole:
            update |= {"labels_status": "adjudicated", "interview": SourceLabels(competencies=sources["interview"])}
        out[cid] = CandidateLabel.model_validate(draft.model_copy(update=update).model_dump())
        status[cid] = "adjudicated" if whole else "resume_adjudicated"
    counts: dict[str, int] = defaultdict(int)
    for s in status.values():
        counts[s] += 1
    return out, {
        "status": dict(counts),
        # What each mode's metrics will be measured against for these candidates (D63).
        "adjudicated_by_source": {
            "resume": sum(1 for s in status.values() if s in ("adjudicated", "resume_adjudicated")),
            "interview": counts.get("adjudicated", 0),
        },
        "open_disagreements": len(open_keys),
        "single_reviewer_rows": len(single),
        "per_candidate": status,
    }


# -- outcomes ---------------------------------------------------------------


class SyntheticOutcome(_Strict):
    """An invented outcome. Exists to exercise the plumbing; never evidence of anything."""

    id: str
    kind: Literal["synthetic"]
    synthetic: Literal[True]
    outcome: str
    months_observed: int
    note: str


class ObservedOutcome(_Strict):
    """A real, recorded outcome. None exist in this benchmark."""

    id: str
    kind: Literal["observed"]
    synthetic: Literal[False]
    outcome: str
    months_observed: int
    source: str


class SyntheticOutcomeRefused(ValueError):
    pass


def load_outcomes(dataset_dir: Path) -> dict[str, SyntheticOutcome]:
    out: dict[str, SyntheticOutcome] = {}
    for path in sorted((dataset_dir / "outcomes").glob("*.yaml")):
        doc = yaml.safe_load(path.read_text())
        if doc.get("kind") != "synthetic" or doc.get("synthetic") is not True:
            raise ValueError(f"{path.name}: benchmark outcomes must be marked synthetic")
        for row in doc["outcomes"]:
            o = SyntheticOutcome.model_validate(row)
            out[o.id] = o
    return out


def predictive_validity(predictions: dict[str, str], outcomes: list[Any]) -> dict[str, Any]:
    """The only door to an outcome metric. Refuses synthetic outcomes, by type and by flag (D66).

    Even with observed outcomes, this reports how outcomes are distributed per
    lane, with counts. It is not, and must not be presented as, a claim that
    Recruiter AI predicts job performance.
    """
    from evals.twinlab.metrics import rate

    for o in outcomes:
        data = o.model_dump() if isinstance(o, BaseModel) else dict(o)
        if isinstance(o, SyntheticOutcome) or data.get("synthetic") is not False or data.get("kind") != "observed":
            raise SyntheticOutcomeRefused(
                f"{data.get('id')}: a synthetic or unmarked outcome cannot enter a predictive-validity metric"
            )
    observed = [ObservedOutcome.model_validate(o.model_dump() if isinstance(o, BaseModel) else o) for o in outcomes]
    by_lane: dict[str, list[ObservedOutcome]] = defaultdict(list)
    for o in observed:
        if o.id in predictions:
            by_lane[predictions[o.id]].append(o)
    return {
        lane: {"n": len(rows), "performing": rate(sum(1 for r in rows if r.outcome == "hired_performing"), len(rows))}
        for lane, rows in sorted(by_lane.items())
    }


def main() -> None:
    import argparse

    from evals.benchmark.inputs import DATASET_DIR
    from evals.benchmark.labels import load_labels
    from evals.benchmark.rubric import load_rubrics

    p = argparse.ArgumentParser(description="Export blank review sheets, or build final labels from filled ones.")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--role", required=True)
    e.add_argument("--out", required=True, help=".csv or .yaml")
    f = sub.add_parser("finalize")
    f.add_argument("sheets", nargs="+")
    f.add_argument("--adjudications")
    f.add_argument("--out", required=True)
    args = p.parse_args()
    labels, rubrics = load_labels(DATASET_DIR), load_rubrics()
    if args.cmd == "export":
        print(export_sheet(labels, rubrics, args.role, Path(args.out)))
        return
    rows = [r for s in args.sheets for r in import_sheet(Path(s))]
    adjs = (
        [Adjudication.model_validate(a) for a in (yaml.safe_load(Path(args.adjudications).read_text()) or [])]
        if args.adjudications
        else []
    )
    finals, report = final_labels(labels, rubrics, rows, adjs)
    Path(args.out).write_text(
        yaml.safe_dump(
            {
                "synthetic": True,
                "report": {k: v for k, v in report.items() if k != "per_candidate"},
                "labels": [
                    finals[i].model_dump(mode="json")
                    for i in sorted(finals)
                    if finals[i].resume_status == "adjudicated"
                ],
            },
            sort_keys=False,
        )
    )
    print(
        report["status"],
        "adjudicated by source:",
        report["adjudicated_by_source"],
        "open disagreements:",
        report["open_disagreements"],
    )


if __name__ == "__main__":
    main()
