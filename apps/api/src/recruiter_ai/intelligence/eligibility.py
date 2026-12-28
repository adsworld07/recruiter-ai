from dataclasses import dataclass

from recruiter_ai.domain.enums import EligibilityStatus, EvidenceState, RequirementImportance, RequirementType, CandidateFunctionMatch
from recruiter_ai.domain.models.evidence import RequirementJudgment
from recruiter_ai.domain.models.hiring import Requirement
from recruiter_ai.intelligence.function_taxonomy import Relationship, canonical_function, relationship


@dataclass
class EligibilityResult:
    status: EligibilityStatus
    reason: str
    # J2: PENDING only because of the function (no must-have gap). Such a
    # candidate goes to recruiter review (lane 4), never to a screening
    # question (D11) and never to "not progressing" (D4).
    function_only: bool = False
    # J2 (D18): the candidate's function is known to differ from the role's.
    function_differs: bool = False
    # The search has no must-have requirements, so nothing can establish a
    # recommendation; a recruiter reviews instead.
    no_must_haves: bool = False
    # G1 (D77): two sources disagree on a must-have (the resume shows it, the
    # interview denies it, or the reverse). Neither wins: a recruiter decides
    # (lane 4), never "not a match". Only interview evidence can set this.
    sources_disagree: bool = False


# The contradiction type an interview re-judgment records when sources disagree
# (intelligence/interview_evidence.py). Kept here so eligibility needs no import
# from the interview module.
SOURCES_DISAGREE = "sources_disagree"


def _disagrees(judgment) -> bool:
    return any(isinstance(c, dict) and c.get("type") == SOURCES_DISAGREE for c in (getattr(judgment, "contradictions", None) or []))


def evaluate_function_match(
    target_function: str | None,
    candidate_function: str | None,
    *,
    candidate_mixed: bool = False,
    target_confidence: str | None = None,
) -> tuple[CandidateFunctionMatch, str]:
    """Deterministic function comparison over the J2 closed taxonomy.

    - either side unmappable -> UNKNOWN
    - role function marked uncertain, candidate titles in different functions,
      or ADJACENT functions -> UNCERTAIN
    - same function -> KNOWN_MATCH
    - different, non-adjacent functions -> KNOWN_MISMATCH (never INELIGIBLE by itself, D4)
    """
    f_tgt = canonical_function(target_function)
    if f_tgt is None:
        return CandidateFunctionMatch.UNKNOWN, "The role's function is not specified or not in the function list."
    if candidate_mixed:
        return (
            CandidateFunctionMatch.UNCERTAIN,
            "The candidate's verified titles span different functions; a recruiter should confirm.",
        )
    f_cand = canonical_function(candidate_function)
    if f_cand is None:
        return CandidateFunctionMatch.UNKNOWN, "The candidate's function is not established by a verified title."
    if (target_confidence or "").lower() == "uncertain":
        return (
            CandidateFunctionMatch.UNCERTAIN,
            f"The role's function ({f_tgt}) is uncertain; candidate function is {f_cand}.",
        )
    rel = relationship(f_tgt, f_cand)
    if rel == Relationship.MATCH:
        return CandidateFunctionMatch.KNOWN_MATCH, f"Candidate function '{f_cand}' matches the role's function '{f_tgt}'."
    if rel == Relationship.ADJACENT:
        return (
            CandidateFunctionMatch.UNCERTAIN,
            f"Candidate function '{f_cand}' is adjacent to the role's function '{f_tgt}'; worth a closer look.",
        )
    return (
        CandidateFunctionMatch.KNOWN_MISMATCH,
        f"Candidate function '{f_cand}' differs from the role's function '{f_tgt}'.",
    )


def determine_eligibility(
    judgments: list[RequirementJudgment],
    requirements: list[Requirement],
    function_match: CandidateFunctionMatch,
) -> EligibilityResult:
    """
    Deterministic eligibility from requirement judgments + function judgment.
    """
    # 1. Function (J2/D4): never INELIGIBLE on its own; anything short of a
    # match keeps the candidate PENDING for a recruiter to look at.
    function_differs = function_match == CandidateFunctionMatch.KNOWN_MISMATCH
    function_pending = function_match in (
        CandidateFunctionMatch.UNCERTAIN,
        CandidateFunctionMatch.UNKNOWN,
        CandidateFunctionMatch.KNOWN_MISMATCH,
    )
    reqs_pending = False

    # 2. Must-have constraints. J1 (G-03): iterate every must-have requirement,
    # not only the judgments that happen to exist, so a must-have with no
    # judgment can never yield ELIGIBLE; it keeps the candidate PENDING.
    judgment_by_req = {}
    for judgment in judgments:
        judgment_by_req.setdefault(judgment.requirement_id, judgment)

    if not any(r.importance == RequirementImportance.MUST_HAVE for r in requirements):
        # Without a single must-have, "meets every must-have" is vacuous: every
        # candidate would be recommended for the shortlist on no evidence.
        return EligibilityResult(
            status=EligibilityStatus.PENDING,
            reason=(
                "This search has no must-have requirements, so I can't recommend anyone. "
                "Mark the requirements that are essential in the Scorecard."
            ),
            function_differs=function_differs,
            no_must_haves=True,
        )

    sources_disagree = False
    for req in requirements:
        if req.importance != RequirementImportance.MUST_HAVE:
            continue
        judgment = judgment_by_req.get(req.id)
        if judgment is None:
            reqs_pending = True
            continue
        sources_disagree = sources_disagree or _disagrees(judgment)

        state = EvidenceState(judgment.state)

        if state == EvidenceState.CONTRADICTED:
            return EligibilityResult(
                status=EligibilityStatus.INELIGIBLE,
                reason=f"Must-have requirement '{req.name}' is contradicted by evidence.",
            )

        if state == EvidenceState.ABSENT and req.type in (RequirementType.SKILL, RequirementType.FUNCTION):
            return EligibilityResult(
                status=EligibilityStatus.INELIGIBLE,
                reason=f"Must-have requirement '{req.name}' is absent from candidate profile.",
            )

        # Any must-have that is not SUPPORTED keeps the candidate PENDING. ABSENT on
        # a type the rule above does not cover (experience, quality, constraint,
        # other) used to fall through and count as met, yielding ELIGIBLE.
        if state in (
            EvidenceState.UNKNOWN,
            EvidenceState.NOT_ASSESSABLE,
            EvidenceState.PARTIALLY_SUPPORTED,
            EvidenceState.ADJACENT,
            EvidenceState.ABSENT,
        ):
            reqs_pending = True

    if function_pending or reqs_pending:
        reasons = []
        if sources_disagree:
            reasons.append("The resume and the interview disagree on a must-have; a recruiter should decide.")
        elif reqs_pending:
            reasons.append("One or more must-have requirements are unknown or not assessable.")
        if function_differs:
            reasons.append("The candidate's function differs from the role; a recruiter should review.")
        elif function_pending:
            reasons.append("Function relevance is unknown and requires confirmation.")
        return EligibilityResult(
            status=EligibilityStatus.PENDING,
            reason=" ".join(reasons),
            function_only=function_pending and not reqs_pending,
            function_differs=function_differs,
            sources_disagree=sources_disagree,
        )

    return EligibilityResult(
        status=EligibilityStatus.ELIGIBLE,
        reason="Candidate meets all assessed must-have requirements.",
    )

