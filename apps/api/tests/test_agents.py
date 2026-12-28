import pytest
from typing import Any
from uuid import uuid4

from recruiter_ai.agents.investigation import EvidenceGap, InvestigationAgent
from recruiter_ai.agents.shortlisting import ShortlistingAgent, enforce_contradiction_contract
from recruiter_ai.domain.enums import (
    CandidateFunctionMatch,
    DecisionType,
    EligibilityStatus,
    EvidenceState,
    RequirementImportance,
    RequirementType,
)
from recruiter_ai.domain.models.evidence import CandidateEvidence, RequirementJudgment
from recruiter_ai.domain.models.hiring import Requirement
import json
from recruiter_ai.infra.settings import get_settings
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.schemas import OwnershipContradiction, RequirementJudgmentLLM


class MockProvider:
    name = "gemini"

    def __init__(self, replies: dict[str, Any]) -> None:
        self.replies = replies

    async def complete_json(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        schema_name: str,
    ) -> str:
        reply = self.replies.get(schema_name, {})
        return json.dumps(reply)


@pytest.fixture
def fake_llm():
    provider = MockProvider(
        replies={
            "PlanScreeningResult": {
                "purpose": "Clarify independent backend architecture ownership.",
                "first_question": "Can you describe a production backend service where you personally owned the architecture?",
                "reason": "Must-have ownership is unresolved.",
            },
            "ExtractScreeningEvidenceResult": {
                "function_evidence": None,
                "function_proposed_state": None,
                "evidence_spans": [
                    {
                        "requirement_name": "Independent Ownership",
                        "verbatim_text": "I personally designed and owned the backend architecture",
                        "proposed_state": "supported",
                    }
                ],
            },
            "FollowupResult": {
                "question": "Did you personally lead incident response for this service?",
                "reason": "Production reliability ownership still needs clarity.",
            },
            "JudgeResult": {
                "candidate_function": "Software Engineering",
                "target_function": "Software Engineering",
                "function_match": "known_match",
                "function_reason": "Matches target function",
                "judgments": [
                    {
                        "requirement_name": "Independent Ownership",
                        "state": "supported",
                        "reason": "Verified ownership quotes in resume and screening",
                        "unknowns": [],
                        "contradictions": [],
                    }
                ],
            },
            "SynthesizeResult": {
                "decision_type": "promising",
                "reason": "Strong verified evidence of independent backend ownership and production support.",
                "next_action": "invite_to_interview",
            },
        }
    )
    settings = get_settings()
    return build_gateway(settings, {"gemini": provider})


def test_investigation_agent_gap_detection(fake_llm):
    agent = InvestigationAgent(fake_llm)

    req1 = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        version=1,
        name="Independent Ownership",
        description="Must independently own a backend service",
        importance=RequirementImportance.MUST_HAVE.value,
        type=RequirementType.SKILL.value,
    )
    req2 = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        version=1,
        name="Nice to have Rust",
        description="Rust familiarity",
        importance=RequirementImportance.NICE_TO_HAVE.value,
        type=RequirementType.SKILL.value,
    )

    # When must-have is in UNKNOWN state
    j1 = RequirementJudgment(
        id=uuid4(),
        organization_id=uuid4(),
        application_id=uuid4(),
        requirement_id=req1.id,
        twin_run_id=uuid4(),
        state=EvidenceState.UNKNOWN.value,
        evidence_ids=[],
        reason="No evidence in resume",
    )

    gaps = agent.detect_evidence_gaps(
        requirements=[req1, req2],
        judgments=[j1],
        function_match=CandidateFunctionMatch.KNOWN_MATCH,
    )

    assert len(gaps) == 1
    assert gaps[0].requirement_name == "Independent Ownership"
    assert gaps[0].importance == RequirementImportance.MUST_HAVE.value


@pytest.mark.asyncio
async def test_investigation_agent_plan_screening(fake_llm):
    agent = InvestigationAgent(fake_llm)

    gaps = [
        EvidenceGap(
            requirement_id=uuid4(),
            requirement_name="Independent Ownership",
            importance="must_have",
            current_state="unknown",
            reason="Resume mentions collaborating but not independent ownership.",
        )
    ]

    plan = await agent.plan_screening_session(gaps)
    assert plan is not None
    assert "owned the architecture" in plan.first_question
    assert "Clarify independent backend architecture ownership" in plan.purpose


@pytest.mark.asyncio
async def test_investigation_agent_response_evaluation(fake_llm):
    agent = InvestigationAgent(fake_llm)

    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        version=1,
        name="Independent Ownership",
        description="Must independently own a backend service",
        importance=RequirementImportance.MUST_HAVE.value,
        type=RequirementType.SKILL.value,
    )

    q = "Can you describe a production backend service where you personally owned the architecture?"
    resp = "At my last job, I personally designed and owned the backend architecture for our payments engine."

    result = await agent.evaluate_candidate_response(q, resp, [req])
    assert len(result.output.evidence_spans) == 1
    span = result.output.evidence_spans[0]
    assert span.verbatim_text == "I personally designed and owned the backend architecture"
    # Verification check
    from recruiter_ai.intelligence.verifier import verify_span
    assert verify_span(span.verbatim_text, resp) is True


def test_shortlisting_agent_eligibility_unknown_is_not_failure(fake_llm):
    agent = ShortlistingAgent(fake_llm)

    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        version=1,
        name="Python Proficiency",
        description="Expert Python developer",
        importance=RequirementImportance.MUST_HAVE.value,
        type=RequirementType.SKILL.value,
    )

    # Missing evidence on must-have yields UNKNOWN
    j = RequirementJudgment(
        id=uuid4(),
        organization_id=uuid4(),
        application_id=uuid4(),
        requirement_id=req.id,
        twin_run_id=uuid4(),
        state=EvidenceState.UNKNOWN.value,
        evidence_ids=[],
        reason="Thin resume, no mention of Python",
    )

    eligibility = agent.determine_eligibility([j], [req], CandidateFunctionMatch.KNOWN_MATCH)
    assert eligibility.status == EligibilityStatus.PENDING
    assert eligibility.status != EligibilityStatus.INELIGIBLE

    decision_type, lane = agent.resolve_lane(eligibility, DecisionType.NEEDS_INVESTIGATION.value)
    assert decision_type == DecisionType.NEEDS_INVESTIGATION.value
    assert lane == "2"


def test_shortlisting_agent_function_mismatch_goes_to_recruiter_review(fake_llm):
    """J2 (D4): a function mismatch alone is never INELIGIBLE; it goes to recruiter review."""
    agent = ShortlistingAgent(fake_llm)

    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        version=1,
        name="Python",
        description="Python developer",
        importance=RequirementImportance.MUST_HAVE.value,
        type=RequirementType.SKILL.value,
    )
    j = RequirementJudgment(
        id=uuid4(),
        organization_id=uuid4(),
        application_id=uuid4(),
        requirement_id=req.id,
        twin_run_id=uuid4(),
        state=EvidenceState.SUPPORTED.value,
        evidence_ids=[uuid4()],
        reason="Verified python experience",
    )

    eligibility = agent.determine_eligibility([j], [req], CandidateFunctionMatch.KNOWN_MISMATCH)
    assert eligibility.status == EligibilityStatus.PENDING
    assert eligibility.function_only

    for proposed in (DecisionType.PROMISING.value, DecisionType.NOT_RELEVANT.value, DecisionType.NEEDS_INVESTIGATION.value):
        decision_type, lane = agent.resolve_lane(eligibility, proposed)
        assert (decision_type, lane) == (DecisionType.RECRUITER_REVIEW.value, "4")



def test_contradiction_contract_downgrade():
    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        version=1,
        name="Independent Service Ownership",
        description="Accountability for backend services",
        importance=RequirementImportance.MUST_HAVE.value,
        type=RequirementType.SKILL.value,
    )

    ev = CandidateEvidence(
        id=uuid4(),
        organization_id=uuid4(),
        application_id=uuid4(),
        requirement_id=req.id,
        evidence_type="requirement",
        source_type="resume",
        verbatim_text="Worked with a team of 4 engineers on backend services",
        state=EvidenceState.SUPPORTED.value,
        verified=True,
        extraction_version="v1",
        verifier_version="v1",
    )

    j_llm = RequirementJudgmentLLM(
        requirement_name=req.name,
        state=EvidenceState.CONTRADICTED,
        reason="Candidate collaborated with team rather than owning alone.",
        unknowns=[],
        contradictions=[],
        ownership_contradiction=None,
    )

    state, reason, unknowns, contradictions = enforce_contradiction_contract(
        req, j_llm, [ev], [ev.id]
    )

    # Collaboration without affirmative proof of non-ownership must be downgraded!
    assert state == EvidenceState.PARTIALLY_SUPPORTED.value
    assert "Downgraded from CONTRADICTED" in reason
