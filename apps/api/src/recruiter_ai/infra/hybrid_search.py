"""
Phase 2G — Hybrid search layer.

Combines vector semantic search and keyword search using Reciprocal Rank Fusion (RRF).

Architecture:
    EmbeddingGateway (embed text)
         ↓
    Vector Search + Keyword Search (run concurrently)
         ↓
    RRF Merger
         ↓
    Ranked ChunkSearchResult list
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from recruiter_ai.infra.embeddings import EmbeddingGateway
from recruiter_ai.infra.keyword_search import search_chunks_by_keyword
from recruiter_ai.infra.retrieval import search_chunks_by_vector, ChunkSearchResult


@dataclass(frozen=True, slots=True)
class HybridSearchResult:
    """A single chunk returned from hybrid search."""
    chunk: ChunkSearchResult
    rrf_score: float


async def search_chunks_hybrid(
    session_factory: async_sessionmaker[AsyncSession],
    embedding_gateway: EmbeddingGateway,
    *,
    query_text: str,
    organization_id: UUID,
    hiring_goal_id: UUID | None = None,
    candidate_id: UUID | None = None,
    document_id: UUID | None = None,
    top_k: int = 10,
    rrf_k: int = 60,
    semantic_weight: float = 1.0,
    keyword_weight: float = 1.0,
) -> list[HybridSearchResult]:
    """
    Search chunks using both vector similarity and keyword ranking, merging
    the results with Reciprocal Rank Fusion (RRF).

    Tenant isolation is strictly maintained.
    """
    if not query_text.strip():
        return []

    # 1. Start vector search by first computing the embedding
    embedding_coro = embedding_gateway.embed(query_text, organization_id=organization_id)

    # 2. Start keyword search concurrently while waiting for the embedding
    keyword_coro = search_chunks_by_keyword(
        session_factory,
        query_text=query_text,
        organization_id=organization_id,
        hiring_goal_id=hiring_goal_id,
        candidate_id=candidate_id,
        document_id=document_id,
        top_k=top_k * 2,  # Fetch more to allow good fusion
    )

    embedding_result, keyword_results = await asyncio.gather(embedding_coro, keyword_coro)

    # 3. Now run vector search
    vector_results = await search_chunks_by_vector(
        session_factory,
        query_vector=embedding_result.vector,
        organization_id=organization_id,
        hiring_goal_id=hiring_goal_id,
        candidate_id=candidate_id,
        document_id=document_id,
        top_k=top_k * 2,
    )

    # 4. RRF Merging
    # Group results by chunk_id
    chunks_by_id: dict[UUID, ChunkSearchResult] = {}
    
    # Store ranks (1-indexed)
    vector_ranks: dict[UUID, int] = {}
    keyword_ranks: dict[UUID, int] = {}

    for i, res in enumerate(vector_results):
        vector_ranks[res.chunk_id] = i + 1
        chunks_by_id[res.chunk_id] = res

    for i, kw_res in enumerate(keyword_results):
        keyword_ranks[kw_res.chunk_id] = i + 1
        if kw_res.chunk_id not in chunks_by_id:
            # We map KeywordSearchResult to ChunkSearchResult structure
            # (In production, both search functions should return identical base structs)
            chunks_by_id[kw_res.chunk_id] = ChunkSearchResult(
                chunk_id=kw_res.chunk_id,
                document_id=kw_res.document_id,
                organization_id=kw_res.organization_id,
                chunk_index=kw_res.chunk_index,
                section=kw_res.section,
                company=kw_res.company,
                role=kw_res.role,
                source_text=kw_res.source_text,
                source_start=kw_res.source_start,
                source_end=kw_res.source_end,
                content_hash=kw_res.content_hash,
                similarity_score=0.0,  # Missing vector score
            )

    # Compute RRF score for each unique chunk
    hybrid_results = []
    for chunk_id, chunk in chunks_by_id.items():
        v_rank = vector_ranks.get(chunk_id)
        k_rank = keyword_ranks.get(chunk_id)

        v_score = 0.0
        if v_rank is not None:
            v_score = semantic_weight * (1.0 / (rrf_k + v_rank))

        k_score = 0.0
        if k_rank is not None:
            k_score = keyword_weight * (1.0 / (rrf_k + k_rank))

        rrf_score = v_score + k_score

        hybrid_results.append(HybridSearchResult(chunk=chunk, rrf_score=rrf_score))

    # 5. Sort by combined score descending and take top_k
    hybrid_results.sort(key=lambda x: x.rrf_score, reverse=True)
    return hybrid_results[:top_k]
