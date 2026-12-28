import pytest
import uuid
import json
from recruiter_ai.domain.models.evidence import ResumeArtifact, ResumeDocument, ResumeChunk
from recruiter_ai.twin.runtime import _stage_parsing, SemanticChunkingResult, SemanticChunk
from recruiter_ai.domain.models.candidate import CandidateProcessingJob

# A fake LLMGateway for testing
class FakeLLM:
    def __init__(self, response):
        self.response = response
        
    async def complete_structured(self, task, messages, response_model):
        class FakeResult:
            def __init__(self, output):
                self.output = output
        return FakeResult(self.response)


@pytest.mark.asyncio
async def test_chunking_source_offsets_and_repeated_text(session_factory, monkeypatch):
    """Test that chunk generation handles repeated text correctly and accurately maps source_start and source_end."""
    
    org_id = uuid.uuid4()
    job_id = uuid.uuid4()
    artifact_id = uuid.uuid4()
    
    # We will mock extract_text_from_pdf to return our test text
    test_text = (
        "John Doe\n"
        "Experience\n"
        "Company A\n"
        "Python developer\n"
        "Built payment systems.\n"
        "Company B\n"
        "Python developer\n"
        "Built scalable infrastructure.\n"
    )
    
    import recruiter_ai.twin.runtime
    monkeypatch.setattr(recruiter_ai.twin.runtime, "read_file", lambda x: b"fake")
    from recruiter_ai.intelligence.resume import PdfText
    async def read_resume(content, mime):  # F2: files are opened by file_reader
        return PdfText(text=test_text, pages=1, pages_with_images=0)

    monkeypatch.setattr(recruiter_ai.twin.runtime.file_reader, "read_resume", read_resume)
    
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.hiring import HiringGoal
    
    app_id = uuid.uuid4()
    candidate_id = uuid.uuid4()
    hiring_goal_id = uuid.uuid4()

    async with session_factory() as session:
        from recruiter_ai.domain.models.user import User
        user_id = uuid.uuid4()
        org = Organization(id=org_id, name="Test Org")
        session.add(org)
        await session.flush()
        
        user = User(id=user_id, name="Test User", email="user@test.example", password_hash="hash")
        session.add(user)
        await session.flush()
        
        candidate = Candidate(id=candidate_id, organization_id=org_id, name="John Doe", email="john@test.example", source="test")
        session.add(candidate)
        
        goal = HiringGoal(id=hiring_goal_id, organization_id=org_id, created_by=user_id, title="Software Engineer", description_raw="Desc", status="published", intent_version=1, requirements_version=1, policy_version=1)
        session.add(goal)
        await session.flush()
        
        app = CandidateApplication(id=app_id, organization_id=org_id, candidate_id=candidate_id, hiring_goal_id=hiring_goal_id, source="test")
        session.add(app)
        await session.flush()

        artifact = ResumeArtifact(
            id=artifact_id,
            organization_id=org_id,
            candidate_id=candidate_id,
            application_id=app_id,
            s3_key="fake.pdf",
            content_sha256="hash",
            mime_type="application/pdf",
            parse_status="pending"
        )
        session.add(artifact)
        await session.flush()

        job = CandidateProcessingJob(
            id=job_id,
            organization_id=org_id,
            hiring_goal_id=hiring_goal_id,
            application_id=app_id,
            resume_artifact_id=artifact_id,
            status="parsing",
            current_stage="parsing"
        )
        session.add(job)
        await session.commit()
    
    # J3 (G-11): parsing no longer asks a model to re-emit the resume; chunks
    # are deterministic slices of the extracted text. The model must not be
    # called during parsing at all.
    class NoCallLLM:
        async def complete_structured(self, **kwargs):  # pragma: no cover - must not be reached
            raise AssertionError("parsing must not call the model")

    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    fake_embedding = EmbeddingGateway(provider=FakeEmbeddingProvider(), model='fake')
    await _stage_parsing(session_factory, NoCallLLM(), fake_embedding, job_id)

    async with session_factory() as session:
        from sqlalchemy import select
        doc = await session.scalar(select(ResumeDocument).where(ResumeDocument.resume_artifact_id == artifact_id))
        assert doc is not None
        assert doc.document_version == "v1"
        assert doc.text == test_text

        chunks_res = await session.scalars(select(ResumeChunk).where(ResumeChunk.document_id == doc.id).order_by(ResumeChunk.chunk_index))
        chunks = list(chunks_res)

        # "Experience" is a section header: the name line is the header chunk,
        # the rest of the resume is the Experience section.
        assert [c.section for c in chunks] == ["Header", "Experience"]
        for c in chunks:
            # The invariant the old test protected: offsets reproduce the text exactly.
            assert test_text[c.source_start:c.source_end] == c.source_text
        assert chunks[0].source_text == "John Doe"
        assert chunks[1].source_text.startswith("Company A\nPython developer")
        assert chunks[1].source_text.endswith("Built scalable infrastructure.")
        # Both repeated "Python developer" lines are inside the slice, each at its own offset.
        assert chunks[1].source_text.count("Python developer") == 2
