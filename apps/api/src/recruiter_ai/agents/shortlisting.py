"""Shortlisting Agent for Recruiter AI.

Responsible for evaluating candidate evidence against confirmed Ideal Candidate requirements,
enforcing explicit required-versus-preferred policies, detecting contradictions,
applying deterministic eligibility boundaries, and producing explainable recruiter recommendations.
This agent is strictly responsible for evaluation, NOT for evidence collection.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, Field

from recruiter_ai.domain.enums import (
    CandidateFunctionMatch,
    DecisionType,
    EligibilityStatus,
)
from recruiter_ai.domain.models.evidence import RequirementJudgment
from recruiter_ai.domain.models.hiring import Requirement
from recruiter_ai.intelligence.eligibility import EligibilityResult, determine_eligibility
from recruiter_ai.intelligence.judgment_contracts import enforce_contradiction_contract  # noqa: F401 (one shared copy)
from recruiter_ai.llm.gateway import LLMGateway
from recruiter_ai.llm.schemas import (
    ContentTrust,
    EnvelopeMessage,
    LLMTask,
    SynthesizeResult,
)

logger = logging.getLogger(__name__)


class CharacteristicAssessmentDTO(BaseModel):
    characteristic_id: str
    name: str
    description: str
    assessment: str
    evidence: list[dict[str, str]]
    is_core: bool


class ShortlistingOutcome(BaseModel):
    decision_type: str
    lane: str
    eligibility_status: str
    reason: str
    next_action: str
    core_assessments: list[CharacteristicAssessmentDTO] = Field(default_factory=list)
    good_to_have_assessments: list[CharacteristicAssessmentDTO] = Field(default_factory=list)
    contradictions: list[dict[str, Any]] = Field(default_factory=list)
    unknowns: list[dict[str, Any]] = Field(default_factory=list)


class ShortlistingAgent:
    """Specialized Agent responsible for evidence evaluation, policy enforcement, and shortlisting."""

    def __init__(self, llm: LLMGateway):
        self.llm = llm

    def determine_eligibility(
        self,
        judgments: list[RequirementJudgment],
        requirements: list[Requirement],
        function_match: CandidateFunctionMatch,
    ) -> EligibilityResult:
        """Deterministic eligibility computation."""
        return determine_eligibility(judgments, requirements, function_match)

    def resolve_lane(
        self,
        eligibility: EligibilityResult,
        decision_type: str,
        completed_screening: bool = False,
    ) -> tuple[str, str]:
        """Map eligibility to the authoritative decision type and lane (1..5).

        The lane is a function of deterministic eligibility alone. The model's
        proposed ``decision_type`` may only choose between the two lane-1
        labels (promising / progress); it can never move a candidate to "not
        progressing", "on hold" or a screening question. Before this, an
        ELIGIBLE candidate, or one PENDING only on unknown must-haves, landed in
        lane 3 whenever the synthesis model said "not_relevant" (D15: missing
        evidence is never a rejection).
        """
        if eligibility.status == EligibilityStatus.PENDING and getattr(eligibility, "no_must_haves", False):
            return DecisionType.RECRUITER_REVIEW.value, "4"
        # J2 (D4/D11): pending only because of the function -> recruiter review
        # (lane 4), whatever the model proposed. Never a screening question and
        # never "not progressing" on function alone. A screening answer does not
        # change this: no question ever asks about function (D11), so putting
        # the person on hold for having answered one only hid them.
        if eligibility.status == EligibilityStatus.PENDING and getattr(eligibility, "function_only", False):
            return DecisionType.RECRUITER_REVIEW.value, "4"
        # J2 (D18): a known-different function goes to recruiter review (lane 4)
        # even when must-haves are also unclear. "Needs investigation" is for
        # gaps a screening question could resolve; a question about a field the
        # person does not work in is not one (and must never be sent over
        # function, D11). The recruiter decides whether the background fits.
        if eligibility.status == EligibilityStatus.PENDING and getattr(eligibility, "function_differs", False):
            return DecisionType.RECRUITER_REVIEW.value, "4"
        # G1 (D77): the resume and the interview disagree on a must-have. Neither
        # source wins; a person decides. Never lane 3, never a screening question.
        if eligibility.status == EligibilityStatus.PENDING and getattr(eligibility, "sources_disagree", False):
            return DecisionType.RECRUITER_REVIEW.value, "4"

        if eligibility.status == EligibilityStatus.INELIGIBLE:
            # Only a verified must-have failure gets here (eligibility.py).
            return DecisionType.NOT_RELEVANT.value, "3"
        if eligibility.status == EligibilityStatus.NOT_ASSESSABLE:
            return DecisionType.HOLD.value, "5"
        if eligibility.status == EligibilityStatus.PENDING:
            # Unresolved must-haves: a question the recruiter may approve, or,
            # once screening has run, a person decides.
            if completed_screening:
                return DecisionType.HOLD.value, "5"
            return DecisionType.NEEDS_INVESTIGATION.value, "2"
        # ELIGIBLE: every must-have is supported by verified evidence.
        if decision_type == DecisionType.PROGRESS.value:
            return DecisionType.PROGRESS.value, "1"
        return DecisionType.PROMISING.value, "1"

    async def synthesize_recommendation(
        self,
        eligibility: EligibilityResult,
        judgments: list[RequirementJudgment],
        function_match: CandidateFunctionMatch,
        function_state: dict[str, Any],
        requirement_names: dict[Any, str] | None = None,
        outcome: str | None = None,
    ) -> SynthesizeResult:
        """Synthesize explainable recruiter recommendation adhering strictly to verified findings.

        ``requirement_names`` lets the model name what it is talking about (it
        used to see bare UUIDs); ``outcome`` is the deterministic outcome the
        note sits beside, so the note describes that outcome instead of
        arguing for another one.
        """
        names = requirement_names or {}
        judg_text = "\n".join(
            f"{names.get(j.requirement_id, j.requirement_id)}: {j.state} - {j.reason}" for j in judgments
        )
        f_cand = function_state.get("candidate_function", "Unknown")
        f_tgt = function_state.get("target_function", "Unknown")
        outcome_line = (
            f"\n\nThe outcome is already decided: {outcome}. Your note explains this outcome from the evidence; "
            "it never argues for a different one."
            if outcome else ""
        )

        messages = [
            EnvelopeMessage(
                trust=ContentTrust.SYSTEM,
                text=(
                    "You are a recruiter synthesizing a decision for the human manager. The eligibility status has "
                    "already been determined and is authoritative. Your decision_type must be coherent with the eligibility. "
                    "If eligibility is not_assessable, decision_type must be needs_investigation or hold, not promising or progress.\n\n"
                    "DECISION PRECEDENCE:\n"
                    "Decisive must-have findings come first; supporting findings are secondary context. A difference in "
                    "professional function never rules a candidate out on its own; mention it only as context.\n\n"
                    "Your 'reason' is shown to the recruiter as a short note (at most two sentences, under 400 characters) "
                    "beside a factual summary built from the data. Never call a requirement missing unless it was judged "
                    "ABSENT or CONTRADICTED.\n\n"
                    "EVIDENCE FIDELITY:\n"
                    "You must only reason over verified CandidateEvidence. The synthesis step must never upgrade responsibilities. "
                    "Do not invent stronger evidence in the explanation than exists in CandidateEvidence.\n\n"
                    "LANGUAGE CONSTRAINTS:\n"
                    "Do not claim the candidate lacks a capability just because evidence is ABSENT. Use evidence-grounded language. "
                    "Refer to each requirement by its exact name. Never describe a requirement judged UNKNOWN, "
                    "NOT_ASSESSABLE, PARTIALLY_SUPPORTED or ADJACENT as missing, lacking, absent or a red flag: say it is "
                    "not established, or partly shown."
                    + outcome_line
                ),
            ),
            EnvelopeMessage(
                trust=ContentTrust.TOOL_RESULT,
                text=f"Eligibility: {eligibility.status.value}\nReason: {eligibility.reason}",
            ),
            EnvelopeMessage(
                trust=ContentTrust.TOOL_RESULT,
                text=f"Function Mismatch: {function_match.value} (Candidate: {f_cand}, Target: {f_tgt})",
            ),
            EnvelopeMessage(trust=ContentTrust.TOOL_RESULT, text=f"Judgments:\n{judg_text}"),
        ]

        return await self.llm.complete_structured(
            task=LLMTask.SYNTHESIZE,
            messages=messages,
            response_model=SynthesizeResult,
        )
