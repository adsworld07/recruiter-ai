"""Regression tests for TWYN-AUD-01: Function-matching semantics and eligibility calibration.

Validates:
1. Supported positive function match -> KNOWN_MATCH and ELIGIBLE when must-haves met.
2. Missing or None function relevance -> UNKNOWN, candidate is NOT disqualified automatically (PENDING/NEEDS_INVESTIGATION).
3. Empty/absent values produce UNKNOWN and do not become negative judgments.
4. Genuine evidence-supported function mismatch -> KNOWN_MISMATCH, PENDING and recruiter review
   (Lane 4). J2/D4 (2026-12-04): a function mismatch alone is never INELIGIBLE.
5. Genuine mandatory requirement failure (contradicted/absent) -> INELIGIBLE (requirement policy intact).
6. Function normalizer safely covers common domains and returns None for unknown strings without failing.
"""

from uuid import uuid4
import pytest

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
from recruiter_ai.intelligence.eligibility import (
    determine_eligibility,
    evaluate_function_match,
)
from recruiter_ai.intelligence.verifier import normalize_function
from recruiter_ai.agents.shortlisting import ShortlistingAgent


class DummyLLM:
    pass


def test_positive_function_match_eligible():
    """Scenario A: Supported positive function match is classified KNOWN_MATCH and ELIGIBLE."""
    f_match, reason = evaluate_function_match("Software Engineering", "Software Engineering")
    assert f_match == CandidateFunctionMatch.KNOWN_MATCH
    assert "matches" in reason.lower()

    # Case-insensitive match
    f_match_ci, _ = evaluate_function_match("marketing", "Marketing")
    assert f_match_ci == CandidateFunctionMatch.KNOWN_MATCH

    req_must = Requirement(
        id=uuid4(),
        name="Performance Marketing",
        importance=RequirementImportance.MUST_HAVE.value,
        type=RequirementType.SKILL.value,
    )
    judgments = [
        RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.SUPPORTED.value)
    ]

    eligibility = determine_eligibility(judgments, [req_must], f_match)
    assert eligibility.status == EligibilityStatus.ELIGIBLE
    assert "meets all assessed must-have requirements" in eligibility.reason.lower()


def test_missing_or_none_function_relevance_produces_unknown_not_ineligible():
    """Scenario B: Missing or None function relevance evidence produces UNKNOWN and does NOT trigger ineligibility."""
    # Target function exists, but candidate function relevance is None (e.g. unmapped title or missing evidence)
    f_match_none, reason_none = evaluate_function_match("Marketing", None)
    assert f_match_none == CandidateFunctionMatch.UNKNOWN
    assert "unknown" in reason_none.lower() or "not established" in reason_none.lower()

    # Empty string candidate function
    f_match_empty, _ = evaluate_function_match("Marketing", "")
    assert f_match_empty == CandidateFunctionMatch.UNKNOWN

    # 'UNKNOWN' string candidate function
    f_match_unk_str, _ = evaluate_function_match("Marketing", "UNKNOWN")
    assert f_match_unk_str == CandidateFunctionMatch.UNKNOWN

    # Target role function missing
    f_match_no_target, _ = evaluate_function_match(None, "Marketing")
    assert f_match_no_target == CandidateFunctionMatch.UNKNOWN

    # Must-have requirement is fully satisfied
    req_must = Requirement(
        id=uuid4(),
        name="B2B SaaS Growth",
        importance=RequirementImportance.MUST_HAVE.value,
        type=RequirementType.SKILL.value,
    )
    judgments = [
        RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.SUPPORTED.value)
    ]

    # Eligibility evaluation with UNKNOWN function match
    eligibility = determine_eligibility(judgments, [req_must], f_match_none)

    # CRITICAL: Candidate MUST NOT be INELIGIBLE solely due to unknown function relevance!
    assert eligibility.status != EligibilityStatus.INELIGIBLE
    assert eligibility.status == EligibilityStatus.PENDING
    assert "function relevance is unknown" in eligibility.reason.lower()

    # Downstream: function-only PENDING goes to recruiter review (Lane 4), never
    # rejection and never a screening question (J2/D11).
    agent = ShortlistingAgent(DummyLLM())
    decision_type, lane = agent.resolve_lane(eligibility, DecisionType.PROMISING.value)
    assert decision_type == DecisionType.RECRUITER_REVIEW.value
    assert lane == "4"


def test_genuine_function_mismatch_is_known_mismatch_but_never_ineligible():
    """Scenario C: a genuine mismatch is KNOWN_MISMATCH, PENDING and recruiter review (J2/D4)."""
    # Candidate is Software Engineer, target role is Product Management
    f_match, reason = evaluate_function_match("Product Management", "Software Engineering")
    assert f_match == CandidateFunctionMatch.KNOWN_MISMATCH
    assert "differs" in reason.lower()

    req_must = Requirement(
        id=uuid4(),
        name="Python",
        importance=RequirementImportance.MUST_HAVE.value,
        type=RequirementType.SKILL.value,
    )
    # Even if they have strong python skills
    judgments = [
        RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.SUPPORTED.value)
    ]

    eligibility = determine_eligibility(judgments, [req_must], f_match)
    assert eligibility.status == EligibilityStatus.PENDING
    assert "differs from the role" in eligibility.reason.lower()

    agent = ShortlistingAgent(DummyLLM())
    decision_type, lane = agent.resolve_lane(eligibility, DecisionType.PROMISING.value)
    assert decision_type == DecisionType.RECRUITER_REVIEW.value
    assert lane == "4"


def test_genuine_mandatory_failure_preserves_ineligible_policy():
    """Requirement 6: Genuine must-have failures continue to trigger INELIGIBLE even with matching function."""
    req_must = Requirement(
        id=uuid4(),
        name="Security Clearance",
        importance=RequirementImportance.MUST_HAVE.value,
        type=RequirementType.SKILL.value,
    )
    # Contradicted must-have
    judgments_contra = [
        RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.CONTRADICTED.value)
    ]
    eligibility_contra = determine_eligibility(
        judgments_contra, [req_must], CandidateFunctionMatch.KNOWN_MATCH
    )
    assert eligibility_contra.status == EligibilityStatus.INELIGIBLE
    assert "contradicted" in eligibility_contra.reason.lower()

    # Absent mandatory skill
    judgments_absent = [
        RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.ABSENT.value)
    ]
    eligibility_absent = determine_eligibility(
        judgments_absent, [req_must], CandidateFunctionMatch.KNOWN_MATCH
    )
    assert eligibility_absent.status == EligibilityStatus.INELIGIBLE
    assert "absent" in eligibility_absent.reason.lower()


def test_function_normalizer_domain_coverage():
    """normalize_function maps titles onto the J2 closed list and returns None when unsure."""
    assert normalize_function("Senior Backend Engineer") == "Software Engineering"
    assert normalize_function("Lead Platform Engineer") == "Infrastructure & Reliability"
    assert normalize_function("Technical Product Manager") == "Product Management"
    assert normalize_function("Head of Engineering") == "Engineering Management"
    assert normalize_function("Engineering Manager") == "Engineering Management"
    assert normalize_function("Senior Performance Marketing Manager") == "Marketing"
    assert normalize_function("Growth Marketing Lead") == "Marketing"
    assert normalize_function("Enterprise Account Executive") == "Sales"
    assert normalize_function("Lead UI/UX Designer") == "Product Design"
    assert normalize_function("Senior Data Scientist") == "Data Science & Machine Learning"
    assert normalize_function("Director of Operations") == "Operations"
    assert normalize_function("Operations Manager") == "Operations"
    assert normalize_function("Senior Technical Recruiter") == "People & Talent"

    # Completely unmapped or ambiguous titles safely return None without throwing
    assert normalize_function("Ninja Unicorn Catalyst") is None
    assert normalize_function("") is None
    assert normalize_function(None) is None
