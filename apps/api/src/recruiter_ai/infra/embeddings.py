"""
Phase 2G — Provider-neutral embedding abstraction.

Architecture:
    EmbeddingProvider (Protocol)  ← provider-specific implementations
         ↓
    EmbeddingGateway              ← routes requests, enforces tenant isolation
         ↓
    EmbeddingResult               ← typed output with model metadata

Principles:
    - Every embedding request carries organization_id for audit/tenant scoping.
    - Batch embedding is the primary interface (single-text is a convenience wrapper).
    - Provider implementations are lazy-loaded and SDK-specific.
    - The gateway is injected via FastAPI dependency, same pattern as LLMGateway.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable
from uuid import UUID
import asyncio

from recruiter_ai.infra.settings import Settings
from recruiter_ai.llm.gateway import error_kind


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class EmbeddingResult:
    """One embedding vector with its provenance metadata."""
    vector: list[float]
    model: str
    dimensions: int
    token_count: int | None = None


@dataclass(frozen=True, slots=True)
class BatchEmbeddingResult:
    """Result of embedding multiple texts in one call."""
    embeddings: list[EmbeddingResult]
    model: str
    total_tokens: int | None = None


# ---------------------------------------------------------------------------
# Provider protocol
# ---------------------------------------------------------------------------

@runtime_checkable
class EmbeddingProvider(Protocol):
    """Interface that each embedding backend must implement."""

    name: str

    async def embed_batch(
        self,
        *,
        texts: list[str],
        model: str,
    ) -> BatchEmbeddingResult:
        """Embed a batch of texts. Returns one vector per input text, in order."""
        ...


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class EmbeddingError(Exception):
    """Raised when an embedding request fails. Not `log_safe`: a provider's
    words may quote the text being embedded (F25)."""


class EmbeddingProviderNotConfigured(EmbeddingError):
    """Raised when the requested provider is not available."""
    pass


# ---------------------------------------------------------------------------
# Gateway
# ---------------------------------------------------------------------------

class EmbeddingGateway:
    """
    Routes embedding requests to the configured provider.

    Usage:
        gateway = build_embedding_gateway(settings)
        result = await gateway.embed("some text", organization_id=org_id)
        batch = await gateway.embed_batch(["a", "b"], organization_id=org_id)
    """

    def __init__(
        self,
        *,
        provider: EmbeddingProvider,
        model: str,
        dimensions: int | None = None,
    ) -> None:
        self._provider = provider
        self._model = model
        self._dimensions = dimensions

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def provider_name(self) -> str:
        return self._provider.name

    async def embed(
        self,
        text: str,
        *,
        organization_id: UUID,
    ) -> EmbeddingResult:
        """Embed a single text. Convenience wrapper around embed_batch."""
        batch = await self.embed_batch([text], organization_id=organization_id)
        return batch.embeddings[0]

    async def embed_batch(
        self,
        texts: list[str],
        *,
        organization_id: UUID,
    ) -> BatchEmbeddingResult:
        """
        Embed multiple texts in one call.

        organization_id is required for audit logging and future per-tenant
        rate limiting. It is NOT sent to the provider — it stays in our layer.
        """
        if not texts:
            return BatchEmbeddingResult(embeddings=[], model=self._model, total_tokens=0)

        try:
            return await self._provider.embed_batch(
                texts=texts,
                model=self._model,
            )
        except Exception as exc:
            raise EmbeddingError(
                f"Embedding failed (provider={self._provider.name}, model={self._model}): {exc}"
            ) from exc


# ---------------------------------------------------------------------------
# Gemini provider
# ---------------------------------------------------------------------------

class GeminiEmbeddingProvider:
    """Embedding provider using Google's genai SDK (already installed)."""

    name = "gemini"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    async def embed_batch(
        self,
        *,
        texts: list[str],
        model: str,
    ) -> BatchEmbeddingResult:
        from google import genai

        client = genai.Client(api_key=self._api_key)

        results: list[EmbeddingResult] = []
        total_tokens = 0

        try:
            tasks = [
                client.aio.models.embed_content(
                    model=model,
                    contents=text,
                )
                for text in texts
            ]
            responses = await asyncio.gather(*tasks)
        except Exception as exc:
            raise EmbeddingError(f"Gemini embedding call failed: {error_kind(exc)}") from exc

        for response in responses:
            vec = list(response.embeddings[0].values)
            results.append(EmbeddingResult(
                vector=vec,
                model=model,
                dimensions=len(vec),
            ))

        return BatchEmbeddingResult(
            embeddings=results,
            model=model,
            total_tokens=total_tokens or None,
        )


# ---------------------------------------------------------------------------
# OpenAI provider
# ---------------------------------------------------------------------------

class OpenAIEmbeddingProvider:
    """Embedding provider using OpenAI's SDK."""

    name = "openai"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    async def embed_batch(
        self,
        *,
        texts: list[str],
        model: str,
    ) -> BatchEmbeddingResult:
        import openai

        client = openai.AsyncOpenAI(api_key=self._api_key)

        try:
            response = await client.embeddings.create(
                model=model,
                input=texts,
            )
        except Exception as exc:
            raise EmbeddingError(f"OpenAI embedding call failed: {error_kind(exc)}") from exc

        results: list[EmbeddingResult] = []
        for item in response.data:
            results.append(EmbeddingResult(
                vector=item.embedding,
                model=model,
                dimensions=len(item.embedding),
                token_count=response.usage.prompt_tokens // len(texts) if response.usage else None,
            ))

        return BatchEmbeddingResult(
            embeddings=results,
            model=model,
            total_tokens=response.usage.prompt_tokens if response.usage else None,
        )


# ---------------------------------------------------------------------------
# In-memory provider (for testing)
# ---------------------------------------------------------------------------

class FakeEmbeddingProvider:
    """Deterministic embedding provider for tests. Returns fixed-dimension zero vectors."""

    name = "fake"

    def __init__(self, dimensions: int = 768) -> None:
        self._dimensions = dimensions

    async def embed_batch(
        self,
        *,
        texts: list[str],
        model: str,
    ) -> BatchEmbeddingResult:
        results = []
        for text in texts:
            # Deterministic: hash-based pseudo-vector for reproducibility
            import hashlib
            h = hashlib.sha256(text.encode()).digest()
            # Use first `dimensions` bytes (cycling) to create a deterministic vector
            vec = []
            for i in range(self._dimensions):
                byte_val = h[i % len(h)]
                # Normalize to [-1, 1]
                vec.append((byte_val / 127.5) - 1.0)
            results.append(EmbeddingResult(
                vector=vec,
                model=model,
                dimensions=self._dimensions,
                token_count=len(text.split()),
            ))

        return BatchEmbeddingResult(
            embeddings=results,
            model=model,
            total_tokens=sum(len(t.split()) for t in texts),
        )


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

# Default embedding models per provider
DEFAULT_EMBEDDING_MODELS = {
    "gemini": "gemini-embedding-2",
    "openai": "text-embedding-3-small",
}


def build_embedding_gateway(
    settings: Settings,
    *,
    provider_override: EmbeddingProvider | None = None,
    model_override: str | None = None,
) -> EmbeddingGateway:
    """
    Build an EmbeddingGateway from application settings.

    Uses Gemini by default (since it's the configured LLM provider).
    Falls back to OpenAI if Gemini key is not available.
    """
    if provider_override is not None:
        model = model_override or "override"
        return EmbeddingGateway(provider=provider_override, model=model)

    provider_name = settings.llm_default_provider

    if provider_name == "gemini" and settings.gemini_api_key:
        provider = GeminiEmbeddingProvider(
            api_key=settings.gemini_api_key.get_secret_value()
        )
        model = model_override or DEFAULT_EMBEDDING_MODELS["gemini"]
    else:
        # Fallback: try OpenAI if available in settings
        openai_key = getattr(settings, "openai_api_key", None)
        if openai_key:
            provider = OpenAIEmbeddingProvider(
                api_key=openai_key.get_secret_value() if hasattr(openai_key, "get_secret_value") else str(openai_key)
            )
            model = model_override or DEFAULT_EMBEDDING_MODELS["openai"]
        else:
            raise EmbeddingProviderNotConfigured(
                "No embedding provider configured. Set GEMINI_API_KEY or OPENAI_API_KEY."
            )

    return EmbeddingGateway(provider=provider, model=model)


class _NoEmbeddingProvider:
    """Stands in when no key is set. Every request says so."""

    name = "none"

    async def embed_batch(self, *, texts: list[str], model: str) -> BatchEmbeddingResult:
        raise EmbeddingProviderNotConfigured(
            "No embedding provider configured. Set GEMINI_API_KEY or OPENAI_API_KEY."
        )


def unconfigured_embedding_gateway() -> EmbeddingGateway:
    """For a local worker with no AI key: it can start and do its other jobs,
    and only the jobs that need embeddings fail."""
    return EmbeddingGateway(provider=_NoEmbeddingProvider(), model="none")
