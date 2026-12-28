"""Benchmark rubrics: schema and validator (D61).

A rubric describes one role for the benchmark. Each competency has a name, a
description, an importance (descriptive only), `must_have` or `preferred`,
the evidence required, interview validation questions, rating criteria for 1
to 5, and missing-information handling.

There are no weights and no total: a key named weight, score, points, total
or percent anywhere in a rubric is refused. Eligibility and lanes are the
product's own (`intelligence/eligibility.py`, `agents/shortlisting.py`); a
rubric only says which competencies exist and how a human reviewer rates
them.

Only name, description, importance and type reach the pipeline (as confirmed
recruiter requirements, as Twin Lab does). Rating criteria, evidence required,
interview questions and missing-information handling are for reviewers and
never reach a model.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

REPO_ROOT = Path(__file__).resolve().parents[2]
RUBRIC_DIR = Path(__file__).resolve().parent / "rubrics"
API_SRC = REPO_ROOT / "apps" / "api" / "src"
if str(API_SRC) not in sys.path:
    sys.path.insert(0, str(API_SRC))

SCHEMA_VERSION = "rubric-v1"
FORBIDDEN_KEYS = frozenset(
    {"weight", "weights", "score", "scores", "points", "total", "totals", "percent", "percentage"}
)
FAMILIES = ("engineering", "product_design", "marketing_growth", "sales_business", "startup")
RATING_KEYS = ("1", "2", "3", "4", "5")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TaxonomyFit(_Strict):
    status: Literal["fits", "partial", "none"]
    note: str = Field(min_length=10)


class MissingInformation(_Strict):
    # Silence is never absence (EVIDENCE_MODEL.md): a resume that says nothing
    # about a competency is unknown or not assessable, never absent.
    resume_silent: Literal["unknown", "not_assessable"]
    handling: str = Field(min_length=5)


class Competency(_Strict):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    name: str = Field(min_length=3, max_length=80)
    description: str = Field(min_length=10)
    requirement_level: Literal["must_have", "preferred"]
    importance: Literal["critical", "high", "medium"]
    type: Literal["skill", "experience", "function", "constraint", "quality", "other"]
    # Why this must-have is mandatory. Only with a reason can an ABSENT
    # must-have count as a failure in the labels (rule 3); without one, absent
    # is read as unknown.
    mandatory_reason: str | None = None
    evidence_required: str = Field(min_length=5)
    interview_questions: list[str] = Field(min_length=1)
    rating_criteria: dict[str, str]
    missing_information: MissingInformation

    @field_validator("rating_criteria")
    @classmethod
    def _five_levels(cls, value: dict[str, str]) -> dict[str, str]:
        if tuple(sorted(value)) != RATING_KEYS:
            raise ValueError("rating_criteria must describe exactly the levels 1, 2, 3, 4 and 5")
        if any(len(v.strip()) < 3 for v in value.values()):
            raise ValueError("every rating level needs a description")
        return value

    @model_validator(mode="after")
    def _reason_only_for_must_haves(self) -> Competency:
        if self.mandatory_reason is not None and self.requirement_level != "must_have":
            raise ValueError(f"{self.key}: mandatory_reason is only for must-haves")
        return self

    @property
    def absence_is_failure(self) -> bool:
        return self.requirement_level == "must_have" and bool((self.mandatory_reason or "").strip())


class Rubric(_Strict):
    schema_version: Literal["rubric-v1"]
    synthetic: Literal[True]
    role_code: str = Field(pattern=r"^[A-Z]{2}$")
    role_key: str = Field(pattern=r"^[a-z][a-z_]+$")
    title: str
    family: Literal["engineering", "product_design", "marketing_growth", "sales_business", "startup"]
    function_label: str
    taxonomy_fit: TaxonomyFit
    description: str = Field(min_length=20)
    competencies: list[Competency] = Field(min_length=2)

    @model_validator(mode="after")
    def _shape(self) -> Rubric:
        keys = [c.key for c in self.competencies]
        if len(set(keys)) != len(keys):
            raise ValueError("competency keys must be unique")
        names = [c.name.lower() for c in self.competencies]
        if len(set(names)) != len(names):
            raise ValueError("competency names must be unique")
        if not any(c.requirement_level == "must_have" for c in self.competencies):
            # The product's gate cannot recommend anyone without a must-have.
            raise ValueError("a rubric needs at least one must_have competency")
        return self

    def competency(self, key: str) -> Competency:
        return next(c for c in self.competencies if c.key == key)

    @property
    def must_haves(self) -> list[Competency]:
        return [c for c in self.competencies if c.requirement_level == "must_have"]

    def pipeline_requirements(self) -> list[dict[str, Any]]:
        """What the pipeline is given: the role's requirements, nothing a reviewer uses."""
        return [
            {
                "key": c.key,
                "name": c.name,
                "description": c.description,
                "importance": c.requirement_level,
                "type": c.type,
            }
            for c in self.competencies
        ]


def _forbidden_keys(node: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if str(k).lower() in FORBIDDEN_KEYS:
                found.append(f"{path}{k}")
            found += _forbidden_keys(v, f"{path}{k}.")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            found += _forbidden_keys(v, f"{path}{i}.")
    return found


def taxonomy_check(rubric: Rubric) -> list[str]:
    """Problems with how the role maps onto the product's function taxonomy."""
    from recruiter_ai.intelligence.function_taxonomy import canonical_function, classify_title

    problems: list[str] = []
    canonical = canonical_function(rubric.function_label)
    if canonical is None or canonical != rubric.function_label:
        problems.append(f"function_label {rubric.function_label!r} is not one of the 17 taxonomy functions")
    title_function = classify_title(rubric.title)
    if rubric.taxonomy_fit.status == "fits" and title_function != rubric.function_label:
        problems.append(
            f"taxonomy_fit says fits, but the title {rubric.title!r} maps to {title_function!r}, "
            f"not {rubric.function_label!r}"
        )
    if rubric.taxonomy_fit.status != "fits" and title_function == rubric.function_label:
        problems.append(f"taxonomy_fit says {rubric.taxonomy_fit.status}, but the title maps cleanly")
    return problems


def validate_document(data: Any, *, file_stem: str | None = None) -> Rubric:
    if not isinstance(data, dict):
        raise ValueError("a rubric is a mapping")
    bad = _forbidden_keys(data)
    if bad:
        raise ValueError(f"rubrics carry no weights, scores or totals (D61); found {bad}")
    rubric = Rubric.model_validate(data)
    if file_stem is not None and rubric.role_key != file_stem:
        raise ValueError(f"role_key {rubric.role_key!r} must match the file name {file_stem!r}")
    problems = taxonomy_check(rubric)
    if problems:
        raise ValueError("; ".join(problems))
    return rubric


def load_rubric(path: Path) -> Rubric:
    return validate_document(yaml.safe_load(path.read_text()), file_stem=path.stem)


def load_rubrics(directory: Path = RUBRIC_DIR) -> dict[str, Rubric]:
    rubrics: dict[str, Rubric] = {}
    codes: set[str] = set()
    for path in sorted(directory.glob("*.yaml")):
        rubric = load_rubric(path)
        if rubric.role_code in codes:
            raise ValueError(f"duplicate role_code {rubric.role_code}")
        codes.add(rubric.role_code)
        rubrics[rubric.role_code] = rubric
    return rubrics


def main() -> None:
    rubrics = load_rubrics()
    for code, r in rubrics.items():
        must = sum(1 for c in r.competencies if c.requirement_level == "must_have")
        print(
            f"{code}  {r.title:<36} {r.family:<17} {r.function_label:<32} fit={r.taxonomy_fit.status:<8} "
            f"must_have={must} preferred={len(r.competencies) - must}"
        )
    print(f"{len(rubrics)} rubrics valid")


if __name__ == "__main__":
    main()
