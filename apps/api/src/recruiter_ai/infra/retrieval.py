"""
Phase 2G — Vector retrieval layer.

Provides tenant-scoped vector similarity search over ResumeChunks using pgvector.

Architecture:
    EmbeddingGateway (embed text)
         ↓
    VectorRetriever (search by similarity)
         ↓
    ResumeChunk rows with scores

Principles:
    - Every query is scoped by organization_id (tenant isolation).
    - Candidate scoping is optional (cross-candidate search within an org).
    - The retriever does NOT call the embedding gateway — the caller embeds
      the query and passes the vector. This keeps the retriever pure-DB.
    - Results are returned as typed dataclasses, never raw ORM objects.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from recruiter_ai.domain.models.evidence import ResumeChunk


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class ChunkSearchResult:
    """A single chunk returned from vector similarity search."""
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
    similarity_score: float


# ---------------------------------------------------------------------------
# Indexing: embed and store vectors for chunks
# ---------------------------------------------------------------------------

async def index_chunks(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    chunk_ids: list[UUID],
    vectors: list[list[float]],
    embedding_model: str,
    embedding_version: str,
) -> int:
    """
    Store embedding vectors for the given chunk IDs.

    Returns the number of chunks updated.
    This is called after the EmbeddingGateway produces vectors.
    """
    if len(chunk_ids) != len(vectors):
        raise ValueError(
            f"chunk_ids ({len(chunk_ids)}) and vectors ({len(vectors)}) must have same length"
        )

    if not chunk_ids:
        return 0

    now = datetime.now(UTC)
    updated = 0

    async with session_factory() as session:
        for chunk_id, vector in zip(chunk_ids, vectors):
            result = await session.execute(
                update(ResumeChunk)
                .where(ResumeChunk.id == chunk_id)
                .values(
                    embedding=vector,
                    embedding_model=embedding_model,
                    embedding_version=embedding_version,
                    indexed_at=now,
                )
            )
            updated += result.rowcount

        await session.commit()

    return updated


# ---------------------------------------------------------------------------
# Vector retrieval
# ---------------------------------------------------------------------------

async def search_chunks_by_vector(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    query_vector: list[float],
    organization_id: UUID,
    hiring_goal_id: UUID | None = None,
    candidate_id: UUID | None = None,
    document_id: UUID | None = None,
    top_k: int = 10,
    similarity_threshold: float | None = None,
) -> list[ChunkSearchResult]:
    """
    Find the top-k most similar chunks to the query vector.

    Tenant isolation: always filtered by organization_id.
    Optional filters: candidate_id, document_id.

    Uses cosine distance (pgvector <=> operator).
    """
    from recruiter_ai.domain.models.evidence import ResumeDocument

    # pgvector cosine distance: lower = more similar
    # We convert to similarity score: 1 - distance
    cosine_distance = ResumeChunk.embedding.cosine_distance(query_vector)

    stmt = (
        select(
            ResumeChunk,
            (1 - cosine_distance).label("similarity"),
        )
        .where(
            ResumeChunk.organization_id == organization_id,
            ResumeChunk.embedding.is_not(None),
        )
        .order_by(cosine_distance)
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

    if similarity_threshold is not None:
        stmt = stmt.where((1 - cosine_distance) >= similarity_threshold)

    async with session_factory() as session:
        rows = await session.execute(stmt)
        results = []
        for chunk, similarity in rows:
            results.append(ChunkSearchResult(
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
                similarity_score=float(similarity),
            ))

        return results


# ---------------------------------------------------------------------------
# Convenience: embed + search in one call
# ---------------------------------------------------------------------------

async def search_chunks(
    session_factory: async_sessionmaker[AsyncSession],
    embedding_gateway,  # EmbeddingGateway — not typed to avoid circular import
    *,
    query_text: str,
    organization_id: UUID,
    candidate_id: UUID | None = None,
    document_id: UUID | None = None,
    top_k: int = 10,
    similarity_threshold: float | None = None,
) -> list[ChunkSearchResult]:
    """
    Embed a query and find the most similar chunks.

    This is the primary entry point for RAG retrieval.
    """
    embedding_result = await embedding_gateway.embed(
        query_text,
        organization_id=organization_id,
    )

    return await search_chunks_by_vector(
        session_factory,
        query_vector=embedding_result.vector,
        organization_id=organization_id,
        candidate_id=candidate_id,
        document_id=document_id,
        top_k=top_k,
        similarity_threshold=similarity_threshold,
    )


# ---------------------------------------------------------------------------
# Indexing pipeline: embed all un-indexed chunks for a document
# ---------------------------------------------------------------------------

async def index_document_chunks(
    session_factory: async_sessionmaker[AsyncSession],
    embedding_gateway,  # EmbeddingGateway
    *,
    document_id: UUID,
    organization_id: UUID,
) -> int:
    """
    Embed and index all un-indexed chunks for a given document.

    Returns the number of chunks indexed.
    """
    async with session_factory() as session:
        stmt = (
            select(ResumeChunk)
            .where(
                ResumeChunk.document_id == document_id,
                ResumeChunk.organization_id == organization_id,
                ResumeChunk.embedding.is_(None),
            )
            .order_by(ResumeChunk.chunk_index)
        )
        result = await session.scalars(stmt)
        chunks = list(result)

    if not chunks:
        return 0

    # Batch embed all chunk texts
    texts = [chunk.source_text for chunk in chunks]
    batch_result = await embedding_gateway.embed_batch(
        texts,
        organization_id=organization_id,
    )

    # Store the vectors
    return await index_chunks(
        session_factory,
        chunk_ids=[chunk.id for chunk in chunks],
        vectors=[emb.vector for emb in batch_result.embeddings],
        embedding_model=embedding_gateway.model_name,
        embedding_version="v1",
    )
