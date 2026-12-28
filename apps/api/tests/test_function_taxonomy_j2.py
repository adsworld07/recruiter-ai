"""J2 (G-02): the approved function taxonomy.

Binding: a function difference alone is never INELIGIBLE (D4) and never
triggers a screening question (D11). Must-have logic is unchanged (D15).
"""

from itertools import product
from uuid import uuid4

import pytest

from recruiter_ai.agents.investigation import InvestigationAgent
from recruiter_ai.agents.shortlisting import ShortlistingAgent
from recruiter_ai.domain.enums import (
    CandidateFunctionMatch,
    DecisionType,
    EligibilityStatus,
    EvidenceState,
    RequirementImportance,
    RequirementType,
)
from recruiter_ai.domain.models.evidence import RequirementJudgment
from recruiter_ai.domain.models.hiring import Requirement
from recruiter_ai.intelligence import function_taxonomy as tx
from recruiter_ai.intelligence.eligibility import determine_eligibility, evaluate_function_match
from recruiter_ai.intelligence.screening import determine_screening_sufficiency


def _must(name="Python", type_=RequirementType.SKILL):
    return Requirement(id=uuid4(), name=name, importance=RequirementImportance.MUST_HAVE.value, type=type_.value)


def _judged(req, state):
    return RequirementJudgment(requirement_id=req.id, state=state.value)


def test_closed_list_has_the_17_approved_functions():
    assert len(tx.FUNCTIONS) == 17 and len(set(tx.FUNCTIONS)) == 17


def test_adjacency_is_symmetric_and_irreflexive():
    for pair in tx.ADJACENT:
        assert len(pair) == 2
        a, b = tuple(pair)
        assert tx.relationship(a, b) == tx.relationship(b, a) == tx.Relationship.ADJACENT


@pytest.mark.parametrize("target,candidate", list(product(tx.FUNCTIONS, tx.FUNCTIONS)))
def test_no_function_pair_is_ineligible_on_function_alone(target, candidate):
    """Every MATCH / ADJACENT / DIFFERENT pair: function alone never yields INELIGIBLE."""
    req = _must()
    f_match, _ = evaluate_function_match(target, candidate, target_confidence="known")
    rel = tx.relationship(target, candidate)
    expected = {
        tx.Relationship.MATCH: CandidateFunctionMatch.KNOWN_MATCH,
        tx.Relationship.ADJACENT: CandidateFunctionMatch.UNCERTAIN,
        tx.Relationship.DIFFERENT: CandidateFunctionMatch.KNOWN_MISMATCH,
    }[rel]
    assert f_match == expected

    eligibility = determine_eligibility([_judged(req, EvidenceState.SUPPORTED)], [req], f_match)
    assert eligibility.status != EligibilityStatus.INELIGIBLE
    if rel == tx.Relationship.MATCH:
        assert eligibility.status == EligibilityStatus.ELIGIBLE
    else:
        assert eligibility.status == EligibilityStatus.PENDING and eligibility.function_only
        decision, lane = ShortlistingAgent(None).resolve_lane(eligibility, DecisionType.NOT_RELEVANT.value)
        assert (decision, lane) == (DecisionType.RECRUITER_REVIEW.value, "4")


def test_must_have_contradiction_is_still_ineligible_with_any_function():
    req = _must()
    for f_match in CandidateFunctionMatch:
        result = determine_eligibility([_judged(req, EvidenceState.CONTRADICTED)], [req], f_match)
        assert result.status == EligibilityStatus.INELIGIBLE


def test_function_must_have_judged_absent_is_still_ineligible():
    # D15: requirement-level logic unchanged.
    req = _must("Software Engineering", RequirementType.FUNCTION)
    result = determine_eligibility([_judged(req, EvidenceState.ABSENT)], [req], CandidateFunctionMatch.KNOWN_MATCH)
    assert result.status == EligibilityStatus.INELIGIBLE


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Software Engineering Manager", tx.ENG_MGMT),
        ("Senior Engineering Manager, Payments", tx.ENG_MGMT),
        ("VP of Engineering", tx.ENG_MGMT),
        ("Machine Learning Engineer", tx.DATA_SCIENCE),
        ("Senior Data Scientist", tx.DATA_SCIENCE),
        ("Analytics Engineer", tx.DATA_ENG),
        ("Data Engineer II", tx.DATA_ENG),
        ("BI Analyst", tx.ANALYTICS),
        ("Software Engineer in Test", tx.QA),
        ("SDET", tx.QA),
        ("Application Security Engineer", tx.SECURITY),
        ("Site Reliability Engineer", tx.INFRA),
        ("Linux Systems Engineer", tx.INFRA),
        ("Systems Engineer", None),  # no software qualifier -> UNKNOWN
        ("Full-stack Developer", tx.SOFTWARE),
        ("Product Marketing Manager", tx.MARKETING),
        ("Product Designer", tx.PRODUCT_DESIGN),
        ("Graphic Designer", tx.VISUAL_DESIGN),
        ("Customer Success Manager", tx.CUSTOMER),
        ("Account Executive", tx.SALES),
        ("Chief of Staff", tx.OPERATIONS),
        ("Talent Acquisition Partner", tx.PEOPLE),
        ("FP&A Analyst", tx.FINANCE),
        ("Ninja", None),
    ],
)
def test_title_rules_most_specific_first(title, expected):
    assert tx.classify_title(title) == expected


@pytest.mark.parametrize(
    "label,expected",
    [
        ("Data Science", tx.DATA_SCIENCE),
        ("Data & Analytics", None),  # ambiguous legacy label -> UNKNOWN
        ("Design", tx.PRODUCT_DESIGN),
        ("Human Resources", tx.PEOPLE),
        ("DevOps", tx.INFRA),
        ("software engineering", tx.SOFTWARE),
        ("UNKNOWN", None),
        (None, None),
    ],
)
def test_stored_labels_map_when_read(label, expected):
    assert tx.canonical_function(label) == expected


def test_the_same_function_under_another_title_matches():
    # "Data Science" role, data scientist candidate.
    m, _ = evaluate_function_match("Data Science", tx.classify_title("Senior Data Scientist"))
    assert m == CandidateFunctionMatch.KNOWN_MATCH
    # Engineering Management role, "Software Engineering Manager" title.
    m, _ = evaluate_function_match("Engineering Management", tx.classify_title("Software Engineering Manager"))
    assert m == CandidateFunctionMatch.KNOWN_MATCH


def test_career_changer_is_uncertain_not_first_title():
    cand = tx.candidate_function_from_titles(["Account Executive", "Software Engineer"])
    assert cand.mixed and cand.function is None
    m, _ = evaluate_function_match("Software Engineering", cand.function, candidate_mixed=cand.mixed)
    assert m == CandidateFunctionMatch.UNCERTAIN

    same = tx.candidate_function_from_titles(["Backend Engineer", "Senior Software Engineer"])
    assert not same.mixed and same.function == tx.SOFTWARE


def test_role_function_uncertain_is_uncertain():
    m, _ = evaluate_function_match("Software Engineering", "Software Engineering", target_confidence="uncertain")
    assert m == CandidateFunctionMatch.UNCERTAIN


def test_planner_never_targets_function_alone():
    """D11: a function-only gap creates no screening gap at all."""
    req = _must()
    agent = InvestigationAgent(llm=None)
    for f_match in (CandidateFunctionMatch.UNKNOWN, CandidateFunctionMatch.UNCERTAIN, CandidateFunctionMatch.KNOWN_MISMATCH):
        gaps = agent.detect_evidence_gaps([req], [_judged(req, EvidenceState.SUPPORTED)], f_match, {"function_match": f_match.value})
        assert gaps == []
    # A real must-have gap is still investigated (and only that).
    gaps = agent.detect_evidence_gaps([req], [_judged(req, EvidenceState.UNKNOWN)], CandidateFunctionMatch.UNKNOWN)
    assert [g.requirement_id for g in gaps] == [req.id]


def test_function_never_keeps_screening_open():
    req = _must()
    stop, _ = determine_screening_sufficiency([req], [_judged(req, EvidenceState.SUPPORTED)], CandidateFunctionMatch.UNKNOWN)
    assert stop is True


@pytest.mark.parametrize("unclear", [EvidenceState.UNKNOWN, EvidenceState.PARTIALLY_SUPPORTED, EvidenceState.ADJACENT])
@pytest.mark.parametrize("proposed", [DecisionType.NEEDS_INVESTIGATION.value, DecisionType.PROMISING.value])
def test_a_different_function_goes_to_recruiter_review_even_with_unclear_must_haves(unclear, proposed):
    """D18: function-differs candidates are in lane 4. Found live: a content
    marketer with no Python evidence went to "needs a question answered", and a
    Python screening question was queued for approval."""
    req = _must()
    eligibility = determine_eligibility([_judged(req, unclear)], [req], CandidateFunctionMatch.KNOWN_MISMATCH)
    assert eligibility.status == EligibilityStatus.PENDING and eligibility.function_differs
    assert ShortlistingAgent(None).resolve_lane(eligibility, proposed) == (DecisionType.RECRUITER_REVIEW.value, "4")


def test_an_unknown_function_with_a_gap_can_still_be_investigated():
    """A question can settle an unclear must-have when the background is merely unknown."""
    req = _must()
    eligibility = determine_eligibility([_judged(req, EvidenceState.UNKNOWN)], [req], CandidateFunctionMatch.UNKNOWN)
    decision, lane = ShortlistingAgent(None).resolve_lane(eligibility, DecisionType.NEEDS_INVESTIGATION.value)
    assert (decision, lane) == (DecisionType.NEEDS_INVESTIGATION.value, "2")


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Senior Python Developer", tx.SOFTWARE),
        ("Java Developer", tx.SOFTWARE),
        ("React Native Developer", tx.SOFTWARE),
        (".NET Developer", tx.SOFTWARE),
        ("SDE II", tx.SOFTWARE),
        ("Member of Technical Staff", tx.SOFTWARE),
        # More specific rules still win.
        ("ETL Developer", tx.DATA_ENG),
        ("Business Development Manager", tx.SALES),
        ("Python Data Engineer", tx.DATA_ENG),
    ],
)
def test_language_named_developer_titles_are_software_engineering(title, expected):
    """D22: found live, "Senior Python Developer" read as function unknown."""
    assert tx.classify_title(title) == expected
