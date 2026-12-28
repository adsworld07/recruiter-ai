"""Recruiter label review: the pure parts (design 2026-12-21, approved 2026-12-22).

A recruiter outside Recruiter AI checks the benchmark's answer key through a link.
For each synthetic candidate they answer the job-type question and every
rubric competency on the resume BLIND; each answer is locked when stored, and
only then is Claude's draft for that item shown, with Agree or Disagree.

What this module guarantees:

- It reads only the synthetic benchmark dataset: rubrics, `inputs/*.yaml`
  resume text and Claude's draft labels (`labels/*.yaml`, never `reviewed/`).
  Nothing here calls a model.
- A blind answer maps onto the reviewer scale exactly as `ground_truth`
  reads it (D62): Shown 4, Partly 3, Not shown with a detailed history 2,
  Says otherwise 1, too little to tell N/A (unknown). Any answer but N/A rests
  on at least one resume line, quoted exactly.
- Nothing is averaged and nothing becomes a score. Agreement is state
  against state, counted, with a Wilson 95% bracket and the D78 small-cell rule.
- Agreement with Claude verifies nothing. Only the first two recruiters to
  complete a candidate become Reviewer A and B (by completion order) in the
  export that `ground_truth finalize` reads.
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from recruiter_ai.platform.quality import count_cell, share_cell

INVITE_SIZE = 5
EXTRA_SLOT = "extra"
FUNCTION_ITEM = "function"
OVERALL_ITEM = "overall"
REASON_MAX = 500
# The columns `ground_truth.export_sheet` writes and `import_sheet` reads (pinned by a test).
SHEET_COLUMNS = [
    "candidate_id", "role_code", "source", "competency_key", "competency_name", "reviewer", "slot",
    "rating", "na_reason", "function_view", "evidence_refs", "note",
]  # fmt: skip

# The recruiter's answer -> (rating, na_reason) on the reviewer scale (D62).
CHOICES: dict[str, tuple[str, str | None]] = {
    "shown": ("4", None),
    "partly": ("3", None),
    "not_shown_absent": ("2", None),
    "not_shown_unknown": ("NA", "unknown"),
    "says_otherwise": ("1", None),
}
FUNCTION_CHOICES = {
    "same": "match", "related": "adjacent", "mixed": "mixed", "different": "different", "cant_tell": "unknown",
}  # fmt: skip
FUNCTION_WORDS = {
    "match": "Same kind", "adjacent": "Related", "mixed": "Mixed", "different": "Different", "unknown": "Can't tell",
}  # fmt: skip
# One evidence state -> the words the survey uses for it, for the recruiter's answer and Claude's alike.
STATE_WORDS = {
    "supported": "Shown",
    "partially_supported": "Partly shown",
    "absent": "Not shown: missing from a detailed history",
    "unknown": "Not shown: too little to tell",
    "contradicted": "Says otherwise",
    "not_assessable": "Can't be judged from a resume",
    "adjacent": "Partly shown",
}
ADVANCE = ("yes", "maybe", "no")


def rating_state(rating: str, na_reason: str | None) -> str:
    """The same mapping as `evals.benchmark.labels.rating_to_state` (pinned by a test)."""
    if rating == "NA":
        if na_reason not in ("unknown", "not_assessable"):
            raise ValueError("an N/A answer says unknown or not assessable")
        return na_reason
    return {"5": "supported", "4": "supported", "3": "partially_supported", "2": "absent", "1": "contradicted"}[rating]


# ── The dataset ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Item:
    key: str
    kind: str  # "function" | "competency"
    name: str
    description: str
    level: str | None  # "must_have" | "preferred" | None (the job-type row)


@dataclass(frozen=True)
class Role:
    code: str
    title: str
    function_label: str
    items: tuple[Item, ...]
    rubric: Any = field(repr=False)

    @property
    def competencies(self) -> tuple[Item, ...]:
        return tuple(i for i in self.items if i.kind == "competency")


@dataclass(frozen=True)
class Draft:
    """Claude's draft label for one candidate: function view and resume competencies."""

    function: str
    resume: dict[str, dict[str, Any]]  # key -> {rating, na_reason, evidence, state}
    label: Any = field(repr=False)


@dataclass(frozen=True)
class Dataset:
    roles: dict[str, Role]
    candidates: dict[str, dict[str, Any]]  # id -> {role_code, lines}
    drafts: dict[str, Draft]
    version: str


def _locate() -> tuple[Path, Path, Path] | None:
    """(import root of `evals`, dataset dir, rubric dir), or None when this server has no dataset.

    The API image ships them at /app/benchmark_data (RECRUITER_AI_BENCHMARK_DATA_DIR);
    a checkout reads evals/benchmark directly.
    """
    shipped = os.environ.get("RECRUITER_AI_BENCHMARK_DATA_DIR")
    candidates: list[tuple[Path, Path]] = []
    if shipped:
        candidates.append((Path(shipped).resolve().parent, Path(shipped).resolve()))
    for parent in Path(__file__).resolve().parents:
        candidates.append((parent, parent / "evals" / "benchmark"))
    for root, base in candidates:
        if (
            (base / "rubrics").is_dir()
            and (base / "dataset" / "example" / "labels").is_dir()
            and (root / "evals" / "benchmark" / "labels.py").exists()
        ):
            return root, base / "dataset" / "example", base / "rubrics"
    return None


@lru_cache(maxsize=1)
def load_dataset() -> Dataset | None:
    where = _locate()
    if where is None:
        return None
    root, dataset_dir, rubric_dir = where
    if str(root) not in sys.path:
        sys.path.append(str(root))
    from evals.benchmark.inputs import load_inputs
    from evals.benchmark.labels import CandidateLabel
    from evals.benchmark.rubric import load_rubrics

    rubrics = load_rubrics(rubric_dir)
    roles: dict[str, Role] = {}
    for code, r in rubrics.items():
        comps = sorted(r.competencies, key=lambda c: 0 if c.requirement_level == "must_have" else 1)
        items = (
            Item(FUNCTION_ITEM, "function", f"Job type: {r.function_label}", r.description, None),
            *(Item(c.key, "competency", c.name, c.description, c.requirement_level) for c in comps),
        )
        roles[code] = Role(code, r.title, r.function_label, items, r)
    candidates = {
        cid: {"role_code": c["role_code"], "lines": c["resume_text"].rstrip("\n").split("\n")}
        for cid, c in load_inputs(dataset_dir).items()
    }
    drafts: dict[str, Draft] = {}
    # Claude's drafts only: the survey reveals what Claude wrote, never an adjudicated label.
    for path in sorted((dataset_dir / "labels").glob("*.yaml")):
        for row in yaml.safe_load(path.read_text())["labels"]:
            lab = CandidateLabel.model_validate(row)
            drafts[lab.id] = Draft(
                function=lab.function,
                resume={
                    k: {
                        "rating": str(v.rating),
                        "na_reason": v.na_reason,
                        "evidence": list(v.evidence),
                        "state": v.state,
                    }
                    for k, v in lab.resume.competencies.items()
                },
                label=lab,
            )
    manifest = yaml.safe_load((dataset_dir / "manifest.yaml").read_text())
    return Dataset(roles, candidates, drafts, manifest.get("dataset_version", "unknown"))


def role_candidates(ds: Dataset, role_code: str) -> list[str]:
    return sorted(cid for cid, c in ds.candidates.items() if c["role_code"] == role_code and cid in ds.drafts)


def line_text(line: str) -> str:
    """A clicked resume line as evidence: its words exactly, without the bullet in front."""
    text = line.strip()
    for bullet in ("- ", "* ", "• "):
        if text.startswith(bullet):
            return text[len(bullet) :].strip()
    return text


def evidence_from_lines(ds: Dataset, candidate_id: str, line_numbers: list[int]) -> list[str]:
    lines = ds.candidates[candidate_id]["lines"]
    out: list[str] = []
    for n in line_numbers:
        if not isinstance(n, int) or n < 0 or n >= len(lines) or not line_text(lines[n]):
            raise ValueError("That line isn't part of this resume.")
        text = line_text(lines[n])
        if text not in out:
            out.append(text)
    return out


# ── Answers ────────────────────────────────────────────────────────────────


def answer_state(a: Any) -> str | None:
    """The evidence state of one stored blind answer (or the function view)."""
    if a.source == "function":
        return a.function_view
    if a.source == "resume" and a.rating:
        return rating_state(a.rating, a.na_reason)
    return None


def answer_words(a: Any) -> str | None:
    state = answer_state(a)
    if state is None:
        return None
    return FUNCTION_WORDS[state] if a.source == "function" else STATE_WORDS[state]


def claude_view(ds: Dataset, candidate_id: str, item: str) -> dict[str, Any] | None:
    """Claude's draft for one competency, in the survey's words. Only ever served after the lock."""
    d = ds.drafts[candidate_id].resume.get(item)
    if d is None:
        return None
    return {"state": d["state"], "words": STATE_WORDS[d["state"]], "evidence": d["evidence"]}


def blind_complete(role: Role, answers: dict[str, Any]) -> bool:
    """Every blind item of one candidate (job type and each competency) is stored and locked."""
    return all(answers.get(i.key) is not None and answers[i.key].locked_at is not None for i in role.items)


def candidate_complete(role: Role, answers: dict[str, Any]) -> bool:
    """Blind answers locked, Agree or Disagree given on every revealed one, and the overall question answered."""
    if not blind_complete(role, answers):
        return False
    if any(answers[i.key].verdict is None for i in role.competencies):
        return False
    overall = answers.get(OVERALL_ITEM)
    return overall is not None and overall.advance is not None


def completed_at(role: Role, answers: dict[str, Any]) -> datetime | None:
    """When this reviewer finished the candidate's blind answers (their place in the A/B order)."""
    if not blind_complete(role, answers):
        return None
    return max(answers[i.key].locked_at for i in role.items)


# ── Assignment ─────────────────────────────────────────────────────────────


def assign(
    candidate_ids: list[str], completed: dict[str, int], pending: dict[str, int], n: int = INVITE_SIZE
) -> list[str]:
    """The n candidates with the fewest completed blind reviews; ties by fewest still-open
    assignments (so two invites sent the same day spread too), then by ID."""
    return sorted(candidate_ids, key=lambda c: (completed.get(c, 0), pending.get(c, 0), c))[:n]


# ── Reviewer A and B ───────────────────────────────────────────────────────


def pseudonym(invite_id: Any) -> str:
    """How a reviewer appears in the export and the answer key: never their name or email."""
    return f"Recruiter {str(invite_id).replace('-', '')[:8]}"


def _person(invite: Any) -> str:
    if invite.reviewer_email and not invite.erased_at:
        return hashlib.sha256(invite.reviewer_email.strip().lower().encode()).hexdigest()
    return str(invite.id)


def slots(
    role: Role, reviews: list[tuple[Any, dict[str, dict[str, Any]]]]
) -> dict[str, list[tuple[str, Any, dict[str, Any]]]]:
    """Per candidate, every completed blind review in completion order, as (slot, invite, answers).

    The first two people to complete a candidate are A and B; anyone after
    them, or the same person a second time through another invite, is extra.
    """
    done: dict[str, list[tuple[datetime, Any, dict[str, Any]]]] = defaultdict(list)
    for invite, by_candidate in reviews:
        for cid, answers in by_candidate.items():
            at = completed_at(role, answers)
            if at is not None:
                done[cid].append((at, invite, answers))
    out: dict[str, list[tuple[str, Any, dict[str, Any]]]] = {}
    for cid, rows in done.items():
        seen: set[str] = set()
        placed = []
        for _at, invite, answers in sorted(rows, key=lambda r: (r[0], str(r[1].id))):
            person = _person(invite)
            ab = [s for s, *_ in placed if s != EXTRA_SLOT]
            slot = EXTRA_SLOT if person in seen or len(ab) >= 2 else ("A" if not ab else "B")
            seen.add(person)
            placed.append((slot, invite, answers))
        out[cid] = placed
    return out


# ── Export ─────────────────────────────────────────────────────────────────


def export_rows(role: Role, reviews: list[tuple[Any, dict[str, dict[str, Any]]]]) -> list[dict[str, str]]:
    """The blind answers in the `ground_truth` sheet shape: one row per candidate x source x
    competency x reviewer. Agree, Disagree and their reasons are notes for the adjudicator; they
    never change a rating."""
    rows: list[dict[str, str]] = []
    for cid, placed in sorted(slots(role, reviews).items()):
        for slot, invite, answers in placed:
            who = pseudonym(invite.id)
            for item in role.items:
                a = answers[item.key]
                base = {
                    "candidate_id": cid, "role_code": role.code, "reviewer": who, "slot": slot,
                    "competency_key": item.key, "rating": "", "na_reason": "", "function_view": "",
                    "evidence_refs": "", "note": "",
                }  # fmt: skip
                if item.kind == "function":
                    rows.append(base | {"source": "function", "competency_name": f"Function: {role.function_label}",
                                        "function_view": a.function_view})  # fmt: skip
                    continue
                note = ""
                if a.verdict:
                    note = f"After the blind answer: {'agreed' if a.verdict == 'agree' else 'disagreed'} with the draft"
                    note += f": {a.reason}" if a.reason else ""
                rows.append(base | {
                    "source": "resume", "competency_name": item.name, "rating": a.rating,
                    "na_reason": a.na_reason or "", "evidence_refs": " | ".join(a.evidence_refs or []), "note": note,
                })  # fmt: skip
    return rows


def export_csv(role: Role, reviews: list[tuple[Any, dict[str, dict[str, Any]]]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=SHEET_COLUMNS)
    writer.writeheader()
    writer.writerows(export_rows(role, reviews))
    return buf.getvalue()


# ── Results ────────────────────────────────────────────────────────────────


def results(ds: Dataset, role: Role, reviews: list[tuple[Any, dict[str, dict[str, Any]]]]) -> dict[str, Any]:
    """What staff read per role. Counts follow D78: under 5 reads "fewer than 5"."""
    from evals.benchmark.labels import expected_outcome

    ids = role_candidates(ds, role.code)
    placed = slots(role, reviews)
    coverage = {"none": 0, "one": 0, "two_or_more": 0}
    for cid in ids:
        n = len({_person(inv) for _s, inv, _a in placed.get(cid, [])})
        coverage["none" if n == 0 else "one" if n == 1 else "two_or_more"] += 1

    # Recruiter against recruiter: Reviewer A against Reviewer B, item by item, state against state.
    rr_agree = rr_total = 0
    for _cid, rows in placed.items():
        ab = {s: a for s, _i, a in rows if s != EXTRA_SLOT}
        if set(ab) != {"A", "B"}:
            continue
        for item in role.items:
            rr_total += 1
            rr_agree += answer_state(ab["A"][item.key]) == answer_state(ab["B"][item.key])

    # Recruiter against Claude: every locked competency answer, blind state against the draft's state.
    rc_agree = rc_total = said_agree = said_total = 0
    disagreements: list[dict[str, Any]] = []
    advance: dict[str, dict[str, int]] = defaultdict(lambda: {"yes": 0, "maybe": 0, "no": 0})
    for invite, by_candidate in reviews:
        for cid, answers in by_candidate.items():
            for item in role.competencies:
                a = answers.get(item.key)
                if a is None or a.locked_at is None:
                    continue
                claude = claude_view(ds, cid, item.key)
                if claude is None:
                    continue
                mine = answer_state(a)
                rc_total += 1
                rc_agree += mine == claude["state"]
                if a.verdict:
                    said_total += 1
                    said_agree += a.verdict == "agree"
                if a.verdict == "disagree" or mine != claude["state"]:
                    disagreements.append({
                        "candidate_id": cid, "item": item.key, "item_name": item.name,
                        "reviewer": pseudonym(invite.id), "claude": claude["words"],
                        "claude_evidence": claude["evidence"], "recruiter": STATE_WORDS[mine],
                        "recruiter_evidence": list(a.evidence_refs or []), "said": a.verdict, "reason": a.reason,
                    })  # fmt: skip
            overall = answers.get(OVERALL_ITEM)
            if overall is not None and overall.advance:
                advance[cid][overall.advance] += 1

    implied = {}
    for cid in ids:
        lab = ds.drafts[cid].label
        implied[cid] = expected_outcome(lab.states("resume"), lab.function, role.rubric.competencies)
    by_outcome: dict[str, dict[str, int]] = defaultdict(lambda: {"yes": 0, "maybe": 0, "no": 0})
    for cid, counts in advance.items():
        for k, v in counts.items():
            by_outcome[implied[cid]][k] += v
    reviewers = [
        {"reviewer": pseudonym(inv.id), "years": inv.reviewer_years, "role_types": inv.reviewer_role_types or []}
        for inv, by_candidate in reviews
        if any(completed_at(role, a) for a in by_candidate.values())
    ]
    return {
        "role_code": role.code,
        "title": role.title,
        "candidates": len(ids),
        "min_cell": 5,
        "coverage": {k: count_cell(v) for k, v in coverage.items()},
        "recruiter_vs_recruiter": share_cell(rr_agree, rr_total),
        "recruiter_vs_claude": share_cell(rc_agree, rc_total),
        "said_agree_after_reveal": share_cell(said_agree, said_total),
        "disagreements": sorted(disagreements, key=lambda d: (d["candidate_id"], d["item"], d["reviewer"])),
        "would_advance": {
            outcome: {k: count_cell(v) for k, v in by_outcome[outcome].items()}
            for outcome in ("advance", "investigate", "not_relevant")
            if outcome in by_outcome
        },
        "reviewers": reviewers,
        "note": "Agreement with Claude's draft verifies nothing. A label becomes human-verified only when two "
        "recruiters' blind answers agree, or an adjudicator settles them, through ground_truth finalize.",
    }
