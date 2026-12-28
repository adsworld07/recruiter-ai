from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
import pytest
import asyncio
from uuid import uuid4
from httpx import AsyncClient
from sqlalchemy import select

from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.candidate import CandidateProcessingJob, Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.enums import ProcessingJobStatus
from recruiter_ai.twin.runtime import process_candidate_job
from .test_domain import register_user

@pytest.mark.asyncio
async def test_bulk_processing_concurrency(client: AsyncClient, app, session_factory):
    """
    Tests 5 concurrent resumes, idempotency, and gateway error handling.
    """
    # 1. Setup Data
    await register_user(client, email="bulk@example.com", organization_name="Bulk Org")
    
    from recruiter_ai.domain.models.user import User
    from recruiter_ai.domain.models.organization import Organization
    
    async with session_factory() as session:
        org = (await session.execute(select(Organization).where(Organization.name == "Bulk Org"))).scalars().first()
        user = (await session.execute(select(User).where(User.email == "bulk@example.com"))).scalars().first()
        
        goal_id = uuid4()
        goal = HiringGoal(
            id=goal_id,
            organization_id=org.id,
            created_by=user.id,
            title="Engineer",
            description_raw="Hire someone.",
            status="published"
        )
        session.add(goal)
        await session.commit()
        
    # Create 5 candidates and jobs
    job_ids = []
    async with session_factory() as session:
        for i in range(5):
            cand = Candidate(id=uuid4(), organization_id=org.id, name=f"Cand {i}", email=f"c{i}@test.example", source="manual")
            session.add(cand)
            await session.flush()
            
            c_app = CandidateApplication(id=uuid4(), organization_id=org.id, hiring_goal_id=goal_id, candidate_id=cand.id, stage="applied", source="manual")
            session.add(c_app)
            await session.flush()
            
            resume = ResumeArtifact(id=uuid4(), organization_id=org.id, candidate_id=cand.id, application_id=c_app.id, s3_key=f"s3://fake/test{i}.pdf", content_sha256=f"hash{i}", mime_type="application/pdf", parse_status="completed", extracted_text="Resume")
            session.add(resume)
            await session.flush()
            
            job = CandidateProcessingJob(id=uuid4(), organization_id=org.id, application_id=c_app.id, resume_artifact_id=resume.id, hiring_goal_id=goal_id, status="queued", current_stage="understanding")
            session.add(job)
            await session.flush()
            job_ids.append(job.id)
            
        await session.commit()
        
    # 2. Mock Gateway to simulate 429 rate limit on candidate 2 and successful paths on others
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider
    from recruiter_ai.http.deps import get_llm
    
    class ThrottleProvider(FakeProvider):
        call_count = 0
        
        async def complete_json(self, *, schema_name, **kwargs):
            self.call_count += 1
            if self.call_count == 2:
                # Simulate a 429 rate limit exactly as the provider now reports it
                # (G-09: retryability comes from the error type, not its text).
                from recruiter_ai.llm.gateway import TransientProviderError
                raise TransientProviderError("Gemini temporarily unavailable", status_code=429)
                
            import json
            if schema_name == "ExtractResult": return json.dumps({"spans": [], "evidence_spans": [], "candidate_function": "Unknown", "candidate_function_source_spans": []})
            if schema_name == "JudgeResult": return json.dumps({"judgments": [], "function_match": "unknown", "function_reason": "No data", "target_function": "Unknown", "candidate_function": "Unknown"})
            if schema_name == "SynthesizeResult": return json.dumps({"decision_type": "no_match", "reason": "test", "next_action": "test"})
            return "{}"

    custom_provider = ThrottleProvider("gemini", {})
    custom_gateway = build_gateway(app.state.settings, {"gemini": custom_provider})
    app.dependency_overrides[get_llm] = lambda: custom_gateway
    
    # 3. Process concurrently
    # We catch the exception because process_candidate_job raises Retry for 429
    from arq import Retry
    
    async def safe_process(jid):
        try:
            await process_candidate_job(session_factory, custom_gateway, EmbeddingGateway(provider=FakeEmbeddingProvider(), model='fake'), jid)
        except Retry:
            pass

    await asyncio.gather(*(safe_process(jid) for jid in job_ids))
    
    # 4. Verify results
    async with session_factory() as session:
        jobs = []
        for jid in job_ids:
            j = await session.get(CandidateProcessingJob, jid)
            jobs.append(j)
            
        # At least one job should be in RETRY_WAIT due to the mock 429
        statuses = [j.status for j in jobs]
        if ProcessingJobStatus.RETRY_WAIT.value not in statuses:
            for j in jobs:
                print("JOB ERROR:", j.last_error_detail)
        assert ProcessingJobStatus.RETRY_WAIT.value in statuses
        
        # 5. Idempotency test: Re-run a completed job
        completed_job = next(j for j in jobs if j.status == ProcessingJobStatus.COMPLETED.value)
        await safe_process(completed_job.id)
        
        # Still completed
        cj = await session.get(CandidateProcessingJob, completed_job.id)
        assert cj.status == ProcessingJobStatus.COMPLETED.value
