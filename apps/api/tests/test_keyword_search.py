"""Tests for keyword search layer (Phase 2G Step 6)."""

import pytest
import uuid

from recruiter_ai.infra.keyword_search import search_chunks_by_keyword, KeywordSearchResult


async def _create_keyword_test_fixtures(session_factory):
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

        candidate = Candidate(id=candidate_id, organization_id=org_id, name="Jane Doe", email=f"jane-{uuid.uuid4().hex[:8]}@test.example", source="test")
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
            "Expert in Python, Django, and PostgreSQL",
            "Designed frontend architecture using React and TypeScript",
            "Led a backend engineering team focusing on Python APIs",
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

        await session.commit()

    return {
        "org_id": org_id,
        "candidate_id": candidate_id,
        "doc_id": doc_id,
    }


@pytest.mark.asyncio
async def test_search_chunks_by_keyword_matches_text(session_factory):
    """Keyword search returns matching chunks ranked by relevance."""
    fixtures = await _create_keyword_test_fixtures(session_factory)

    results = await search_chunks_by_keyword(
        session_factory,
        query_text="Python",
        organization_id=fixtures["org_id"],
        top_k=5,
    )

    # 2 chunks contain "Python"
    assert len(results) == 2
    assert all(isinstance(r, KeywordSearchResult) for r in results)
    assert all(r.organization_id == fixtures["org_id"] for r in results)
    assert "Python" in results[0].source_text
    assert "Python" in results[1].source_text
    assert results[0].keyword_rank >= results[1].keyword_rank


@pytest.mark.asyncio
async def test_search_chunks_by_keyword_respects_tenant(session_factory):
    """Keyword search strictly isolates by organization."""
    fixtures = await _create_keyword_test_fixtures(session_factory)

    results = await search_chunks_by_keyword(
        session_factory,
        query_text="Python",
        organization_id=uuid.uuid4(),  # Different org
        top_k=5,
    )

    assert len(results) == 0


@pytest.mark.asyncio
async def test_search_chunks_by_keyword_empty_query(session_factory):
    """Empty queries return an empty list safely."""
    fixtures = await _create_keyword_test_fixtures(session_factory)

    results = await search_chunks_by_keyword(
        session_factory,
        query_text="   ",
        organization_id=fixtures["org_id"],
    )

    assert len(results) == 0


@pytest.mark.asyncio
async def test_search_chunks_by_keyword_handles_complex_websearch(session_factory):
    """websearch_to_tsquery handles phrases and negative conditions."""
    fixtures = await _create_keyword_test_fixtures(session_factory)

    # Look for React OR TypeScript
    results = await search_chunks_by_keyword(
        session_factory,
        query_text='"frontend architecture" OR React',
        organization_id=fixtures["org_id"],
    )

    assert len(results) == 1
    assert "React" in results[0].source_text
