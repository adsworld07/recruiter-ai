"""Ground-truth labels: the reviewer scale, its mapping to evidence states, and
the outcome a label implies.

Rules (D62, D63, D71 and the benchmark brief):
- A reviewer rates each competency 1 to 5, or N/A with a reason. Ratings are
  never averaged; each maps to one of the product's evidence states through
  `rating_to_state`, the only place the scale is interpreted.
- Unknown is never a rejection. An absent must-have counts as a failure only
  where the rubric says why it is mandatory, and only for the requirement
  types the decision model fails on absence (skill, function).
- The outcome implied by a label is derived by `expected_outcome`, written
  from `docs/DECISION_MODEL.md` and D4 (a function difference alone never
  rules anyone out). It is an independent reading of the documents, not a call
  into the product's eligibility code, so the product can be measured against
  it.

This module is imported by the runner only after every candidate has been
judged (see run.py); labels never reach model input.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Rating = Literal[1, 2, 3, 4, 5, "NA"]
NaReason = Literal["unknown", "not_assessable"]
State = Literal["supported", "partially_supported", "adjacent", "unknown", "absent", "contradicted", "not_assessable"]
Outcome = Literal["advance", "investigate", "not_relevant"]
FunctionView = Literal["match", "adjacent", "mixed", "different", "unknown"]

# The decision model fails an absent must-have only for these types.
ABSENCE_FAILS_TYPES = ("skill", "function")

# What the product may say for a label state and still agree with it. A
# reviewer may narrow or widen this per competency with `accepted_states`.
DEFAULT_ACCEPTED: dict[str, tuple[str, ...]] = {
    "supported": ("supported",),
    "partially_supported": ("partially_supported", "adjacent"),
    "adjacent": ("adjacent", "partially_supported"),
    "absent": ("absent",),
    "contradicted": ("contradicted",),
    "unknown": ("unknown", "not_assessable"),
    "not_assessable": ("not_assessable", "unknown"),
}


def rating_to_state(rating: Rating | int | str, na_reason: str | None = None) -> State:
    """The one mapping from the reviewer scale to an evidence state (D62).

    5, 4 -> supported; 3 -> partially_supported; 2 -> absent; 1 -> contradicted;
    N/A -> unknown or not_assessable, as the reviewer says. Anything else is refused.
    """
    if isinstance(rating, str) and rating.upper() in ("NA", "N/A"):
        if na_reason not in ("unknown", "not_assessable"):
            raise ValueError("an N/A rating needs na_reason: unknown or not_assessable")
        return na_reason  # type: ignore[return-value]
    if isinstance(rating, bool) or not isinstance(rating, int) and not (isinstance(rating, str) and rating.isdigit()):
        raise ValueError(f"a rating is 1 to 5 or N/A, not {rating!r}")
    value = int(rating)
    if value in (4, 5):
        return "supported"
    if value == 3:
        return "partially_supported"
    if value == 2:
        return "absent"
    if value == 1:
        return "contradicted"
    raise ValueError(f"a rating is 1 to 5 or N/A, not {rating!r}")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CompetencyRating(_Strict):
    rating: Rating
    na_reason: NaReason | None = None
    # Exact words in the source (resume text or a transcript turn) that the
    # rating rests on. Empty only for N/A.
    evidence: list[str] = Field(default_factory=list)
    accepted_states: list[State] | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> CompetencyRating:
        rating_to_state(self.rating, self.na_reason)
        if self.rating != "NA" and not self.evidence:
            raise ValueError("a rating needs at least one evidence reference")
        return self

    @property
    def state(self) -> State:
        return rating_to_state(self.rating, self.na_reason)

    @property
    def accepted(self) -> tuple[str, ...]:
        return tuple(self.accepted_states) if self.accepted_states else DEFAULT_ACCEPTED[self.state]


class SourceLabels(_Strict):
    competencies: dict[str, CompetencyRating]


class CandidateLabel(_Strict):
    id: str
    role_code: str
    scenario: str
    synthetic: Literal[True] = True
    labels_status: Literal["draft", "reviewed", "adjudicated"] = "draft"
    # Per-source verification: the function row and every resume competency
    # agreed by two human reviewers (or adjudicated), while the interview is
    # still a draft. A whole-candidate adjudication implies it. Interview
    # labels have no status of their own: they count as adjudicated only when
    # the whole label is (resume-plus-interview mode reads both sources).
    resume_status: Literal["draft", "adjudicated"] = "draft"
    draft_author: str | None = None
    reviewer_a: str | None = None
    reviewer_b: str | None = None
    pair_of: str | None = None
    function: FunctionView
    resume: SourceLabels
    interview: SourceLabels
    transcript_kind: Literal["strong", "weak", "contradictory"]
    notes: str = ""

    @model_validator(mode="after")
    def _draft_is_not_a_reviewer(self) -> CandidateLabel:
        # D63: a draft is never Reviewer A or B, and an adjudicated label names both.
        if self.draft_author and self.draft_author in (self.reviewer_a, self.reviewer_b):
            raise ValueError("the draft author cannot be Reviewer A or B")
        if self.labels_status == "adjudicated":
            self.resume_status = "adjudicated"
        if self.resume_status == "adjudicated" and not (self.reviewer_a and self.reviewer_b):
            raise ValueError("an adjudicated label names Reviewer A and Reviewer B")
        return self

    def status_for(self, mode: str) -> str:
        """What a metric in this mode was measured against for this candidate (D63).

        Resume mode reads the function and the resume labels, so a candidate
        verified on those is "adjudicated" there. Resume-plus-interview mode
        also reads the interview labels, so it says "adjudicated" only when the
        whole label is.
        """
        if self.labels_status == "adjudicated":
            return "adjudicated"
        if mode == "resume" and self.resume_status == "adjudicated":
            return "adjudicated"
        return self.labels_status

    def combined(self) -> dict[str, CompetencyRating]:
        """Resume plus interview: an interview rating, where there is one, replaces the resume's."""
        out = dict(self.resume.competencies)
        for key, rating in self.interview.competencies.items():
            if rating.rating != "NA":
                out[key] = rating
        return out

    def states(self, mode: str) -> dict[str, CompetencyRating]:
        return self.combined() if mode == "resume_interview" else dict(self.resume.competencies)


def expected_outcome(
    ratings: dict[str, CompetencyRating],
    function: FunctionView,
    competencies: list[Any],
) -> Outcome:
    """The outcome a label implies, from DECISION_MODEL.md and D4.

    `competencies` are rubric competencies (key, requirement_level, type,
    absence_is_failure).
    """
    must = [c for c in competencies if c.requirement_level == "must_have"]
    for c in must:
        r = ratings.get(c.key)
        state = r.state if r else "unknown"
        if state == "contradicted":
            return "not_relevant"
        if state == "absent" and c.absence_is_failure and c.type in ABSENCE_FAILS_TYPES:
            return "not_relevant"
    supported = all((ratings.get(c.key) is not None and ratings[c.key].state == "supported") for c in must)
    if supported and function == "match":
        return "advance"
    # Unknown, partial, adjacent, an absent experience, or any function short of
    # a match: pending, never a rejection (D4, D15).
    return "investigate"


def never_ineligible(label: CandidateLabel, mode: str, competencies: list[Any]) -> bool:
    return expected_outcome(label.states(mode), label.function, competencies) != "not_relevant"


def load_labels(dataset_dir: Path) -> dict[str, CandidateLabel]:
    labels: dict[str, CandidateLabel] = {}
    for path in sorted((dataset_dir / "labels").glob("*.yaml")):
        for row in yaml.safe_load(path.read_text())["labels"]:
            label = CandidateLabel.model_validate(row)
            if label.id in labels:
                raise ValueError(f"duplicate label {label.id}")
            labels[label.id] = label
    # Human-adjudicated labels (ground_truth.final_labels) replace drafts, one candidate at a time:
    # whole (resume and interview) or resume only (interview still the draft).
    for path in sorted((dataset_dir / "reviewed").glob("*.yaml")):
        for row in yaml.safe_load(path.read_text()).get("labels") or []:
            label = CandidateLabel.model_validate(row)
            if label.resume_status != "adjudicated" or label.id not in labels:
                raise ValueError(f"{path.name}: {label.id} is not an adjudicated label of this dataset")
            labels[label.id] = label
    return labels
