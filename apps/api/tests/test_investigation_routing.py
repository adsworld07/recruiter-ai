from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
from sqlalchemy import text
import pytest
from httpx import AsyncClient
from uuid import uuid4
from sqlalchemy import select

from recruiter_ai.domain.enums import InvestigationTargetType
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision
from recruiter_ai.domain.models.candidate import CandidateProcessingJob, CandidateApplication
from recruiter_ai.domain.models.twin_run import TwinRun, TimelineEvent
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.investigation import Investigation
from tests.conftest import register_user

async def run_investigation_scenario(client, app, session_factory, judge_payload, plan_payload):
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider
    
    is_fn_match = judge_payload.get("function_match") == "known_match"
    fake_extract_payload = {
        "candidate_name": "Test Candidate",
        "candidate_name_source_span": "Test Candidate",
        "candidate_function": "Software Engineering" if is_fn_match else "Unknown",
        "candidate_function_source_spans": ["Software Engineer"] if is_fn_match else [],
        "spans": []
    }
    
    class ScenarioFakeProvider(FakeProvider):
        async def complete_json(self, *, model, system, messages, json_schema, schema_name):
            import json
            if schema_name == "ExtractResult":
                return json.dumps(fake_extract_payload)
            elif schema_name == "JudgeResult":
                return json.dumps(judge_payload)
            elif schema_name == "SynthesizeResult":
                # We can determine synth based on judge payload
                decision = "needs_investigation"
                if judge_payload["function_match"] in ["unknown", "uncertain"]:
                    pass
                elif any(j["state"] in ["unknown", "partially_supported", "not_assessable"] for j in judge_payload["judgments"]):
                    pass
                else:
                    decision = "promising"
                return json.dumps({
                    "decision_type": decision,
                    "reason": "mock reason",
                    "next_action": "mock action"
                })
            elif schema_name == "PlanScreeningResult":
                if not plan_payload.get("investigate", True):
                    return json.dumps({
                        "purpose": plan_payload.get("reason", "No viable screening"),
                        "first_question": None,
                        "reason": plan_payload.get("reason", "Cannot investigate")
                    })
                return json.dumps({
                    "purpose": plan_payload.get("reason", "Investigate uncertainty"),
                    "first_question": plan_payload.get("question", "What is your role?"),
                    "reason": plan_payload.get("reason", "Investigate uncertainty")
                })
            elif schema_name == "PlanInvestigationResult":
                return json.dumps(plan_payload)
            elif schema_name == "UnderstandResult":
                return json.dumps({
                    "title": "Software Engineering",
                    "function_label": "Software Engineering",
                    "function_confidence": "known",
                    "summary": "A software engineering role",
                    "requirements": [
                        {
                            "name": "Requirement 1",
                            "description": "Test requirement",
                            "importance": "must_have",
                            "reason": "",
                            "type": "skill"
                        }
                    ]
                })
            return json.dumps({})
            
    custom_provider = ScenarioFakeProvider("gemini", {})
    custom_gateway = build_gateway(app.state.settings, {"gemini": custom_provider})
    app.dependency_overrides[get_llm] = lambda: custom_gateway
    
    await register_user(client, email="test_inv@example.com", organization_name="Test Org")
    goal = await client.post("/v1/hiring-goals", json={"title": "Software Engineering", "description_raw": "Hire an engineer."})
    goal_id = goal.json()["id"]
    async with session_factory() as session:
        from recruiter_ai.domain.models.hiring import HiringGoal, Role
        from sqlalchemy import select
        goal_record = await session.get(HiringGoal, goal_id)
        goal_record.status = "published"
        
        role = (await session.execute(select(Role).where(Role.hiring_goal_id == goal_id))).scalar_one()
        role.function_label = "Software Engineering"
        role.function_confidence = "known"

        # The scenarios judge "Requirement 1" as a must-have; create it (goal
        # creation alone does not run the understanding step).
        from recruiter_ai.domain.models.hiring import Requirement
        existing = (await session.execute(select(Requirement).where(Requirement.hiring_goal_id == goal_id))).scalars().first()
        if existing is None:
            session.add(Requirement(
                id=uuid4(), stable_id=uuid4(), organization_id=goal_record.organization_id, hiring_goal_id=goal_record.id,
                version=goal_record.requirements_version, name="Requirement 1", description="Test requirement",
                importance="must_have", type="skill", source="twin_extracted", confirmation_state="confirmed",
            ))

        await session.commit()
    
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    async with session_factory() as session:
        goal_obj = await session.get(HiringGoal, goal_id)
        cand = Candidate(
            id=uuid4(),
            organization_id=goal_obj.organization_id,
            name="Test Candidate",
            email="test@example.com",
            source="manual"
        )
        session.add(cand)
        await session.flush()
        
        app = CandidateApplication(
            id=uuid4(),
            organization_id=cand.organization_id,
            hiring_goal_id=goal_id,
            candidate_id=cand.id,
            stage="applied",
            source="manual"
        )
        session.add(app)
        await session.commit()
        app_id = app.id
    
    from recruiter_ai.domain.models.evidence import ResumeArtifact
    async with session_factory() as session:
        application = await session.get(CandidateApplication, app_id)
        resume = ResumeArtifact(
            id=uuid4(),
            organization_id=application.organization_id,
            candidate_id=application.candidate_id,
            application_id=application.id,
            s3_key="s3://fake/test.pdf",
            content_sha256="fake_sha",
            mime_type="application/pdf",
            parse_status="completed",
            extracted_text="Test Candidate\nSoftware Engineer",
        )
        session.add(resume)
        await session.flush()
        application.resume_id = resume.id
        
        from recruiter_ai.domain.models.evidence import CandidateEvidence
        from datetime import datetime, UTC
        f_rel = judge_payload.get("candidate_function", "Software Engineering")
        if judge_payload.get("function_match") != "unknown":
            fev = CandidateEvidence(
                id=uuid4(),
                organization_id=application.organization_id,
                application_id=application.id,
                source_id=resume.id,
                evidence_type="function",
                source_type="resume",
                verbatim_text=f_rel,
                function_relevance=f_rel,
                relevance="1",
                state="supported",
                verified=True,
                extraction_version="v1",
                verifier_version="v1",
            )
            session.add(fev)
        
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
        
    from recruiter_ai.twin.runtime import process_candidate_job
    class MockArqPool:
        async def enqueue_job(self, *args, **kwargs):
            pass
            
    mock_pool = MockArqPool()
    await process_candidate_job(session_factory, custom_gateway, EmbeddingGateway(provider=FakeEmbeddingProvider(), model='fake'), job_id, arq_pool=mock_pool)
    
    return job_id, app_id

@pytest.mark.asyncio
async def test_function_uncertainty_goes_to_recruiter_review_not_screening(client: AsyncClient, app, session_factory):
    # J2 (D11): all requirements supported but the function is unknown. The
    # function is never a screening target: no question, no email path; the
    # candidate goes to recruiter review (lane 4) with a "Needs you" item.
    judge_payload = {
        "candidate_function": "Software Engineering",
        "target_function": "Software Engineering",
        "function_match": "unknown",
        "function_reason": "Not enough info",
        "judgments": [
            {
                "requirement_name": "Requirement 1",
                "state": "supported",
                "reason": "OK",
                "unknowns": [],
                "contradictions": []
            }
        ]
    }
    plan_payload = {
        "investigate": True,
        "reason": "Need function details",
        "target_requirement": None,
        "question": "What is your main role?"
    }

    job_id, app_id = await run_investigation_scenario(client, app, session_factory, judge_payload, plan_payload)

    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, job_id)
        assert job.status == "completed", f"Job should be COMPLETED, got: {job.status} ({job.last_error_detail})"

        inv = (await session.execute(select(Investigation).where(Investigation.application_id == app_id))).scalars().first()
        assert inv is None, "Function alone must never create a screening investigation (D11)"

        application = await session.get(CandidateApplication, app_id)
        decision = await session.get(Decision, application.current_decision_id)
        assert decision.lane == "4" and decision.decision_type == "recruiter_review"
        assert application.eligibility_status == "pending"

        attns = (await session.execute(select(AttentionItem).where(AttentionItem.application_id == app_id))).scalars().all()
        assert [a.reason for a in attns] == ["function_review"]
        assert attns[0].context["kind"] == "function_review"

@pytest.mark.asyncio
async def test_no_viable_investigation_method(client: AsyncClient, app, session_factory):
    # Case H: a must-have gap needs investigation but the plan returns
    # investigate=False. (J2: the function matches here; a function-only gap
    # never reaches the planner.)
    judge_payload = {
        "candidate_function": "Software Engineering",
        "target_function": "Software Engineering",
        "function_match": "known_match",
        "function_reason": "Verified title",
        "judgments": [
            {
                "requirement_name": "Requirement 1",
                "state": "unknown",
                "reason": "OK",
                "unknowns": [],
                "contradictions": []
            }
        ]
    }
    plan_payload = {
        "investigate": False,
        "reason": "Cannot investigate",
        "target_requirement": None,
        "question": None
    }
    
    job_id, app_id = await run_investigation_scenario(client, app, session_factory, judge_payload, plan_payload)
    
    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, job_id)
        assert job.status == "completed", f"Job should be COMPLETED, got: {job.status} ({job.last_error_detail})"
        
        inv = (await session.execute(select(Investigation).where(Investigation.application_id == app_id))).scalars().first()
        assert inv is None, "Investigation should NOT be created"
        
        attns = (await session.execute(select(AttentionItem).where(AttentionItem.application_id == app_id))).scalars().all()
        assert len(attns) == 1, "Attention item should be created"
        assert attns[0].reason == "Ambiguous candidate"

@pytest.mark.asyncio
async def test_strong_candidate_no_investigation(client: AsyncClient, app, session_factory):
    # Case E: Strong candidate with no uncertainty
    judge_payload = {
        "candidate_function": "Software Engineering",
        "target_function": "Software Engineering",
        "function_match": "known_match",
        "function_reason": "Clear",
        "judgments": [
            {
                "requirement_name": "Requirement 1",
                "state": "supported",
                "reason": "OK",
                "unknowns": [],
                "contradictions": []
            }
        ]
    }
    plan_payload = {
        "investigate": False,
        "reason": "",
        "target_requirement": None,
        "question": None
    }
    
    job_id, app_id = await run_investigation_scenario(client, app, session_factory, judge_payload, plan_payload)
    
    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, job_id)
        assert job.status == "completed", f"Job should be COMPLETED, got: {job.status} ({job.last_error_detail})"
        
        decision = (await session.execute(select(Decision).where(Decision.application_id == app_id))).scalars().first()
        assert decision.decision_type == "promising"
        
        inv = (await session.execute(select(Investigation).where(Investigation.application_id == app_id))).scalars().first()
        assert inv is None, "Investigation should NOT be created"
        
        attns = (await session.execute(select(AttentionItem).where(AttentionItem.application_id == app_id))).scalars().all()
        assert len(attns) == 0, "No attention item should be created"
