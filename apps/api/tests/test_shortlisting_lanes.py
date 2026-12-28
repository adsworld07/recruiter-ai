"""Tests for Recruiter AI Five Shortlisting Lanes.

Validates:
- Lane 1: Advance / Promising (Eligible, all must-haves met)
- Lane 2: Needs Investigation (Pending, must-haves unknown, screening viable)
- Lane 3: Standard Review (Eligible, default review)
- Lane 4: Recruiter review (J2: e.g. function differs or needs confirmation; never a rejection)
- Lane 5: Hold / Attention (Not assessable or screening safety limit reached with remaining ambiguity)
- Preferred vs Required criteria handling
- Deterministic overrides against hallucinated LLM decisions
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
from recruiter_ai.intelligence.eligibility import EligibilityResult, determine_eligibility
from recruiter_ai.agents.shortlisting import ShortlistingAgent


class DummyLLM:
    pass


def test_lane_1_advance_eligible_candidate():
    """Lane 1: Eligible candidate with supported must-haves advances."""
    agent = ShortlistingAgent(DummyLLM())
    req_must = Requirement(id=uuid4(), name="Python", importance=RequirementImportance.MUST_HAVE.value, type=RequirementType.SKILL.value)
    judgments = [RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.SUPPORTED.value)]

    eligibility = agent.determine_eligibility(judgments, [req_must], CandidateFunctionMatch.KNOWN_MATCH)
    assert eligibility.status == EligibilityStatus.ELIGIBLE

    # Model proposes promising
    decision, lane = agent.resolve_lane(eligibility, DecisionType.PROMISING.value, completed_screening=False)
    assert decision == DecisionType.PROMISING.value
    assert lane == "1"


def test_lane_2_needs_investigation_when_must_have_unknown():
    """Lane 2: Missing information on must-have yields PENDING and Lane 2."""
    agent = ShortlistingAgent(DummyLLM())
    req_must = Requirement(id=uuid4(), name="Distributed Systems", importance=RequirementImportance.MUST_HAVE.value, type=RequirementType.SKILL.value)
    judgments = [RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.UNKNOWN.value)]

    eligibility = agent.determine_eligibility(judgments, [req_must], CandidateFunctionMatch.KNOWN_MATCH)
    assert eligibility.status == EligibilityStatus.PENDING

    # Even if model attempts to output 'promising', deterministic constraint overrides to NEEDS_INVESTIGATION / Lane 2
    decision, lane = agent.resolve_lane(eligibility, DecisionType.PROMISING.value, completed_screening=False)
    assert decision == DecisionType.NEEDS_INVESTIGATION.value
    assert lane == "2"


def test_function_mismatch_goes_to_lane_4_recruiter_review():
    """J2 (D4/D11): a function mismatch alone yields PENDING and Lane 4 (recruiter review), never Lane 3."""
    agent = ShortlistingAgent(DummyLLM())
    req_must = Requirement(id=uuid4(), name="Python", importance=RequirementImportance.MUST_HAVE.value, type=RequirementType.SKILL.value)
    judgments = [RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.SUPPORTED.value)]

    # Product Manager applying for Software Engineer role
    eligibility = agent.determine_eligibility(judgments, [req_must], CandidateFunctionMatch.KNOWN_MISMATCH)
    assert eligibility.status == EligibilityStatus.PENDING

    # Whatever the model proposes, deterministic code routes to recruiter review.
    for proposed in (DecisionType.PROMISING.value, DecisionType.NOT_RELEVANT.value):
        decision, lane = agent.resolve_lane(eligibility, proposed, completed_screening=False)
        assert decision == DecisionType.RECRUITER_REVIEW.value
        assert lane == "4"


def test_lane_3_not_relevant_on_verified_contradiction():
    """Lane 3: Must-have contradiction deterministically yields INELIGIBLE and Lane 3."""
    agent = ShortlistingAgent(DummyLLM())
    req_must = Requirement(id=uuid4(), name="Ownership", importance=RequirementImportance.MUST_HAVE.value, type=RequirementType.SKILL.value)
    judgments = [RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.CONTRADICTED.value)]

    eligibility = agent.determine_eligibility(judgments, [req_must], CandidateFunctionMatch.KNOWN_MATCH)
    assert eligibility.status == EligibilityStatus.INELIGIBLE

    decision, lane = agent.resolve_lane(eligibility, DecisionType.NOT_RELEVANT.value, completed_screening=False)
    assert decision == DecisionType.NOT_RELEVANT.value
    assert lane == "3"


def test_eligible_is_lane_1_whatever_the_model_proposes():
    """Eligibility decides the lane; the model's label never moves an eligible
    candidate (it used to put one in lane 3 by saying "not_relevant")."""
    agent = ShortlistingAgent(DummyLLM())
    eligibility = EligibilityResult(status=EligibilityStatus.ELIGIBLE, reason="Meets requirements")
    for proposed in ("review", *[d.value for d in DecisionType]):
        decision, lane = agent.resolve_lane(eligibility, proposed, completed_screening=False)
        assert lane == "1", proposed
        assert decision in (DecisionType.PROMISING.value, DecisionType.PROGRESS.value)



def test_lane_5_hold_when_screening_completed_with_remaining_uncertainty():
    """Lane 5: After screening session is completed, remaining ambiguity moves candidate from Lane 2 to Lane 5 (Hold)."""
    agent = ShortlistingAgent(DummyLLM())
    req_must = Requirement(id=uuid4(), name="Architecture", importance=RequirementImportance.MUST_HAVE.value, type=RequirementType.SKILL.value)
    judgments = [RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.PARTIALLY_SUPPORTED.value)]

    eligibility = agent.determine_eligibility(judgments, [req_must], CandidateFunctionMatch.KNOWN_MATCH)
    assert eligibility.status == EligibilityStatus.PENDING

    # After screening completed, Lane 2 must transition to Lane 5 (Hold) for human recruiter attention
    decision, lane = agent.resolve_lane(eligibility, DecisionType.NEEDS_INVESTIGATION.value, completed_screening=True)
    assert decision == DecisionType.HOLD.value
    assert lane == "5"


def test_preferred_criteria_do_not_cause_ineligibility():
    """Preferred (good_to_have) criteria missing or unassessed must NOT make candidate INELIGIBLE."""
    agent = ShortlistingAgent(DummyLLM())
    req_must = Requirement(id=uuid4(), name="Python", importance=RequirementImportance.MUST_HAVE.value, type=RequirementType.SKILL.value)
    req_preferred = Requirement(id=uuid4(), name="Kubernetes", importance=RequirementImportance.NICE_TO_HAVE.value, type=RequirementType.SKILL.value)

    # Must-have is supported, but preferred is completely UNKNOWN
    judgments = [
        RequirementJudgment(requirement_id=req_must.id, state=EvidenceState.SUPPORTED.value),
        RequirementJudgment(requirement_id=req_preferred.id, state=EvidenceState.UNKNOWN.value),
    ]

    eligibility = agent.determine_eligibility(judgments, [req_must, req_preferred], CandidateFunctionMatch.KNOWN_MATCH)
    # Because preferred is not must-have, candidate remains ELIGIBLE!
    assert eligibility.status == EligibilityStatus.ELIGIBLE
    assert eligibility.status != EligibilityStatus.INELIGIBLE
    assert eligibility.status != EligibilityStatus.PENDING
