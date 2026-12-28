from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
from sqlalchemy import text
import pytest
from uuid import uuid4
from datetime import datetime, UTC
from sqlalchemy import select
from httpx import AsyncClient

from recruiter_ai.domain.enums import (
    EvidenceState,
    InvestigationStatus,
    ProcessingJobStatus,
    ScreeningSessionStatus,
    CandidateFunctionMatch,
)
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import CandidateEvidence, RequirementJudgment, Decision
from recruiter_ai.domain.models.investigation import (
    Investigation,
    InvestigationCommunication,
    ScreeningSession,
    ScreeningQuestion,
    ScreeningResponse,
    CandidateScreeningResponse,
)
from recruiter_ai.domain.models.twin_run import TwinRun, TimelineEvent
from recruiter_ai.llm.schemas import RequirementJudgmentLLM, OwnershipContradiction
from recruiter_ai.twin.runtime import enforce_contradiction_contract, process_candidate_job
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.http.deps import get_llm
from tests.conftest import register_user


class MockArqPool:
    async def enqueue_job(self, function_name: str, *args, **kwargs):
        return None


# ─────────────────────────────────────────────────────────────────────────────
# UNIT TESTS: Tests A, B, C, D, E for Contradiction Contract
# ─────────────────────────────────────────────────────────────────────────────

def test_contract_test_a_collaboration_not_contradicted():
    """Test A: 'I worked closely with other engineers on the system.'
    Even if model outputs CONTRADICTED, backend contract must downgrade to PARTIALLY_SUPPORTED / UNKNOWN."""
    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        name="Independent Backend System Ownership",
        description="Candidate must demonstrate independent ownership of backend systems.",
    )
    candidate_text = "I worked closely with other engineers on the system."
    ev = CandidateEvidence(
        id=uuid4(),
        organization_id=req.organization_id,
        application_id=uuid4(),
        requirement_id=req.id,
        verbatim_text=candidate_text,
        verified=True,
    )
    # Model mistakenly proposed CONTRADICTED based on collaboration
    llm_j = RequirementJudgmentLLM(
        requirement_name=req.name,
        state=EvidenceState.CONTRADICTED,
        reason="Candidate worked with others instead of owning it alone.",
        unknowns=[],
        contradictions=["I worked closely with other engineers"],
        ownership_contradiction=None,  # No affirmative non-ownership proof
    )
    state, reason, unknowns, contradictions = enforce_contradiction_contract(
        req, llm_j, [ev], [ev.id]
    )
    assert state != EvidenceState.CONTRADICTED.value
    assert state == EvidenceState.PARTIALLY_SUPPORTED.value
    assert "Downgraded from CONTRADICTED" in reason


def test_contract_test_b_participation_not_contradicted():
    """Test B: 'I participated in production support.'
    Participation is neither proof of sole ownership nor disproof of ownership."""
    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        name="Personal Ownership of Production Backend Services",
        description="Candidate personally owned production backend services.",
    )
    candidate_text = "I participated in production support."
    ev = CandidateEvidence(
        id=uuid4(),
        organization_id=req.organization_id,
        application_id=uuid4(),
        requirement_id=req.id,
        verbatim_text=candidate_text,
        verified=True,
    )
    llm_j = RequirementJudgmentLLM(
        requirement_name=req.name,
        state=EvidenceState.CONTRADICTED,
        reason="Candidate only participated in production support, not owning it.",
        unknowns=[],
        contradictions=["I participated in production support"],
        ownership_contradiction=None,
    )
    state, reason, unknowns, contradictions = enforce_contradiction_contract(
        req, llm_j, [ev], [ev.id]
    )
    assert state != EvidenceState.CONTRADICTED.value
    assert state == EvidenceState.PARTIALLY_SUPPORTED.value


def test_contract_test_c_helping_deploy_not_contradicted():
    """Test C: 'I helped deploy the service.'
    Helping deploy does not affirmatively disprove ownership."""
    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        name="Independent Backend System Ownership",
        description="Ownership of backend systems from architecture to deployment.",
    )
    candidate_text = "I helped deploy the service."
    ev = CandidateEvidence(
        id=uuid4(),
        organization_id=req.organization_id,
        application_id=uuid4(),
        requirement_id=req.id,
        verbatim_text=candidate_text,
        verified=True,
    )
    llm_j = RequirementJudgmentLLM(
        requirement_name=req.name,
        state=EvidenceState.CONTRADICTED,
        reason="Candidate helped deploy rather than owning deployment.",
        unknowns=[],
        contradictions=["I helped deploy the service"],
        ownership_contradiction=None,
    )
    state, reason, unknowns, contradictions = enforce_contradiction_contract(
        req, llm_j, [ev], [ev.id]
    )
    assert state != EvidenceState.CONTRADICTED.value
    assert state == EvidenceState.PARTIALLY_SUPPORTED.value


def test_contract_test_d_accountability_with_collaboration_supported():
    """Test D: 'I was personally accountable for the backend service while collaborating with platform and frontend engineers.'
    Collaboration does not prevent genuine ownership from being SUPPORTED."""
    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        name="Personal Ownership of Production Backend Services",
        description="Personal accountability for backend service in production.",
    )
    candidate_text = "I was personally accountable for the backend service while collaborating with platform and frontend engineers."
    ev = CandidateEvidence(
        id=uuid4(),
        organization_id=req.organization_id,
        application_id=uuid4(),
        requirement_id=req.id,
        verbatim_text=candidate_text,
        verified=True,
    )
    llm_j = RequirementJudgmentLLM(
        requirement_name=req.name,
        state=EvidenceState.SUPPORTED,
        reason="Candidate was personally accountable for backend service while collaborating with others.",
        unknowns=[],
        contradictions=[],
    )
    state, reason, unknowns, contradictions = enforce_contradiction_contract(
        req, llm_j, [ev], [ev.id]
    )
    assert state == EvidenceState.SUPPORTED.value
    assert "Downgraded" not in reason


def test_contract_test_e_explicit_non_ownership_contradicted():
    """Test E: 'Another senior engineer owned the service. I implemented assigned backend tasks and was not responsible for production.'
    Affirmative non-ownership backed by verified candidate evidence preserves CONTRADICTED."""
    req = Requirement(
        id=uuid4(),
        organization_id=uuid4(),
        hiring_goal_id=uuid4(),
        name="Independent Backend System Ownership",
        description="Independent ownership of backend systems.",
    )
    candidate_text = "Another senior engineer owned the service. I implemented assigned backend tasks and was not responsible for production."
    ev = CandidateEvidence(
        id=uuid4(),
        organization_id=req.organization_id,
        application_id=uuid4(),
        requirement_id=req.id,
        verbatim_text=candidate_text,
        verified=True,
    )
    llm_j = RequirementJudgmentLLM(
        requirement_name=req.name,
        state=EvidenceState.CONTRADICTED,
        reason="The candidate explicitly states another senior engineer held ownership.",
        unknowns=[],
        contradictions=["Another senior engineer owned the service."],
        ownership_contradiction=OwnershipContradiction(
            type="explicit_non_ownership",
            verbatim_text="Another senior engineer owned the service.",
            explanation="The candidate explicitly states another person held ownership.",
        ),
    )
    state, reason, unknowns, contradictions = enforce_contradiction_contract(
        req, llm_j, [ev], [ev.id]
    )
    assert state == EvidenceState.CONTRADICTED.value
    assert any(c.get("type") == "explicit_non_ownership" for c in contradictions)


# ─────────────────────────────────────────────────────────────────────────────
# INTEGRATION TEST: Test F Complete Adaptive Screening Flow
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_adaptive_screening_test_f_lifecycle(client: AsyncClient, app, session_factory):
    """
    Test F (revised for T4 option B, 2026-12-04):
    1. Vague response to the single approved question
       → ownership remains UNKNOWN/PARTIALLY_SUPPORTED
       → NOT CONTRADICTED
       → session stops (no automatic follow-up question)
       → case returns to the recruiter
       → same secure token, no new Investigation, no second email
    (Former part 2, removed with automatic follow-ups:
       → ownership SUPPORTED
       → ScreeningSession COMPLETE
       → Investigation COMPLETE
       → Decision PROMISING)
    """
    await register_user(client, email="recruiter_f@example.com", organization_name="Adaptive Test Org")

    # Step counters for FakeProvider routing
    eval_call_count = 0
    judge_call_count = 0
    synth_call_count = 0

    class AdaptiveFlowFakeProvider(FakeProvider):
        async def complete_json(self, *, model, system, messages, json_schema, schema_name):
            nonlocal eval_call_count, judge_call_count, synth_call_count
            import json

            if schema_name == "UnderstandResult":
                return json.dumps({
                    "title": "Senior Backend Software Engineer",
                    "function_label": "Software Engineering",
                    "function_confidence": "known",
                    "seniority": "Senior",
                    "location": "Remote",
                    "summary": "Role requires independent ownership of production backend services.",
                    "requirements": [
                        {"name": "Independent Backend System Ownership", "importance": "must_have", "description": "Independent ownership of backend systems", "type": "experience", "reason": ""},
                        {"name": "Personal Ownership of Production Backend Services", "importance": "must_have", "description": "Personal ownership of production backend services", "type": "experience", "reason": ""},
                    ]
                })
            elif schema_name == "ExtractResult":
                # Initial resume extraction
                return json.dumps({
                    "candidate_name": "Rohan Test",
                    "candidate_name_source_span": "Rohan Mehta",
                    "candidate_function": "Software Engineering",
                    "candidate_function_source_spans": ["Backend Software Engineer"],
                    "spans": [
                        {
                            "requirement_name": "Independent Backend System Ownership",
                            "verbatim_text": "Built Python FastAPI services at CloudStack Labs",
                            "proposed_state": "partially_supported",
                        },
                        {
                            "requirement_name": "Personal Ownership of Production Backend Services",
                            "verbatim_text": "Deployed Docker services to AWS",
                            "proposed_state": "partially_supported",
                        }
                    ]
                })
            elif schema_name == "PlanScreeningResult":
                return json.dumps({
                    "purpose": "Assess candidate's experience with independent ownership of backend services.",
                    "first_question": "Can you describe a production backend service where you had end-to-end ownership?",
                    "reason": "Production ownership is an essential requirement not yet established by the resume."
                })
            elif schema_name == "PlanInvestigationResult":
                return json.dumps({
                    "investigate": True,
                    "reason": "Production ownership is an essential requirement not yet established by the resume.",
                    "target_requirement": "Independent Backend System Ownership",
                    "question": "Can you describe a production backend service where you had end-to-end ownership?"
                })
            elif schema_name == "ExtractScreeningEvidenceResult":
                eval_call_count += 1
                if eval_call_count == 1:
                    # Candidate's VAGUE response spans
                    return json.dumps({
                        "evidence_spans": [
                            {
                                "requirement_name": "Independent Backend System Ownership",
                                "verbatim_text": "I worked closely with other engineers on the system and contributed to its ongoing maintenance.",
                                "proposed_state": "partially_supported"
                            },
                            {
                                "requirement_name": "Personal Ownership of Production Backend Services",
                                "verbatim_text": "I also participated in production support when issues came up.",
                                "proposed_state": "partially_supported"
                            }
                        ],
                        "function_evidence": None,
                        "function_proposed_state": None,
                        "reasoning": "Candidate described collaboration and participation."
                    })
                else:
                    # Candidate's EXPLICIT OWNERSHIP response spans
                    return json.dumps({
                        "evidence_spans": [
                            {
                                "requirement_name": "Independent Backend System Ownership",
                                "verbatim_text": "I was personally accountable for the backend service from design through deployment and maintenance, while collaborating with platform and frontend engineers.",
                                "proposed_state": "supported"
                            },
                            {
                                "requirement_name": "Personal Ownership of Production Backend Services",
                                "verbatim_text": "I was the sole engineer responsible for the production architecture, release pipelines, and 24/7 on-call reliability.",
                                "proposed_state": "supported"
                            }
                        ],
                        "function_evidence": None,
                        "function_proposed_state": None,
                        "reasoning": "Candidate clearly demonstrated personal accountability and production ownership."
                    })
            elif schema_name == "FollowupResult":
                return json.dumps({
                    "should_continue": True,
                    "question": "Could you clarify your personal accountability and architecture ownership versus the responsibilities of your collaborators on that service?",
                    "reason": "Ownership remains ambiguous after mentioning collaboration."
                })
            elif schema_name == "JudgeResult":
                judge_call_count += 1
                if judge_call_count == 1:
                    # Initial evaluation: partially_supported
                    return json.dumps({
                        "candidate_function": "Software Engineering",
                        "target_function": "Software Engineering",
                        "function_match": "known_match",
                        "function_reason": "Verified",
                        "judgments": [
                            {
                                "requirement_name": "Independent Backend System Ownership",
                                "state": "partially_supported",
                                "reason": "Resume shows building backend services, but independent ownership is unclear.",
                                "unknowns": ["Did you have independent ownership?"],
                                "contradictions": []
                            },
                            {
                                "requirement_name": "Personal Ownership of Production Backend Services",
                                "state": "partially_supported",
                                "reason": "Resume shows deployment but not personal production ownership.",
                                "unknowns": ["Did you own production operations?"],
                                "contradictions": []
                            }
                        ]
                    })
                elif judge_call_count == 2:
                    # Re-evaluation 1 (after vague response):
                    # Simulate the flawed model trying to propose CONTRADICTED without a valid contract
                    return json.dumps({
                        "candidate_function": "Software Engineering",
                        "target_function": "Software Engineering",
                        "function_match": "known_match",
                        "function_reason": "Verified",
                        "judgments": [
                            {
                                "requirement_name": "Independent Backend System Ownership",
                                "state": "contradicted",  # Model mistakenly tries to claim contradicted
                                "reason": "Candidate worked closely with other engineers rather than owning it independently.",
                                "unknowns": [],
                                "contradictions": ["I worked closely with other engineers on the system and contributed to its ongoing maintenance."],
                                "ownership_contradiction": None  # No valid contract!
                            },
                            {
                                "requirement_name": "Personal Ownership of Production Backend Services",
                                "state": "contradicted",  # Model mistakenly tries to claim contradicted
                                "reason": "Candidate only participated in production support.",
                                "unknowns": [],
                                "contradictions": ["I also participated in production support when issues came up."],
                                "ownership_contradiction": None  # No valid contract!
                            }
                        ]
                    })
                else:
                    # Re-evaluation 2 (after explicit ownership response): SUPPORTED
                    return json.dumps({
                        "candidate_function": "Software Engineering",
                        "target_function": "Software Engineering",
                        "function_match": "known_match",
                        "function_reason": "Verified",
                        "judgments": [
                            {
                                "requirement_name": "Independent Backend System Ownership",
                                "state": "supported",
                                "reason": "Candidate was personally accountable for the backend service while collaborating with platform and frontend engineers.",
                                "unknowns": [],
                                "contradictions": []
                            },
                            {
                                "requirement_name": "Personal Ownership of Production Backend Services",
                                "state": "supported",
                                "reason": "Candidate was the sole engineer responsible for production architecture and 24/7 on-call reliability.",
                                "unknowns": [],
                                "contradictions": []
                            }
                        ]
                    })
            elif schema_name == "SynthesizeResult":
                synth_call_count += 1
                if synth_call_count == 1:
                    return json.dumps({
                        "decision_type": "needs_investigation",
                        "reason": "Backend ownership requires investigation.",
                        "next_action": "Screen candidate"
                    })
                else:
                    return json.dumps({
                        "decision_type": "promising",
                        "reason": "Ownership confirmed with explicit personal accountability.",
                        "next_action": "Move forward"
                    })
            return json.dumps({})

    custom_provider = AdaptiveFlowFakeProvider("gemini", {})
    custom_gateway = build_gateway(app.state.settings, {"gemini": custom_provider})
    app.dependency_overrides[get_llm] = lambda: custom_gateway

    goal = await client.post(
        "/v1/hiring-goals",
        json={"title": "Software Engineering", "description_raw": "Hire a backend engineer."},
    )
    goal_id = goal.json()["id"]

    async with session_factory() as session:
        from recruiter_ai.domain.models.hiring import HiringGoal, Role
        from sqlalchemy import select
        goal_record = await session.get(HiringGoal, goal_id)
        goal_record.status = "published"
        
        role = (await session.execute(select(Role).where(Role.hiring_goal_id == goal_id))).scalar_one()
        role.function_label = "Software Engineering"
        role.function_confidence = "known"
        
        from recruiter_ai.domain.models.hiring import Requirement
        from uuid import uuid4
        req1 = Requirement(
            id=uuid4(),
            stable_id=uuid4(),
            organization_id=goal_record.organization_id,
            hiring_goal_id=goal_id,
            version=1,
            name="Independent Backend System Ownership",
            description="Desc",
            importance="must_have",
            type="skill",
            source="recruiter",
            confirmation_state="confirmed"
        )
        req2 = Requirement(
            id=uuid4(),
            stable_id=uuid4(),
            organization_id=goal_record.organization_id,
            hiring_goal_id=goal_id,
            version=1,
            name="Personal Ownership of Production Backend Services",
            description="Desc",
            importance="must_have",
            type="skill",
            source="recruiter",
            confirmation_state="confirmed"
        )
        session.add_all([req1, req2])
        
        await session.commit()

    person = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": "Rohan Mehta", "email": "rohan@example.com"},
    )
    app_id = person.json()["application_id"]

    from recruiter_ai.domain.models.evidence import ResumeArtifact
    from uuid import UUID

    async with session_factory() as session:
        application = await session.get(CandidateApplication, app_id)
        org_id = application.organization_id

        resume = ResumeArtifact(
            id=uuid4(),
            organization_id=application.organization_id,
            candidate_id=application.candidate_id,
            application_id=application.id,
            s3_key="s3://fake/rohan.pdf",
            content_sha256="fake_sha",
            mime_type="application/pdf",
            parse_status="completed",
            extracted_text="Rohan Mehta\nBackend Software Engineer\n\nBuilt and maintained Python/FastAPI backend services for a SaaS platform. Deployed services using AWS and Docker.",
        )
        session.add(resume)
        await session.flush()
        application.resume_id = resume.id

        from recruiter_ai.domain.models.evidence import CandidateEvidence
        from datetime import datetime, UTC
        

        run = TwinRun(
            id=uuid4(),
            organization_id=application.organization_id,
            application_id=application.id,
            status="running",
            runtime_version="v1",
            model_config_version="v1",
            prompt_version="v1",
            context_snapshot={},
            steps=[],
        )
        session.add(run)
        await session.flush()

        job = CandidateProcessingJob(
            id=uuid4(),
            organization_id=application.organization_id,
            hiring_goal_id=UUID(goal_id),
            application_id=application.id,
            resume_artifact_id=resume.id,
            twin_run_id=run.id,
            status="queued",
            current_stage="parsed",
        )
        session.add(job)
        await session.commit()
        job_id = job.id

    # ─── 1. Run Initial Evaluation (Resume Extraction -> Judging -> Synthesize -> Investigation) ───
    await process_candidate_job(session_factory, custom_gateway, EmbeddingGateway(provider=FakeEmbeddingProvider(), model='fake'), job_id, arq_pool=MockArqPool())

    async with session_factory() as session:
        inv = (await session.execute(
            select(Investigation).where(Investigation.application_id == app_id)
        )).scalars().first()
        assert inv is not None, "Investigation should exist"
        assert inv.status == InvestigationStatus.WAITING.value

        session_res = (await session.execute(
            select(ScreeningSession).where(ScreeningSession.application_id == app_id)
        )).scalars().first()
        assert session_res is not None, "ScreeningSession should exist"
        assert session_res.current_question_index == 0
        assert session_res.max_questions == 1, "T4: new sessions ask exactly one question"
        original_session_id = session_res.id
        original_inv_id = inv.id

        # First question was created
        questions = (await session.execute(
            select(ScreeningQuestion).where(ScreeningQuestion.screening_session_id == session_res.id)
        )).scalars().all()
        assert len(questions) == 1
        q0 = questions[0]
        assert q0.question_index == 0

        # Communications count
        comms = (await session.execute(
            select(InvestigationCommunication).where(InvestigationCommunication.investigation_id == inv.id)
        )).scalars().all()
        assert len(comms) == 1
        original_secure_token = comms[0].secure_token_hash

    # ─── 2. Candidate submits Vague Response (Test F Part 1) ───
    vague_response_text = (
        "I worked on a Python/FastAPI backend service at CloudStack Labs. "
        "I helped build APIs and backend functionality, worked with PostgreSQL, "
        "and was involved in deploying the service to AWS using Docker. "
        "I also participated in production support when issues came up. "
        "I worked closely with other engineers on the system and contributed to its ongoing maintenance."
    )

    async with session_factory() as session:
        screening_session = (await session.execute(
            select(ScreeningSession).where(ScreeningSession.id == original_session_id)
        )).scalars().first()
        q0 = (await session.execute(
            select(ScreeningQuestion).where(
                ScreeningQuestion.screening_session_id == original_session_id,
                ScreeningQuestion.question_index == 0
            )
        )).scalars().first()

        resp = CandidateScreeningResponse(
            id=uuid4(),
            investigation_id=original_inv_id,
            application_id=app_id,
            response_text=vague_response_text,
        )
        session.add(resp)

        screening_resp = ScreeningResponse(
            id=uuid4(),
            screening_question_id=q0.id,
            screening_session_id=original_session_id,
            organization_id=screening_session.organization_id,
            application_id=app_id,
            response_text=vague_response_text,
        )
        session.add(screening_resp)
        screening_session.status = ScreeningSessionStatus.ACTIVE.value
        # Simulate a session created before T4 (old default of 5 questions):
        # the server-side cap must still prevent any automatic follow-up.
        screening_session.max_questions = 5

        job = await session.get(CandidateProcessingJob, job_id)
        job.status = ProcessingJobStatus.QUEUED.value
        job.current_stage = "evaluating_response"
        await session.commit()

    # Process evaluation of vague response
    await process_candidate_job(session_factory, custom_gateway, EmbeddingGateway(provider=FakeEmbeddingProvider(), model='fake'), job_id, arq_pool=MockArqPool())

    # ─── 3. Assert Vague Response invariants ───
    # T4 (G-04, product decision "option B", 2026-12-04): a screening session asks
    # exactly one recruiter-approved question. The former Part 2 (automatic
    # follow-up question + second answer) is no longer a product behaviour, so an
    # inconclusive answer must return the case to the recruiter instead.
    async with session_factory() as session:
        # Check judgments: ownership must NOT be CONTRADICTED!
        from recruiter_ai.domain.repositories import TenantRepository
        repo = TenantRepository(session, org_id)
        judgments = await repo.get_judgments(app_id)
        for j in judgments:
            assert j.state != EvidenceState.CONTRADICTED.value, (
                f"Requirement {j.requirement_id} was incorrectly marked CONTRADICTED!"
            )
            assert j.state in (EvidenceState.PARTIALLY_SUPPORTED.value, EvidenceState.UNKNOWN.value)

        session_res = (await session.execute(
            select(ScreeningSession).where(ScreeningSession.id == original_session_id)
        )).scalars().first()
        assert session_res.status == ScreeningSessionStatus.ABANDONED.value, (
            f"Session must stop after the single approved question, got {session_res.status}"
        )

        # No automatic follow-up question.
        questions = (await session.execute(
            select(ScreeningQuestion).where(ScreeningQuestion.screening_session_id == original_session_id)
        )).scalars().all()
        assert len(questions) == 1, "No follow-up question may be generated"

        # The case is back with the recruiter: an open attention item and a HOLD
        # decision (lane 5). The post-screening re-judgment resets `waiting_for`,
        # as it already did before T4.
        latest = (await session.execute(
            select(Decision).where(Decision.application_id == app_id).order_by(Decision.created_at.desc())
        )).scalars().first()
        assert latest.lane == "5" and latest.decision_type == "hold", (latest.lane, latest.decision_type)
        from recruiter_ai.domain.models.attention import AttentionItem
        open_items = (await session.execute(
            select(AttentionItem).where(AttentionItem.application_id == app_id, AttentionItem.status == "open")
        )).scalars().all()
        assert any("did not settle every must-have" in (i.context or {}).get("description", "") for i in open_items)

        # Exactly 1 Investigation and 1 communication; same token.
        all_invs = (await session.execute(
            select(Investigation).where(Investigation.application_id == app_id)
        )).scalars().all()
        assert len(all_invs) == 1, "Expected exactly 1 Investigation"
        comms = (await session.execute(
            select(InvestigationCommunication).where(InvestigationCommunication.investigation_id == original_inv_id)
        )).scalars().all()
        assert len(comms) == 1, "Expected no second email"
        assert comms[0].secure_token_hash == original_secure_token
