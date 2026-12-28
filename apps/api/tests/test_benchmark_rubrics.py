"""Hire Benchmark Lab, the example rubrics are valid, carry no weights or
totals (D61), and say honestly how each role maps onto the function taxonomy."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.benchmark.rubric import RUBRIC_DIR, load_rubrics, validate_document  # noqa: E402

ROLES = {"engineering": {"BE"}, "product_design": {"PM"}}


def _doc(name: str = "backend_engineer") -> dict:
    return yaml.safe_load((RUBRIC_DIR / f"{name}.yaml").read_text())


def test_the_example_rubrics_load() -> None:
    rubrics = load_rubrics()
    assert len(rubrics) == 2
    by_family: dict[str, set[str]] = {}
    for code, r in rubrics.items():
        by_family.setdefault(r.family, set()).add(code)
        assert r.synthetic is True
        assert r.must_haves, code
    assert by_family == ROLES


@pytest.mark.parametrize("key", ["weight", "score", "points", "total", "Weight", "percent"])
def test_a_weight_or_total_anywhere_is_refused(key) -> None:
    doc = _doc()
    doc["competencies"][0][key] = 40
    with pytest.raises(ValueError, match="no weights"):
        validate_document(doc, file_stem="backend_engineer")
    doc = _doc()
    doc[key] = 100
    with pytest.raises(ValueError, match="no weights"):
        validate_document(doc)


def test_every_competency_has_what_a_reviewer_needs() -> None:
    for r in load_rubrics().values():
        for c in r.competencies:
            assert c.evidence_required and c.interview_questions and c.missing_information.handling
            assert sorted(c.rating_criteria) == ["1", "2", "3", "4", "5"]
            # Silence is never absence.
            assert c.missing_information.resume_silent in ("unknown", "not_assessable")


def test_rating_levels_must_be_exactly_one_to_five() -> None:
    doc = _doc()
    doc["competencies"][0]["rating_criteria"].pop("3")
    with pytest.raises(ValueError):
        validate_document(doc)
    doc = _doc()
    doc["competencies"][0]["rating_criteria"]["6"] = "extra"
    with pytest.raises(ValueError):
        validate_document(doc)


def test_silence_cannot_be_declared_absence() -> None:
    doc = _doc()
    doc["competencies"][0]["missing_information"]["resume_silent"] = "absent"
    with pytest.raises(ValueError):
        validate_document(doc)


def test_an_absent_must_have_fails_only_with_a_reason() -> None:
    # The example states a reason for two of its three must-haves.
    assert [c.absence_is_failure for c in load_rubrics()["BE"].must_haves] == [True, True, False]
    doc = _doc()
    doc["competencies"][0].pop("mandatory_reason")
    rubric = validate_document(doc)
    assert rubric.competencies[0].absence_is_failure is False
    doc = _doc()
    doc["competencies"][3]["mandatory_reason"] = "preferred items are never mandatory"
    with pytest.raises(ValueError, match="only for must-haves"):
        validate_document(doc)


def test_taxonomy_fit_is_checked_against_the_product_taxonomy() -> None:
    assert {r.taxonomy_fit.status for r in load_rubrics().values()} == {"fits"}
    doc = _doc()
    doc["title"] = "Startup Generalist"  # a title the taxonomy has no function for
    with pytest.raises(ValueError, match="maps to None"):
        validate_document(doc)
    doc = _doc()
    doc["function_label"] = "Backend Wizardry"
    with pytest.raises(ValueError, match="not one of the 17"):
        validate_document(doc)


def test_only_requirement_fields_reach_the_pipeline() -> None:
    for r in load_rubrics().values():
        for req in r.pipeline_requirements():
            assert set(req) == {"key", "name", "description", "importance", "type"}


def test_unknown_fields_are_refused() -> None:
    doc = copy.deepcopy(_doc())
    doc["competencies"][0]["secret_gold"] = "advance"
    with pytest.raises(ValueError):
        validate_document(doc)
