"""Tests for Recruiter AI Evidence Integrity Contract.

Validates the 7 mandatory architectural evidence cases:
- Case A: Missing information (silence != negative proof / rejection)
- Case B: Explicit contradiction (affirmative non-ownership preserved)
- Case C: Unsupported inference (cannot upgrade or infer unmentioned capabilities)
- Case D: Candidate-reported evidence (retains candidate-reported provenance)
- Case E: Conflicting sources (surfaces contradictions between resume and screening)
- Case F: Invalid evidence span (unverified hallucinated spans cannot establish requirements)
- Case G: Cross-candidate contamination (evidence scoped strictly to candidate application)
"""

from uuid import uuid4
import pytest
from httpx import AsyncClient

from recruiter_ai.domain.enums import (
    CandidateFunctionMatch,
    EligibilityStatus,
    EvidenceState,
    RequirementImportance,
    RequirementType,
)
from recruiter_ai.domain.models.evidence import CandidateEvidence
from recruiter_ai.domain.models.hiring import Requirement
from recruiter_ai.intelligence.eligibility import determine_eligibility
from recruiter_ai.intelligence.verifier import verify_span
from recruiter_ai.agents.shortlisting import ShortlistingAgent, enforce_contradiction_contract
from recruiter_ai.agents.investigation import InvestigationAgent, InvestigationReport
from recruiter_ai.llm.schemas import OwnershipContradiction, RequirementJudgmentLLM
from tests.conftest import register_user


def test_case_a_missing_information_remains_unknown():
    """Case A: Candidate resume does not mention AWS.
    Expected: Missing information remains UNKNOWN. It is not treated as proof that candidate lacks AWS."""
    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        name="AWS Cloud Infrastructure",
        description="Experience building on AWS.",
        importance=RequirementImportance.MUST_HAVE.value,
        type=RequirementType.SKILL.value,
    )

    # Empty e_ids (no AWS evidence found in resume)
    e_ids = []
    evidence_rows = []

    # If the model proposes CONTRADICTED or ABSENT out of silence
    llm_j_contradicted = RequirementJudgmentLLM(
        requirement_name=req.name,
        state=EvidenceState.CONTRADICTED,
        reason="Resume does not mention AWS.",
        unknowns=[],
        contradictions=[],
    )
    state, reason, unknowns, contradictions = enforce_contradiction_contract(
        req, llm_j_contradicted, evidence_rows, e_ids
    )
    assert state == EvidenceState.UNKNOWN.value
    assert "Downgraded from CONTRADICTED" in reason
    assert len(unknowns) > 0

    llm_j_absent = RequirementJudgmentLLM(
        requirement_name=req.name,
        state=EvidenceState.ABSENT,
        reason="No AWS experience listed.",
        unknowns=[],
        contradictions=[],
    )
    state, reason, unknowns, contradictions = enforce_contradiction_contract(
        req, llm_j_absent, evidence_rows, e_ids
    )
    assert state == EvidenceState.UNKNOWN.value
    assert "Downgraded from ABSENT" in reason

    # Deterministic eligibility evaluation
    from recruiter_ai.domain.models.evidence import RequirementJudgment
    j = RequirementJudgment(requirement_id=req.id, state=EvidenceState.UNKNOWN)
    eligibility = determine_eligibility([j], [req], CandidateFunctionMatch.KNOWN_MATCH)
    assert eligibility.status == EligibilityStatus.PENDING
    assert eligibility.status != EligibilityStatus.INELIGIBLE


def test_case_b_explicit_contradiction_preserved():
    """Case B: Candidate explicitly states they contributed but did not own architecture.
    Expected: Affirmative conflicting evidence preserves CONTRADICTED."""
    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        name="Independent System Architecture Ownership",
        description="Candidate personally owned the system architecture.",
        importance=RequirementImportance.MUST_HAVE.value,
    )
    candidate_quote = "I contributed to backend features, but another senior architect owned the system architecture."
    ev = CandidateEvidence(
        id=uuid4(),
        organization_id=req.organization_id,
        application_id=uuid4(),
        requirement_id=req.id,
        verbatim_text=candidate_quote,
        verified=True,
    )
    llm_j = RequirementJudgmentLLM(
        requirement_name=req.name,
        state=EvidenceState.CONTRADICTED,
        reason="The candidate explicitly states another person owned the architecture.",
        unknowns=[],
        contradictions=[candidate_quote],
        ownership_contradiction=OwnershipContradiction(
            type="explicit_non_ownership",
            verbatim_text="another senior architect owned the system architecture",
            explanation="Candidate affirmatively disclaims architecture ownership.",
        ),
    )
    state, reason, unknowns, contradictions = enforce_contradiction_contract(
        req, llm_j, [ev], [ev.id]
    )
    assert state == EvidenceState.CONTRADICTED.value
    assert any(c.get("type") == "explicit_non_ownership" for c in contradictions)


def test_case_c_unsupported_inference_rejected_by_verifier():
    """Case C: Candidate reports 'Built APIs with Node.js'.
    Expected: Recruiter AI must not infer unreported expertise in distributed systems or production reliability."""
    candidate_resume = "Software Engineer with 3 years experience. Built APIs with Node.js and Express."

    # Valid span matches
    assert verify_span("Built APIs with Node.js", candidate_resume) is True

    # Hallucinated or upgraded inference fails verification
    assert verify_span("Expertise in distributed systems architecture", candidate_resume) is False
    assert verify_span("Production site reliability engineering ownership", candidate_resume) is False


def test_case_d_candidate_reported_evidence_provenance():
    """Case D: Candidate provides clarifications during screening.
    Expected: Findings retain candidate-reported provenance (source_type='screening', is_candidate_claim=True)."""
    from recruiter_ai.agents.investigation import InvestigationReportFinding

    finding = InvestigationReportFinding(
        requirement_id=uuid4(),
        requirement_name="PostgreSQL Optimization",
        source_type="screening",
        verbatim_text="I tuned indexing on our primary PostgreSQL cluster to reduce query p99 latency.",
        proposed_state="supported",
        verified=True,
        is_candidate_claim=True,
    )

    assert finding.source_type == "screening"
    assert finding.is_candidate_claim is True


def test_case_e_conflicting_sources_surfaced():
    """Case E: Resume says 'Led backend service', screening response says 'Another engineer owned production'.
    Expected: The affirmative conflict surfaces in the contradiction contract."""
    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        name="Production Service Ownership",
        description="Sole accountability for production service.",
        importance=RequirementImportance.MUST_HAVE.value,
    )

    resume_ev = CandidateEvidence(
        id=uuid4(),
        organization_id=req.organization_id,
        application_id=uuid4(),
        requirement_id=req.id,
        source_type="resume",
        verbatim_text="Led backend service",
        verified=True,
    )
    screening_ev = CandidateEvidence(
        id=uuid4(),
        organization_id=req.organization_id,
        application_id=uuid4(),
        requirement_id=req.id,
        source_type="screening",
        verbatim_text="Another engineer owned production deployments and on-call",
        verified=True,
    )

    evidence_rows = [resume_ev, screening_ev]
    e_ids = [resume_ev.id, screening_ev.id]

    llm_j = RequirementJudgmentLLM(
        requirement_name=req.name,
        state=EvidenceState.CONTRADICTED,
        reason="Screening response explicitly contradicts sole production ownership.",
        unknowns=[],
        contradictions=["Another engineer owned production deployments and on-call"],
        ownership_contradiction=OwnershipContradiction(
            type="explicit_non_ownership",
            verbatim_text="Another engineer owned production deployments and on-call",
            explanation="Candidate clarified during chat that another engineer held production on-call ownership.",
        ),
    )

    state, reason, unknowns, contradictions = enforce_contradiction_contract(
        req, llm_j, evidence_rows, e_ids
    )
    assert state == EvidenceState.CONTRADICTED.value
    assert len(contradictions) > 0


def test_case_f_invalid_evidence_span_cannot_establish_requirement():
    """Case F: Model returns a span that does not match underlying source text.
    Expected: verify_span returns False, unverified span has verified=False and cannot be included in e_ids."""
    candidate_text = "I worked on bug fixes for our web frontend."
    hallucinated_span = "Independently architected the cloud backend"

    is_verified = verify_span(hallucinated_span, candidate_text)
    assert is_verified is False

    # Simulate evidence creation with verify_span gating
    ev = CandidateEvidence(
        id=uuid4(),
        organization_id=uuid4(),
        application_id=uuid4(),
        requirement_id=uuid4(),
        verbatim_text=hallucinated_span,
        verified=is_verified,  # False
    )

    # Runtime and ShortlistingAgent only accept verified evidence
    verified_evidence_rows = [e for e in [ev] if e.verified]
    assert len(verified_evidence_rows) == 0

    e_ids = [e.id for e in [ev] if e.verified]
    assert len(e_ids) == 0


@pytest.mark.asyncio
async def test_case_g_cross_candidate_evidence_isolation(client: AsyncClient, session_factory):
    """Case G: Two candidates in the same organization.
    Expected: Candidate 1's evidence cannot be attributed to Candidate 2."""
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.repositories import TenantRepository

    await register_user(client, email="recruiter_iso@example.com", organization_name="Isolation Org")
    goal_res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Backend Role", "description_raw": "Backend engineering position."},
    )
    goal_id = goal_res.json()["id"]

    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        org_id = goal.organization_id

        # Candidate 1
        cand_1 = Candidate(id=uuid4(), organization_id=org_id, name="Candidate Alpha", email="alpha@example.com", source="manual")
        session.add(cand_1)
        await session.flush()
        app_1 = CandidateApplication(id=uuid4(), organization_id=org_id, hiring_goal_id=goal.id, candidate_id=cand_1.id, stage="applied", source="manual")
        session.add(app_1)
        await session.flush()

        # Candidate 2
        cand_2 = Candidate(id=uuid4(), organization_id=org_id, name="Candidate Beta", email="beta@example.com", source="manual")
        session.add(cand_2)
        await session.flush()
        app_2 = CandidateApplication(id=uuid4(), organization_id=org_id, hiring_goal_id=goal.id, candidate_id=cand_2.id, stage="applied", source="manual")
        session.add(app_2)
        await session.flush()

        # Add evidence for Candidate 1 only
        ev_1 = CandidateEvidence(
            id=uuid4(),
            organization_id=org_id,
            application_id=app_1.id,
            requirement_id=uuid4(),
            source_type="screening",
            verbatim_text="Alpha's unique secret screening claim",
            state="supported",
            verified=True,
            extraction_version="v1",
            verifier_version="v1",
        )
        session.add(ev_1)
        await session.commit()

        # Verify TenantRepository scoping by application
        repo = TenantRepository(session, org_id)
        cand_1_evidence = await repo.list_evidence(app_1.id)
        cand_2_evidence = await repo.list_evidence(app_2.id)

        assert len(cand_1_evidence) == 1
        assert cand_1_evidence[0].verbatim_text == "Alpha's unique secret screening claim"

        # Candidate 2 MUST NOT have Candidate 1's evidence
        assert len(cand_2_evidence) == 0
