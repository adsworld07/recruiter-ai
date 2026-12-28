"""
Phase 2G — Keyword search layer.

Provides tenant-scoped keyword search over ResumeChunks using PostgreSQL full-text search.

Architecture:
    KeywordSearcher (search by keyword)
         ↓
    ResumeChunk rows with keyword rank

Principles:
    - Every query is scoped by organization_id (tenant isolation).
    - Candidate scoping is optional (cross-candidate search within an org).
    - Uses PostgreSQL tsvector/tsquery for robust text matching.
    - Results are returned as typed dataclasses, never raw ORM objects.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from recruiter_ai.domain.models.evidence import ResumeChunk


@dataclass(frozen=True, slots=True)
class KeywordSearchResult:
    """A single chunk returned from keyword search."""
    chunk_id: UUID
    document_id: UUID
    organization_id: UUID
    chunk_index: int
    section: str
    company: str | None
    role: str | None
    source_text: str
    source_start: int
    source_end: int
    content_hash: str
    keyword_rank: float


async def search_chunks_by_keyword(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    query_text: str,
    organization_id: UUID,
    hiring_goal_id: UUID | None = None,
    candidate_id: UUID | None = None,
    document_id: UUID | None = None,
    top_k: int = 10,
) -> list[KeywordSearchResult]:
    """
    Find the top-k chunks matching the keyword query.

    Tenant isolation: always filtered by organization_id.
    Optional filters: candidate_id, document_id.

    Uses PostgreSQL websearch_to_tsquery for forgiving keyword matching,
    and ts_rank for scoring.
    """
    from recruiter_ai.domain.models.evidence import ResumeDocument

    if not query_text.strip():
        return []

    from sqlalchemy import func
    
    # Create tsquery and tsvector using func
    tsquery = func.websearch_to_tsquery('english', query_text)
    tsvector = func.to_tsvector('english', ResumeChunk.source_text)

    # Rank function
    rank = func.ts_rank(tsvector, tsquery)

    stmt = (
        select(
            ResumeChunk,
            rank.label("rank"),
        )
        .where(
            ResumeChunk.organization_id == organization_id,
            tsvector.op("@@")(tsquery),
        )
        .order_by(rank.desc())
        .limit(top_k)
    )

    if candidate_id is not None or hiring_goal_id is not None:
        stmt = stmt.join(
            ResumeDocument,
            ResumeChunk.document_id == ResumeDocument.id,
        )
        if candidate_id is not None:
            stmt = stmt.where(ResumeDocument.candidate_id == candidate_id)
        if hiring_goal_id is not None:
            stmt = stmt.where(ResumeDocument.hiring_goal_id == hiring_goal_id)

    if document_id is not None:
        stmt = stmt.where(ResumeChunk.document_id == document_id)

    async with session_factory() as session:
        rows = await session.execute(stmt)
        results = []
        for chunk, r in rows:
            results.append(KeywordSearchResult(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                organization_id=chunk.organization_id,
                chunk_index=chunk.chunk_index,
                section=chunk.section,
                company=chunk.company,
                role=chunk.role,
                source_text=chunk.source_text,
                source_start=chunk.source_start,
                source_end=chunk.source_end,
                content_hash=chunk.content_hash,
                keyword_rank=float(r),
            ))

        return results
