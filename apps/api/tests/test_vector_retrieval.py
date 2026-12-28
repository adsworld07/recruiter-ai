"""Tests for vector retrieval layer (Phase 2G Step 5)."""

import pytest
import uuid

from recruiter_ai.domain.models.evidence import ResumeDocument, ResumeChunk
from recruiter_ai.infra.embeddings import FakeEmbeddingProvider, EmbeddingGateway
from recruiter_ai.infra.retrieval import (
    index_chunks,
    index_document_chunks,
    search_chunks,
    search_chunks_by_vector,
    ChunkSearchResult,
)


async def _create_test_fixtures(session_factory):
    """Create org, user, candidate, goal, application, artifact, document, and chunks."""
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.user import User
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.evidence import ResumeArtifact

    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    candidate_id = uuid.uuid4()
    goal_id = uuid.uuid4()
    app_id = uuid.uuid4()
    artifact_id = uuid.uuid4()
    doc_id = uuid.uuid4()

    async with session_factory() as session:
        org = Organization(id=org_id, name="Test Org")
        session.add(org)
        await session.flush()

        user = User(id=user_id, name="Test User", email=f"user-{uuid.uuid4().hex[:8]}@test.example", password_hash="hash")
        session.add(user)
        await session.flush()

        candidate = Candidate(id=candidate_id, organization_id=org_id, name="John Doe", email=f"john-{uuid.uuid4().hex[:8]}@test.example", source="test")
        session.add(candidate)

        goal = HiringGoal(id=goal_id, organization_id=org_id, created_by=user_id, title="SE", description_raw="Desc", status="published", intent_version=1, requirements_version=1, policy_version=1)
        session.add(goal)
        await session.flush()

        app = CandidateApplication(id=app_id, organization_id=org_id, candidate_id=candidate_id, hiring_goal_id=goal_id, source="test")
        session.add(app)
        await session.flush()

        artifact = ResumeArtifact(id=artifact_id, organization_id=org_id, candidate_id=candidate_id, application_id=app_id, s3_key="fake.pdf", content_sha256="hash", mime_type="application/pdf", parse_status="success")
        session.add(artifact)
        await session.flush()

        doc = ResumeDocument(
            id=doc_id,
            organization_id=org_id,
            hiring_goal_id=goal_id,
            candidate_id=candidate_id,
            application_id=app_id,
            resume_artifact_id=artifact_id,
            text="Full resume text here",
        )
        session.add(doc)
        await session.flush()

        # Create 3 chunks with different content
        import hashlib
        chunks = []
        texts = [
            "Python developer with 5 years of experience",
            "Built scalable microservices using AWS",
            "Led a team of 4 engineers on payment systems",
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
                content_hash=hashlib.sha256(text.encode()).hexdigest(),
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
async def test_index_chunks_stores_vectors(session_factory):
    """index_chunks stores embedding vectors on ResumeChunk rows."""
    fixtures = await _create_test_fixtures(session_factory)

    # Create fake vectors
    vectors = [
        [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [0.0, 0.0, 1.0],
    ]

    count = await index_chunks(
        session_factory,
        chunk_ids=fixtures["chunk_ids"],
        vectors=vectors,
        embedding_model="test-model",
        embedding_version="v1",
    )

    assert count == 3

    # Verify vectors are stored
    async with session_factory() as session:
        for i, chunk_id in enumerate(fixtures["chunk_ids"]):
            chunk = await session.get(ResumeChunk, chunk_id)
            assert chunk.embedding is not None
            assert chunk.embedding_model == "test-model"
            assert chunk.embedding_version == "v1"
            assert chunk.indexed_at is not None


@pytest.mark.asyncio
async def test_search_by_vector_returns_ranked_results(session_factory):
    """search_chunks_by_vector returns chunks ranked by similarity."""
    fixtures = await _create_test_fixtures(session_factory)

    # Index with known vectors
    vectors = [
        [1.0, 0.0, 0.0],   # chunk 0: "Python developer..."
        [0.0, 1.0, 0.0],   # chunk 1: "Built scalable..."
        [0.0, 0.0, 1.0],   # chunk 2: "Led a team..."
    ]
    await index_chunks(
        session_factory,
        chunk_ids=fixtures["chunk_ids"],
        vectors=vectors,
        embedding_model="test-model",
        embedding_version="v1",
    )

    # Search with a vector close to chunk 0
    query_vector = [0.9, 0.1, 0.0]
    results = await search_chunks_by_vector(
        session_factory,
        query_vector=query_vector,
        organization_id=fixtures["org_id"],
        top_k=3,
    )

    assert len(results) == 3
    # chunk 0 should be most similar (closest to [1,0,0])
    assert results[0].chunk_index == 0
    assert results[0].similarity_score > results[1].similarity_score
    assert isinstance(results[0], ChunkSearchResult)


@pytest.mark.asyncio
async def test_search_respects_tenant_isolation(session_factory):
    """Chunks from other organizations are never returned."""
    fixtures = await _create_test_fixtures(session_factory)

    vectors = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    await index_chunks(
        session_factory,
        chunk_ids=fixtures["chunk_ids"],
        vectors=vectors,
        embedding_model="test-model",
        embedding_version="v1",
    )

    # Search with a DIFFERENT org_id
    other_org_id = uuid.uuid4()
    results = await search_chunks_by_vector(
        session_factory,
        query_vector=[1.0, 0.0, 0.0],
        organization_id=other_org_id,
        top_k=10,
    )

    assert len(results) == 0


@pytest.mark.asyncio
async def test_search_unindexed_chunks_not_returned(session_factory):
    """Chunks without embeddings are excluded from search results."""
    fixtures = await _create_test_fixtures(session_factory)

    # Only index chunk 0
    await index_chunks(
        session_factory,
        chunk_ids=[fixtures["chunk_ids"][0]],
        vectors=[[1.0, 0.0, 0.0]],
        embedding_model="test-model",
        embedding_version="v1",
    )

    results = await search_chunks_by_vector(
        session_factory,
        query_vector=[1.0, 0.0, 0.0],
        organization_id=fixtures["org_id"],
        top_k=10,
    )

    assert len(results) == 1
    assert results[0].chunk_index == 0


@pytest.mark.asyncio
async def test_index_document_chunks_with_fake_provider(session_factory):
    """index_document_chunks embeds and indexes all un-indexed chunks."""
    fixtures = await _create_test_fixtures(session_factory)

    # Use FakeEmbeddingProvider
    provider = FakeEmbeddingProvider(dimensions=128)
    gateway = EmbeddingGateway(provider=provider, model="fake-model")

    count = await index_document_chunks(
        session_factory,
        gateway,
        document_id=fixtures["doc_id"],
        organization_id=fixtures["org_id"],
    )

    assert count == 3

    # Verify all chunks are indexed
    async with session_factory() as session:
        from sqlalchemy import select
        chunks = list(await session.scalars(
            select(ResumeChunk).where(ResumeChunk.document_id == fixtures["doc_id"])
        ))
        for chunk in chunks:
            assert chunk.embedding is not None
            assert len(chunk.embedding) == 128
            assert chunk.embedding_model == "fake-model"


@pytest.mark.asyncio
async def test_search_chunks_convenience_function(session_factory):
    """search_chunks embeds query text and searches in one call."""
    fixtures = await _create_test_fixtures(session_factory)

    provider = FakeEmbeddingProvider(dimensions=128)
    gateway = EmbeddingGateway(provider=provider, model="fake-model")

    # Index all chunks first
    await index_document_chunks(
        session_factory,
        gateway,
        document_id=fixtures["doc_id"],
        organization_id=fixtures["org_id"],
    )

    # Now search
    results = await search_chunks(
        session_factory,
        gateway,
        query_text="Python experience",
        organization_id=fixtures["org_id"],
        top_k=3,
    )

    assert len(results) == 3
    # All results should have similarity scores
    for r in results:
        assert r.similarity_score is not None
        assert r.source_text in fixtures["texts"]


@pytest.mark.asyncio
async def test_index_chunks_empty_input(session_factory):
    """Empty chunk list returns 0."""
    count = await index_chunks(
        session_factory,
        chunk_ids=[],
        vectors=[],
        embedding_model="m",
        embedding_version="v1",
    )
    assert count == 0


@pytest.mark.asyncio
async def test_index_chunks_mismatched_lengths(session_factory):
    """Mismatched chunk_ids and vectors raises ValueError."""
    with pytest.raises(ValueError, match="same length"):
        await index_chunks(
            session_factory,
            chunk_ids=[uuid.uuid4()],
            vectors=[[1.0], [2.0]],
            embedding_model="m",
            embedding_version="v1",
        )


@pytest.mark.asyncio
async def test_search_returns_source_metadata(session_factory):
    """Search results include source_start, source_end, content_hash."""
    fixtures = await _create_test_fixtures(session_factory)

    vectors = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    await index_chunks(
        session_factory,
        chunk_ids=fixtures["chunk_ids"],
        vectors=vectors,
        embedding_model="test-model",
        embedding_version="v1",
    )

    results = await search_chunks_by_vector(
        session_factory,
        query_vector=[1.0, 0.0, 0.0],
        organization_id=fixtures["org_id"],
        top_k=1,
    )

    assert len(results) == 1
    r = results[0]
    assert r.source_start is not None
    assert r.source_end is not None
    assert r.content_hash is not None
    assert r.document_id == fixtures["doc_id"]
    assert r.organization_id == fixtures["org_id"]
