from uuid import uuid4
from recruiter_ai.domain.enums import CandidateFunctionMatch, EvidenceState, RequirementImportance, RequirementType, EligibilityStatus
from recruiter_ai.domain.models.evidence import RequirementJudgment
from recruiter_ai.domain.models.hiring import Requirement
from recruiter_ai.intelligence.eligibility import determine_eligibility


def test_must_have_unknown_is_pending() -> None:
    req = Requirement(id=uuid4(), name="Python", importance=RequirementImportance.MUST_HAVE, type=RequirementType.SKILL)
    judgments = [RequirementJudgment(requirement_id=req.id, state=EvidenceState.UNKNOWN)]
    result = determine_eligibility(judgments, [req], CandidateFunctionMatch.KNOWN_MATCH)
    assert result.status == EligibilityStatus.PENDING


def test_must_have_not_assessable_is_pending() -> None:
    req = Requirement(id=uuid4(), name="Python", importance=RequirementImportance.MUST_HAVE, type=RequirementType.SKILL)
    judgments = [RequirementJudgment(requirement_id=req.id, state=EvidenceState.NOT_ASSESSABLE)]
    result = determine_eligibility(judgments, [req], CandidateFunctionMatch.KNOWN_MATCH)
    assert result.status == EligibilityStatus.PENDING


def test_must_have_absent_is_ineligible() -> None:
    req = Requirement(id=uuid4(), name="Python", importance=RequirementImportance.MUST_HAVE, type=RequirementType.SKILL)
    judgments = [RequirementJudgment(requirement_id=req.id, state=EvidenceState.ABSENT)]
    result = determine_eligibility(judgments, [req], CandidateFunctionMatch.KNOWN_MATCH)
    assert result.status == EligibilityStatus.INELIGIBLE


def test_must_have_contradicted_is_ineligible() -> None:
    req = Requirement(id=uuid4(), name="Python", importance=RequirementImportance.MUST_HAVE, type=RequirementType.SKILL)
    judgments = [RequirementJudgment(requirement_id=req.id, state=EvidenceState.CONTRADICTED)]
    result = determine_eligibility(judgments, [req], CandidateFunctionMatch.KNOWN_MATCH)
    assert result.status == EligibilityStatus.INELIGIBLE


def test_function_known_mismatch_is_pending_never_ineligible() -> None:
    # J2 (D4): a function mismatch alone never makes a candidate ineligible.
    req = Requirement(id=uuid4(), name="Python", importance=RequirementImportance.MUST_HAVE, type=RequirementType.SKILL)
    judgments = [RequirementJudgment(requirement_id=req.id, state=EvidenceState.SUPPORTED)]
    result = determine_eligibility(judgments, [req], CandidateFunctionMatch.KNOWN_MISMATCH)
    assert result.status == EligibilityStatus.PENDING
    assert result.function_only
    assert "differs from the role" in result.reason


def test_function_unknown_is_pending() -> None:
    req = Requirement(id=uuid4(), name="Python", importance=RequirementImportance.MUST_HAVE, type=RequirementType.SKILL)
    judgments = [RequirementJudgment(requirement_id=req.id, state=EvidenceState.SUPPORTED)]
    result = determine_eligibility(judgments, [req], CandidateFunctionMatch.UNKNOWN)
    assert result.status == EligibilityStatus.PENDING


def test_must_have_absent_of_any_type_is_never_eligible() -> None:
    # Found driving the web app: a must-have typed OTHER/EXPERIENCE/QUALITY/CONSTRAINT
    # judged ABSENT matched no rule and the candidate came out ELIGIBLE (lane 1,
    # "Recommended for the shortlist"). It must at least wait for a recruiter.
    for req_type in (RequirementType.OTHER, RequirementType.EXPERIENCE, RequirementType.QUALITY, RequirementType.CONSTRAINT):
        req = Requirement(id=uuid4(), name="Go or Java in production", importance=RequirementImportance.MUST_HAVE, type=req_type)
        judgments = [RequirementJudgment(requirement_id=req.id, state=EvidenceState.ABSENT)]
        result = determine_eligibility(judgments, [req], CandidateFunctionMatch.KNOWN_MATCH)
        assert result.status == EligibilityStatus.PENDING, req_type
