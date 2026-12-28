from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
import pytest
from httpx import AsyncClient
from uuid import uuid4
import json
from sqlalchemy import select

from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.candidate import CandidateProcessingJob, Candidate, CandidateApplication
from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication
from recruiter_ai.domain.enums import CommunicationStatus
from recruiter_ai.twin.runtime import process_candidate_job
from recruiter_ai.communication.tasks import send_screening_email
from recruiter_ai.worker import process_candidate

from .test_domain import register_user

@pytest.mark.asyncio
async def test_enqueue_screening_email(client: AsyncClient, app, session_factory):
    # Setup Hiring Goal
    await register_user(client, email="enqueue_test@example.com", organization_name="Enqueue Org")
    
    from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
    from recruiter_ai.domain.models.user import User
    from recruiter_ai.domain.models.organization import Organization
    
    async with session_factory() as session:
        user = (await session.execute(select(User).where(User.email == "enqueue_test@example.com"))).scalars().first()
        org = (await session.execute(select(Organization).where(Organization.name == "Enqueue Org"))).scalars().first()
        org_id = org.id
        
        goal_id = uuid4()
        goal_obj = HiringGoal(
            id=goal_id,
            organization_id=org_id,
            created_by=user.id,
            title="Engineer",
            description_raw="Hire someone.",
            status="published"
        )
        session.add(goal_obj)
        
        req = Requirement(
            id=uuid4(),
            organization_id=goal_obj.organization_id,
            hiring_goal_id=goal_id,
            name="Requirement 1",
            description="Test req",
            importance="must_have",
            version=1,
            type="experience",
            source="recruiter",
            confirmation_state="confirmed"
        )
        session.add(req)
        await session.commit()

    # Insert candidate & app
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
        
        c_app = CandidateApplication(
            id=uuid4(),
            organization_id=cand.organization_id,
            hiring_goal_id=goal_id,
            candidate_id=cand.id,
            stage="applied",
            source="manual"
        )
        session.add(c_app)
        await session.commit()
        app_id = c_app.id

    from recruiter_ai.domain.models.evidence import ResumeArtifact
    from recruiter_ai.domain.models.twin_run import TwinRun
    async with session_factory() as session:
        run = TwinRun(
            id=uuid4(),
            organization_id=cand.organization_id,
            application_id=app_id,
            status="running",
            runtime_version="v1",
            model_config_version="v1",
            prompt_version="v1",
            context_snapshot={},
            steps=[]
        )
        session.add(run)
        
        resume = ResumeArtifact(
            id=uuid4(),
            organization_id=cand.organization_id,
            candidate_id=cand.id,
            application_id=app_id,
            s3_key="s3://fake/test.pdf",
            content_sha256="fake_sha",
            mime_type="application/pdf",
            parse_status="completed",
            extracted_text="Resume text"
        )
        session.add(resume)
        await session.flush()
        
        job = CandidateProcessingJob(
            id=uuid4(),
            organization_id=cand.organization_id,
            application_id=app_id,
            resume_artifact_id=resume.id,
            hiring_goal_id=goal_id,
            status="queued",
            current_stage="verifying", # skip to judging/planning
            twin_run_id=run.id
        )
        session.add(job)
        await session.commit()
        job_id = job.id

    # Mock gateway
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider
    from recruiter_ai.http.deps import get_llm
    
    judge_payload = {
        "candidate_function": "Software Engineering",
        "target_function": "Software Engineering",
        "function_match": "known_match",
        "function_reason": "Clear",
        "judgments": [
            {
                "requirement_name": "Requirement 1",
                "state": "unknown",
                "reason": "missing",
                "unknowns": ["everything"],
                "contradictions": []
            }
        ]
    }
    
    plan_payload = {
        "investigate": True,
        "reason": "Need info",
        "target_requirement": "Requirement 1",
        "question": "Can you elaborate?"
    }

    class ScenarioFakeProvider(FakeProvider):
        async def complete_json(self, *, model, system, messages, json_schema, schema_name):
            if schema_name == "JudgeResult": return json.dumps(judge_payload)
            elif schema_name == "SynthesizeResult": return json.dumps({"decision_type": "needs_investigation", "reason": "test", "next_action": "test"})
            elif schema_name == "PlanInvestigationResult": return json.dumps(plan_payload)
            elif schema_name == "PlanScreeningResult":
                return json.dumps({
                    "purpose": "Screening purpose",
                    "first_question": plan_payload.get("question") or "Can you elaborate?",
                    "reason": plan_payload.get("reason") or "Need info",
                })
            return json.dumps({})
            
    custom_provider = ScenarioFakeProvider("gemini", {})
    custom_gateway = build_gateway(app.state.settings, {"gemini": custom_provider})
    app.dependency_overrides[get_llm] = lambda: custom_gateway
    
    # T4 (G-04): planning prepares the question for recruiter approval and queues
    # nothing. (Previously it queued `send_screening_email` immediately and
    # failed the job when no queue was available.)
    enqueued_jobs = []
    class MockArqPool:
        async def enqueue_job(self, function, *args, **kwargs):
            enqueued_jobs.append((function, args, kwargs))

    mock_pool = MockArqPool()
    ctx = {
        "session_factory": session_factory,
        "llm_gateway": custom_gateway,
        "embedding_gateway": EmbeddingGateway(provider=FakeEmbeddingProvider(), model='fake'),
        "redis": mock_pool
    }
    await process_candidate(ctx, job_id)

    assert enqueued_jobs == [], "Planning must not queue any email"

    async with session_factory() as session:
        comm = (await session.execute(select(InvestigationCommunication))).scalars().first()
        assert comm is not None
        assert comm.status == CommunicationStatus.PENDING_APPROVAL.value
        comm_id = comm.id
        j = await session.get(CandidateProcessingJob, job_id)
        assert j.status == "waiting"

    from recruiter_ai.communication.email import ResendEmailProvider
    from unittest.mock import patch
    from pydantic import SecretStr

    class MockSettings:
        resend_api_key = SecretStr("fake_key")
        from_email = "test@test.example"
        app_url = "http://test"

    # The send task refuses an unapproved communication without calling the provider.
    with patch("recruiter_ai.communication.tasks.get_settings", return_value=MockSettings()):
        with patch.object(ResendEmailProvider, "send_screening_email") as mock_send:
            await send_screening_email({"session_factory": session_factory}, comm_id)
            mock_send.assert_not_called()

    # Recruiter approves exactly what was shown -> exactly one send is queued.
    listing = await client.get(f"/v1/applications/{app_id}/screening-communications")
    assert listing.status_code == 200, listing.text
    shown = listing.json()[0]
    app.state.arq_pool = mock_pool
    approve = await client.post(
        f"/v1/applications/{app_id}/screening-communications/{comm_id}/approve",
        json={"recipient_email": shown["recipient_email"], "question_id": shown["question_id"]},
    )
    assert approve.status_code == 200, approve.text
    assert approve.json()["queued"] is True
    assert [j[0] for j in enqueued_jobs] == ["send_screening_email"]

    with patch("recruiter_ai.communication.tasks.get_settings", return_value=MockSettings()):
        with patch.object(ResendEmailProvider, "send_screening_email") as mock_send:
            await send_screening_email({"session_factory": session_factory}, comm_id)
            mock_send.assert_called_once()
            # A second run (duplicate job) never sends again.
            await send_screening_email({"session_factory": session_factory}, comm_id)
            mock_send.assert_called_once()

    async with session_factory() as session:
        comm = await session.get(InvestigationCommunication, comm_id)
        assert comm.status == CommunicationStatus.SENT.value
