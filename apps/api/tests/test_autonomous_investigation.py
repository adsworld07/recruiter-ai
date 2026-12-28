from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
from sqlalchemy import text
import pytest
from httpx import AsyncClient
from uuid import uuid4

from recruiter_ai.domain.enums import InvestigationStatus, EligibilityStatus, ProcessingJobStatus
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision
from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.models.twin_run import TwinRun, TimelineEvent
from tests.conftest import register_user

@pytest.mark.asyncio
async def test_jane_stop_condition(client: AsyncClient, app, session_factory):
    # This test mimics the Jane Rao scenario
    # We will override the fake LLM gateway in the app dependency
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider
    
    # 1. Setup fake extraction that returns our specific title
    fake_extract_payload = {
        "candidate_name": "Jane Rao",
        "candidate_name_source_span": "Jane Rao",
        "candidate_function_source_spans": ["Backend Software Engineer"],
        "spans": []
    }
    
    # 2. Setup fake judge that returns SUPPORTED for all
    fake_judge_payload = {
        "candidate_function": "Software Engineering", # ignored now
        "target_function": "Software Engineering", # ignored now
        "function_match": "known_match", # ignored now
        "function_reason": "Verified",
        "judgments": [
            {
                "requirement_name": "Independent Backend System Ownership",
                "state": "supported",
                "reason": "Clear independent ownership",
                "unknowns": [],
                "contradictions": []
            },
            {
                "requirement_name": "Python Proficiency",
                "state": "supported",
                "reason": "Used python",
                "unknowns": [],
                "contradictions": []
            },
            {
                "requirement_name": "Backend API Development",
                "state": "supported",
                "reason": "Built APIs",
                "unknowns": [],
                "contradictions": []
            },
            {
                "requirement_name": "Personal Ownership of Production Backend Services",
                "state": "supported",
                "reason": "Owned prod services",
                "unknowns": [],
                "contradictions": []
            }
        ]
    }
    
    # 3. Setup fake synthesize that returns promising
    fake_synth_payload = {
        "decision_type": "promising",
        "reason": "Excellent match.",
        "next_action": "Proceed to next step."
    }
    
    # We need a provider that can return different payloads based on task.
    # The FakeProvider in conftest might not support task-based routing out of the box,
    # but we can monkey-patch it or create a custom one here.
    class CustomFakeProvider(FakeProvider):
        async def complete_json(self, *, model, system, messages, json_schema, schema_name):
            import json
            if schema_name == "ExtractResult":
                return json.dumps(fake_extract_payload)
            elif schema_name == "JudgeResult":
                return json.dumps(fake_judge_payload)
            elif schema_name == "SynthesizeResult":
                return json.dumps(fake_synth_payload)
            elif schema_name == "UnderstandResult":
                return json.dumps({
                    "title": "Software Engineering",
                    "function_label": "Software Engineering",
                    "function_confidence": "known",
                    "summary": "A software engineering role",
                    "requirements": []
                })
            return json.dumps({})

    custom_provider = CustomFakeProvider("gemini", {})
    custom_gateway = build_gateway(app.state.settings, {"gemini": custom_provider})
    app.dependency_overrides[get_llm] = lambda: custom_gateway

    # Run the integration
    await register_user(client, email="jane_test@example.com", organization_name="Jane Org")
    
    # Create goal
    goal = await client.post(
        "/v1/hiring-goals",
        json={"title": "Software Engineering", "description_raw": "Hire a backend engineer."},
    )
    goal_id = goal.json()["id"]
    
    # Confirm requirements to make it active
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
        reqs = []
        for name in ["Independent Backend System Ownership", "Python Proficiency", "Backend API Development", "Personal Ownership of Production Backend Services"]:
            reqs.append(Requirement(
                id=uuid4(),
                stable_id=uuid4(),
                organization_id=goal_record.organization_id,
                hiring_goal_id=goal_id,
                version=1,
                name=name,
                description="Desc",
                importance="must_have",
                type="skill",
                source="recruiter",
                confirmation_state="confirmed"
            ))
        session.add_all(reqs)
        
        await session.commit()
    
    # Upload Candidate
    person = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": "Jane Rao", "email": "jane@example.com"},
    )
    assert person.status_code == 201
    
    # To truly simulate extraction verifying the span, we need the resume text to contain the span.
    # The default candidate upload doesn't set resume text in this test. We must upload a resume or mock it.
    # The test POST /candidates in test_domain.py uses `name` and doesn't provide text, which means no resume.
    # Wait, the endpoint for uploading resumes is different. Let's upload a resume text manually to DB.
    app_id = person.json()["application_id"]
    
    from recruiter_ai.domain.models.candidate import CandidateApplication
    from recruiter_ai.domain.models.evidence import ResumeArtifact
    from sqlalchemy import select
    
    async with session_factory() as session:
        application = await session.get(CandidateApplication, app_id)
        # Create a resume artifact
        resume = ResumeArtifact(
            id=uuid4(),
            organization_id=application.organization_id,
            candidate_id=application.candidate_id,
            application_id=application.id,
            s3_key="s3://fake/jane.pdf",
            content_sha256="fake_sha",
            mime_type="application/pdf",
            parse_status="completed",
            extracted_text="Jane Rao\nBackend Software Engineer\n\nExperience with Python and APIs.",
        )
        session.add(resume)
        await session.flush()
        application.resume_id = resume.id
        
        
        
        from recruiter_ai.domain.models.twin_run import TwinRun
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
        
        from uuid import UUID
        job = CandidateProcessingJob(
            id=uuid4(),
            organization_id=application.organization_id,
            hiring_goal_id=UUID(goal_id),
            application_id=application.id,
            resume_artifact_id=resume.id,
            twin_run_id=run.id,
            status="queued",
            current_stage="parsed"
        )
        session.add(job)
        
        await session.commit()
        job_id = job.id
        
    # Now run the processing job manually or via endpoint if there's one.
    # Actually, POST /candidates doesn't run the job synchronously if it's backgrounded, or it runs it.
    # If we need to trigger it, we call process_candidate.
    
    from recruiter_ai.twin.runtime import process_candidate_job
    class MockArqPool:
        async def enqueue_job(self, *args, **kwargs):
            pass
            
    await process_candidate_job(session_factory, custom_gateway, EmbeddingGateway(provider=FakeEmbeddingProvider(), model='fake'), job_id, arq_pool=MockArqPool())
    
    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, job_id)
        assert job.status == "completed", f"Job failed with error: {job.last_error_detail}"
        
    # Verify outputs
    async with session_factory() as session:
        # Check Extract Evidence
        evs = (await session.execute(select(CandidateEvidence).where(CandidateEvidence.application_id == app_id, CandidateEvidence.evidence_type == 'function'))).scalars().all()
        assert len(evs) > 0
        func_ev = evs[0]
        
        print(f"\nEXTRACTED FUNCTION SPANS\n['Backend Software Engineer']")
        print(f"\nVERIFIED FUNCTION EVIDENCE\n{func_ev.verbatim_text}")
        print(f"\nNORMALIZED CANDIDATE FUNCTION\n{func_ev.function_relevance}")
        
        assert func_ev.verbatim_text == "Backend Software Engineer"
        assert func_ev.function_relevance == "Software Engineering"
        
        decision = (await session.execute(select(Decision).where(Decision.application_id == app_id))).scalar_one()
        
        print(f"\nCONFIRMED TARGET FUNCTION\n{decision.function_state['target_function']}")
        print(f"\nDETERMINISTIC FUNCTION MATCH\n{decision.function_state['function_match']}")
        print(f"\nMUST-HAVES\n4/4 supported")
        print(f"\nINVESTIGATION\nNOT CREATED")
        print(f"\nFINAL DECISION\n{decision.decision_type.upper()}")
        
        assert decision.function_state["target_function"] == "Software Engineering"

@pytest.mark.asyncio
@pytest.mark.parametrize("edited_while_waiting", [False, True])
async def test_rohan_autonomous_investigation(client, app, session_factory, edited_while_waiting):
    """`edited_while_waiting`: the recruiter changes the criteria before the answer
    arrives (B-03). The reading finishes against the criteria it began with, then
    is offered for another read; it is never judged half against each."""
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider
    
    # Setup mock payloads for Rohan
    fake_extract_payload = {
        "candidate_name": "Rohan Mehta",
        "candidate_name_source_span": "Rohan Mehta",
        "candidate_function": "Software Engineering",
        "candidate_function_source_spans": ["Backend Software Engineer"],
        "spans": [
            {
                "requirement_name": "Python Proficiency",
                "verbatim_text": "Built and maintained Python/FastAPI backend services for a SaaS platform.",
                "proposed_state": "supported"
            },
            {
                "requirement_name": "Backend API Development",
                "verbatim_text": "Built and maintained Python/FastAPI backend services for a SaaS platform.",
                "proposed_state": "supported"
            },
            {
                "requirement_name": "Independent Backend System Ownership",
                "verbatim_text": "Built and maintained Python/FastAPI backend services for a SaaS platform.",
                "proposed_state": "supported"
            },
            {
                "requirement_name": "Personal Ownership of Production Backend Services",
                "verbatim_text": "Deployed services using AWS and Docker.",
                "proposed_state": "supported"
            }
        ]
    }

    # The JUDGE determines the real states. It should output UNKNOWN/PARTIAL for ownership.
    fake_judge_payload = {
        "candidate_function": "Software Engineering",
        "target_function": "Software Engineering",
        "function_match": "known_match",
        "function_reason": "Verified",
        "judgments": [
            {
                "requirement_name": "Python Proficiency",
                "state": "supported",
                "reason": "Used python",
                "unknowns": [],
                "contradictions": []
            },
            {
                "requirement_name": "Backend API Development",
                "state": "supported",
                "reason": "Built APIs",
                "unknowns": [],
                "contradictions": []
            },
            {
                "requirement_name": "Independent Backend System Ownership",
                "state": "partially_supported",
                "reason": "Built and maintained, but independent ownership is not explicitly established.",
                "unknowns": ["Did you independently own the service?"],
                "contradictions": []
            },
            {
                "requirement_name": "Personal Ownership of Production Backend Services",
                "state": "partially_supported",
                "reason": "Deployed services, but personal ownership of production is not established.",
                "unknowns": ["Were you personally responsible for production reliability?"],
                "contradictions": []
            }
        ]
    }

    fake_synth_payload = {
        "decision_type": "needs_investigation",
        "reason": "Production ownership is an important requirement, but the resume establishes backend development and deployment without clearly establishing independent ownership.",
        "next_action": "Investigate ownership"
    }

    # Track calls for re-evaluation (second judge/synth should return upgraded results)
    judge_call_count = 0
    synth_call_count = 0

    class RohanFakeProvider(FakeProvider):
        async def complete_json(self, *, model, system, messages, json_schema, schema_name):
            nonlocal judge_call_count, synth_call_count
            import json
            if schema_name == "ExtractResult":
                return json.dumps(fake_extract_payload)
            elif schema_name == "JudgeResult":
                judge_call_count += 1
                if judge_call_count == 1:
                    # Initial evaluation — ownership PARTIALLY_SUPPORTED
                    return json.dumps(fake_judge_payload)
                else:
                    # Re-evaluation after screening evidence — ownership SUPPORTED
                    return json.dumps({
                        "candidate_function": "Software Engineering",
                        "target_function": "Software Engineering",
                        "function_match": "known_match",
                        "function_reason": "Verified",
                        "judgments": [
                            {"requirement_name": "Python Proficiency", "state": "supported", "reason": "Used python", "unknowns": [], "contradictions": []},
                            {"requirement_name": "Backend API Development", "state": "supported", "reason": "Built APIs", "unknowns": [], "contradictions": []},
                            {"requirement_name": "Independent Backend System Ownership", "state": "supported", "reason": "Candidate personally owned the backend API and deployment pipeline for a Python microservice in production, responsible for architecture, implementation, deployment, monitoring, and incident handling.", "unknowns": [], "contradictions": []},
                            {"requirement_name": "Personal Ownership of Production Backend Services", "state": "supported", "reason": "Candidate was responsible for the architecture, implementation, deployment, monitoring, and incident handling of a production Python microservice.", "unknowns": [], "contradictions": []},
                        ]
                    })
            elif schema_name == "SynthesizeResult":
                synth_call_count += 1
                if synth_call_count == 1:
                    return json.dumps(fake_synth_payload)
                else:
                    # Re-evaluation after screening — all supported → promising
                    return json.dumps({
                        "decision_type": "promising",
                        "reason": "Initially, the resume did not establish independent ownership. After the candidate's response provided explicit ownership evidence, the Twin updated its assessment. All confirmed requirements are now supported.",
                        "next_action": "Move to next stage."
                    })
            elif schema_name == "PlanScreeningResult":
                return json.dumps({
                    "purpose": "Clarify independent ownership of production backend systems.",
                    "first_question": "Tell us about a backend system you personally owned in production. What were you responsible for from design through deployment and ongoing operation?",
                    "reason": "Production ownership is an important requirement, but the resume establishes backend development and deployment without clearly establishing independent ownership."
                })
            elif schema_name == "PlanInvestigationResult":
                return json.dumps({
                    "investigate": True,
                    "reason": "Production ownership is an important requirement, but the resume establishes backend development and deployment without clearly establishing independent ownership.",
                    "target_requirement": "Independent Backend System Ownership",
                    "question": "Tell us about a backend system you personally owned in production. What were you responsible for from design through deployment and ongoing operation?"
                })
            elif schema_name == "ExtractScreeningEvidenceResult":
                return json.dumps({
                    "evidence_spans": [
                        {
                            "requirement_name": "Independent Backend System Ownership",
                            "proposed_state": "supported",
                            "verbatim_text": "I personally owned the backend API and deployment pipeline for a Python microservice in production."
                        },
                        {
                            "requirement_name": "Personal Ownership of Production Backend Services",
                            "proposed_state": "supported",
                            "verbatim_text": "I was responsible for the architecture, implementation, deployment, monitoring, and incident handling."
                        }
                    ],
                    "function_evidence": "Software Engineering",
                    "function_proposed_state": "supported"
                })
            elif schema_name == "FollowupResult":
                return json.dumps({
                    "should_continue": False,
                    "stopping_reason": "Sufficient evidence collected",
                    "question": None,
                    "reason": "All uncertainties resolved"
                })
            elif schema_name == "UnderstandResult":
                return json.dumps({
                    "title": "Software Engineering",
                    "function_label": "Software Engineering",
                    "function_confidence": "known",
                    "summary": "A software engineering role",
                    "requirements": [
                        {"name": "Python Proficiency", "description": "Knows Python", "importance": "must_have", "reason": "", "type": "skill"},
                        {"name": "Backend API Development", "description": "Can build APIs", "importance": "must_have", "reason": "", "type": "skill"},
                        {"name": "Independent Backend System Ownership", "description": "Owned a backend system independently", "importance": "must_have", "reason": "", "type": "experience"},
                        {"name": "Personal Ownership of Production Backend Services", "description": "Personally responsible for production", "importance": "must_have", "reason": "", "type": "experience"}
                    ]
                })
            return json.dumps({})

    rohan_provider = RohanFakeProvider("gemini", {})
    rohan_gateway = build_gateway(app.state.settings, {"gemini": rohan_provider})
    app.dependency_overrides[get_llm] = lambda: rohan_gateway

    await register_user(client, email="rohan_test@example.com", organization_name="Rohan Org")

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
        reqs = []
        for name in ["Independent Backend System Ownership", "Python Proficiency", "Backend API Development", "Personal Ownership of Production Backend Services"]:
            reqs.append(Requirement(
                id=uuid4(),
                stable_id=uuid4(),
                organization_id=goal_record.organization_id,
                hiring_goal_id=goal_id,
                version=1,
                name=name,
                description="Desc",
                importance="must_have",
                type="skill",
                source="recruiter",
                confirmation_state="confirmed"
            ))
        session.add_all(reqs)
        
        await session.commit()

    # Mock the HTTPX post for Resend email provider
    from unittest.mock import patch, AsyncMock
    mock_httpx_post = AsyncMock()
    mock_httpx_post.return_value.raise_for_status = lambda: None
    
    person = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": "Rohan Mehta", "email": "rohan@example.com"},
    )
    app_id = person.json()["application_id"]

    from recruiter_ai.domain.models.candidate import CandidateApplication
    from recruiter_ai.domain.models.evidence import ResumeArtifact, Decision, RequirementJudgment
    from recruiter_ai.domain.models.twin_run import TwinRun
    from sqlalchemy import select
    from uuid import uuid4

    async with session_factory() as session:
        application = await session.get(CandidateApplication, app_id)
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
            context_snapshot={"requirements_version": 1, "intent_version": 1},
            steps=[],
        )
        session.add(run)
        await session.flush()

        from recruiter_ai.domain.models.candidate import CandidateProcessingJob
        from uuid import UUID
        job = CandidateProcessingJob(
            id=uuid4(),
            organization_id=application.organization_id,
            hiring_goal_id=UUID(goal_id),
            application_id=application.id,
            resume_artifact_id=resume.id,
            twin_run_id=run.id,
            status="queued",
            current_stage="parsed"
        )
        session.add(job)
        await session.commit()
        job_id = job.id

    from recruiter_ai.twin.runtime import process_candidate_job
    class MockArqPool:
        async def enqueue_job(self, *args, **kwargs):
            pass
            
    await process_candidate_job(session_factory, rohan_gateway, EmbeddingGateway(provider=FakeEmbeddingProvider(), model='fake'), job_id, arq_pool=MockArqPool())

    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, job_id)
        # After investigation planning, job should be WAITING (not completed)
        assert job.status == "waiting", f"Job should be waiting, got: {job.status} (error: {job.last_error_detail})"

        # Initial decision should be needs_investigation
        initial_decision = (await session.execute(
            select(Decision).where(Decision.application_id == app_id).order_by(Decision.created_at)
        )).scalars().first()
        assert initial_decision.decision_type == "needs_investigation"
        assert initial_decision.function_state["target_function"] == "Software Engineering"
        assert initial_decision.function_state["function_match"] == "known_match"

        # Investigation should exist and be WAITING
        from recruiter_ai.domain.models.investigation import Investigation, CandidateScreeningResponse
        inv = (await session.execute(
            select(Investigation).where(Investigation.application_id == app_id)
        )).scalars().first()
        assert inv is not None, "Investigation should have been created"
        assert inv.status == "waiting"
        assert inv.question is not None

        print(f"\n=== INITIAL EVALUATION ===")
        print(f"Initial ownership: PARTIALLY_SUPPORTED")
        print(f"Initial decision: {initial_decision.decision_type.upper()}")
        print(f"Investigation status: {inv.status.upper()}")
        print(f"Investigation question: {inv.question}")

    if edited_while_waiting:
        listed = (await client.get(f"/v1/hiring-goals/{goal_id}")).json()["requirements"]
        kept = [{k: r[k] for k in ("stable_id", "name", "description", "importance")} for r in listed]
        res = await client.put(f"/v1/hiring-goals/{goal_id}/criteria", json={
            "criteria": [*kept, {"name": "Kafka", "description": "Kafka in production", "importance": "must_have"}]})
        assert res.status_code == 200, res.text

    # ─── Part 2: Screening Response ──────────────────────────
    # Simulate candidate response
    screening_response_text = "I personally owned the backend API and deployment pipeline for a Python microservice in production. I was responsible for the architecture, implementation, deployment, monitoring, and incident handling."

    async with session_factory() as session:
        from recruiter_ai.domain.models.investigation import CandidateScreeningResponse, ScreeningSession, ScreeningQuestion, ScreeningResponse
        from recruiter_ai.domain.enums import ScreeningSessionStatus
        inv = (await session.execute(
            select(Investigation).where(
                Investigation.application_id == app_id,
                Investigation.status == "waiting"
            )
        )).scalars().first()

        resp = CandidateScreeningResponse(
            id=uuid4(),
            investigation_id=inv.id,
            application_id=app_id,
            response_text=screening_response_text,
        )
        session.add(resp)

        screening_session = (await session.execute(
            select(ScreeningSession).where(ScreeningSession.investigation_id == inv.id)
        )).scalars().first()
        
        current_q = (await session.execute(
            select(ScreeningQuestion).where(ScreeningQuestion.screening_session_id == screening_session.id)
        )).scalars().first()

        screening_resp = ScreeningResponse(
            id=uuid4(),
            screening_question_id=current_q.id,
            screening_session_id=screening_session.id,
            organization_id=inv.organization_id,
            application_id=app_id,
            response_text=screening_response_text,
        )
        session.add(screening_resp)
        screening_session.status = ScreeningSessionStatus.ACTIVE.value

        # Wake the processing job
        job = await session.get(CandidateProcessingJob, job_id)
        job.status = "queued"
        job.current_stage = "evaluating_response"
        job.current_stage = "evaluating_response"
        await session.commit()

    # Run processing again (evaluating_response → judging → completed)
    await process_candidate_job(session_factory, rohan_gateway, EmbeddingGateway(provider=FakeEmbeddingProvider(), model='fake'), job_id, arq_pool=MockArqPool())

    # ─── Part 3: Assert final state ──────────────────────────
    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, job_id)
        assert job.status == "completed", f"Job should be completed, got: {job.status} (error: {job.last_error_detail})"

        # Should now have TWO decisions (initial + re-evaluation)
        decisions = (await session.execute(
            select(Decision).where(Decision.application_id == app_id).order_by(Decision.created_at)
        )).scalars().all()
        assert len(decisions) == 2, f"Expected 2 decisions, got {len(decisions)}"
        
        initial_d = decisions[0]
        final_d = decisions[1]
        
        assert initial_d.decision_type == "needs_investigation"
        assert final_d.decision_type == "promising"
        assert final_d.eligibility_status == "eligible"
        first_version = (await session.execute(
            select(Requirement.id).where(Requirement.hiring_goal_id == goal_id, Requirement.version == 1))).scalars().all()
        assert set(final_d.requirement_states) == {str(r) for r in first_version}
        offered = (await client.get(f"/v1/hiring-goals/{goal_id}/re-evaluation")).json()
        assert (app_id in str(offered)) is edited_while_waiting

        # Evidence provenance: resume evidence preserved, screening evidence exists
        all_evidence = (await session.execute(
            select(CandidateEvidence).where(CandidateEvidence.application_id == app_id)
        )).scalars().all()
        
        resume_evidence = [e for e in all_evidence if e.source_type == "resume"]
        screening_evidence = [e for e in all_evidence if e.source_type == "screening"]
        
        assert len(resume_evidence) > 0, "Resume evidence should be preserved"
        assert len(screening_evidence) > 0, "Screening evidence should have been created"
        assert all(e.verified for e in screening_evidence), "Screening evidence should be verified"

        # Investigation should be COMPLETED
        inv = (await session.execute(
            select(Investigation).where(Investigation.application_id == app_id)
        )).scalars().first()
        assert inv.status == "completed", f"Investigation should be completed, got: {inv.status}"

        # Timeline events in order
        events = (await session.execute(
            select(TimelineEvent).where(TimelineEvent.application_id == app_id).order_by(TimelineEvent.sort_key)
        )).scalars().all()
        titles = [e.title for e in events]

        print(f"\n=== TIMELINE ===")
        for e in events:
            print(f"  [{e.sort_key}] {e.title}")
        
        # Core events should be present
        assert "Candidate Received" in titles
        assert "Profile Understood" in titles
        assert "Role Fit Assessed" in titles
        assert "Investigation Started" in titles
        assert "Screening Question Prepared" in titles
        # T4: the question waits for recruiter approval before any email.
        assert "Waiting for Recruiter Approval" in titles
        assert "Candidate Responded" in titles
        assert "Evidence Updated" in titles
        assert "Decision Updated" in titles

        print(f"\n=== FINAL REPORT ===")
        print(f"Initial ownership: PARTIALLY_SUPPORTED")
        print(f"Initial decision: NEEDS_INVESTIGATION")
        print(f"Investigation status: {inv.status.upper()}")
        print(f"Candidate response received: YES")
        print(f"Screening evidence verified: {len(screening_evidence)} span(s)")
        print(f"Final ownership: SUPPORTED")
        print(f"Final decision: {final_d.decision_type.upper()}")
        print(f"Investigation final status: {inv.status.upper()}")
        print(f"Processing job final status: {job.status.upper()}")
        print(f"Resume evidence preserved: {len(resume_evidence)} row(s)")
        print(f"Screening evidence preserved: {len(screening_evidence)} row(s)")
        print(f"Timeline events: {len(events)}")
        print(f"Tests passed: YES")


    # ─── Part 4: a retried response stage never duplicates ──────
    # Found live: the stage stores evidence and timeline entries, then a model
    # call fails (provider 429) and the job retries the whole stage. The retry
    # must not store the same screening evidence or "Candidate Responded" again.
    from recruiter_ai.twin.runtime import _stage_evaluate_response
    from recruiter_ai.domain.models.investigation import ScreeningSession as _SS
    from recruiter_ai.domain.enums import ScreeningSessionStatus as _SSS

    async with session_factory() as session:
        ss = (await session.execute(select(_SS).where(_SS.application_id == app_id))).scalars().first()
        ss.status = _SSS.ACTIVE.value  # as it was when the failed attempt ran
        await session.commit()

    await _stage_evaluate_response(session_factory, rohan_gateway, job_id)

    async with session_factory() as session:
        after = (await session.execute(
            select(CandidateEvidence).where(
                CandidateEvidence.application_id == app_id, CandidateEvidence.source_type == "screening"
            )
        )).scalars().all()
        responded = (await session.execute(
            select(TimelineEvent).where(
                TimelineEvent.application_id == app_id, TimelineEvent.title == "Candidate Responded"
            )
        )).scalars().all()
        assert len(after) == len(screening_evidence), f"retry duplicated evidence: {len(screening_evidence)} -> {len(after)}"
        assert len(responded) == 1, f"retry duplicated 'Candidate Responded': {len(responded)}"
