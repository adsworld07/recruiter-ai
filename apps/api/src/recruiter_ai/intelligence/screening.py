from recruiter_ai.domain.enums import CandidateFunctionMatch, EvidenceState, RequirementImportance
from recruiter_ai.domain.models.evidence import RequirementJudgment
from recruiter_ai.domain.models.hiring import Requirement

def determine_screening_sufficiency(
    requirements: list[Requirement],
    judgments: list[RequirementJudgment],
    function_match: CandidateFunctionMatch | None
) -> tuple[bool, str]:
    """
    Deterministic screening sufficiency check. 
    The LLM does NOT participate in this decision.

    Returns:
        (should_stop: bool, reason: str)
    """
    must_haves = [r for r in requirements if r.importance == RequirementImportance.MUST_HAVE.value]
    
    # 1. J2 (D11): the function is never resolved by asking the candidate, so
    # it never keeps a screening session open.

    # 2. Check Must-haves
    for mh in must_haves:
        judgment = next((j for j in judgments if j.requirement_id == mh.id), None)
        if not judgment:
            return False, f"{mh.name} is still open."
        
        state = judgment.state
        
        if state in (
            EvidenceState.SUPPORTED.value,
            EvidenceState.ABSENT.value,
            EvidenceState.CONTRADICTED.value
        ):
            # Resolved (positively or negatively)
            continue
            
        elif state in (
            EvidenceState.PARTIALLY_SUPPORTED.value,
            EvidenceState.ADJACENT.value,
            EvidenceState.UNKNOWN.value,
            EvidenceState.NOT_ASSESSABLE.value
        ):
            # Unresolved
            return False, f"{mh.name} is still open."
            
    return True, "Every must-have is settled now."
