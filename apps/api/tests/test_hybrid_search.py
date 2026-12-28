"""Tests for hybrid search layer (Phase 2G Step 7)."""

import pytest
import uuid

from recruiter_ai.infra.hybrid_search import search_chunks_hybrid, HybridSearchResult
from recruiter_ai.infra.embeddings import FakeEmbeddingProvider, EmbeddingGateway
from recruiter_ai.infra.retrieval import index_chunks


async def _create_hybrid_test_fixtures(session_factory):
    """Create org, user, candidate, document, and chunks."""
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.evidence import ResumeArtifact, ResumeDocument, ResumeChunk
    from recruiter_ai.domain.models.user import User

    org_id = uuid.uuid4()
    candidate_id = uuid.uuid4()
    doc_id = uuid.uuid4()

    async with session_factory() as session:
        org = Organization(id=org_id, name="Test Org")
        session.add(org)
        await session.flush()

        user = User(id=uuid.uuid4(), name="User", email=f"user-{uuid.uuid4().hex[:8]}@test.example", password_hash="h")
        session.add(user)
        await session.flush()

        candidate = Candidate(id=candidate_id, organization_id=org_id, name="Hybrid Doe", email=f"hybrid-{uuid.uuid4().hex[:8]}@test.example", source="test")
        session.add(candidate)
        await session.flush()

        goal = HiringGoal(id=uuid.uuid4(), organization_id=org_id, created_by=user.id, title="Goal", description_raw="Desc", status="published", intent_version=1, requirements_version=1, policy_version=1)
        session.add(goal)
        await session.flush()

        app = CandidateApplication(id=uuid.uuid4(), organization_id=org_id, candidate_id=candidate_id, hiring_goal_id=goal.id, source="test")
        session.add(app)
        await session.flush()

        artifact = ResumeArtifact(id=uuid.uuid4(), organization_id=org_id, candidate_id=candidate_id, application_id=app.id, s3_key="key", content_sha256="hash", mime_type="pdf", parse_status="success")
        session.add(artifact)
        await session.flush()

        doc = ResumeDocument(
            id=doc_id,
            organization_id=org_id,
            hiring_goal_id=goal.id,
            candidate_id=candidate_id,
            application_id=app.id,
            resume_artifact_id=artifact.id,
            text="Resume text",
        )
        session.add(doc)
        await session.flush()

        chunks = []
        texts = [
            "Highly scalable Python backend API",       # Strong keyword "Python", strong semantic
            "Data pipeline using Django and Celery",    # Weak keyword, weak semantic
            "Machine learning model deployment",        # No keyword, weak semantic
            "Built python scripts for automation",      # Weak keyword "python", strong semantic
        ]
        for i, text in enumerate(texts):
            chunk = ResumeChunk(
                organization_id=org_id,
                document_id=doc_id,
                document_version="v1",
                chunk_index=i,
                section="Experience",
                source_start=i * 50,
                source_end=(i + 1) * 50,
                source_text=text,
                content_hash="hash",
            )
            session.add(chunk)
            chunks.append(chunk)

        await session.flush()
        chunk_ids = [c.id for c in chunks]
        await session.commit()

    return {
        "org_id": org_id,
        "candidate_id": candidate_id,
        "doc_id": doc_id,
        "chunk_ids": chunk_ids,
        "texts": texts,
    }


@pytest.mark.asyncio
async def test_hybrid_search_merges_results(session_factory):
    """Hybrid search combines vector and keyword results with RRF scoring."""
    fixtures = await _create_hybrid_test_fixtures(session_factory)

    # Fake vector search where chunk 3 ("Built python scripts") is rank 1 semantically
    vectors = [
        [0.0, 1.0, 0.0],  # "Highly scalable..."
        [0.0, 0.0, 1.0],  # "Data pipeline..."
        [0.0, 0.0, 0.0],  # "Machine learning..."
        [1.0, 0.0, 0.0],  # "Built python scripts..."
    ]
    await index_chunks(
        session_factory,
        chunk_ids=fixtures["chunk_ids"],
        vectors=vectors,
        embedding_model="fake-model",
        embedding_version="v1",
    )

    provider = FakeEmbeddingProvider(dimensions=3)
    gateway = EmbeddingGateway(provider=provider, model="fake-model")

    # Override gateway to return a vector matching chunk 3
    class OverrideProvider(FakeEmbeddingProvider):
        async def embed_batch(self, *, texts, model):
            from recruiter_ai.infra.embeddings import BatchEmbeddingResult, EmbeddingResult
            return BatchEmbeddingResult(
                embeddings=[EmbeddingResult(vector=[1.0, 0.0, 0.0], model=model, dimensions=3)],
                model=model,
            )

    gateway = EmbeddingGateway(provider=OverrideProvider(), model="fake-model")

    results = await search_chunks_hybrid(
        session_factory,
        embedding_gateway=gateway,
        query_text="Python",
        organization_id=fixtures["org_id"],
        top_k=4,
    )

    assert len(results) > 0
    assert all(isinstance(r, HybridSearchResult) for r in results)
    
    # Verify RRF score ordering
    for i in range(len(results) - 1):
        assert results[i].rrf_score >= results[i+1].rrf_score

    # The top results should contain "Python"
    assert "python" in results[0].chunk.source_text.lower()


@pytest.mark.asyncio
async def test_hybrid_search_empty_query(session_factory):
    """Empty query returns empty list."""
    gateway = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    results = await search_chunks_hybrid(
        session_factory,
        embedding_gateway=gateway,
        query_text="   ",
        organization_id=uuid.uuid4(),
    )
    assert len(results) == 0


@pytest.mark.asyncio
async def test_hybrid_search_respects_tenant(session_factory):
    """Hybrid search does not cross tenant boundaries."""
    fixtures = await _create_hybrid_test_fixtures(session_factory)

    gateway = EmbeddingGateway(provider=FakeEmbeddingProvider(dimensions=3), model="fake")
    
    # We use a different org ID
    other_org = uuid.uuid4()
    results = await search_chunks_hybrid(
        session_factory,
        embedding_gateway=gateway,
        query_text="Python",
        organization_id=other_org,
    )
    assert len(results) == 0
