"""Tests for the embedding abstraction layer (Phase 2G Step 4)."""

import pytest
import uuid

from recruiter_ai.infra.embeddings import (
    BatchEmbeddingResult,
    EmbeddingGateway,
    EmbeddingResult,
    EmbeddingError,
    FakeEmbeddingProvider,
)


@pytest.mark.asyncio
async def test_fake_provider_returns_correct_dimensions():
    """FakeEmbeddingProvider returns vectors of the configured dimension."""
    provider = FakeEmbeddingProvider(dimensions=256)
    result = await provider.embed_batch(texts=["hello world"], model="test-model")

    assert len(result.embeddings) == 1
    assert result.embeddings[0].dimensions == 256
    assert len(result.embeddings[0].vector) == 256
    assert result.model == "test-model"


@pytest.mark.asyncio
async def test_fake_provider_deterministic():
    """Same input text produces same vector (deterministic hash-based)."""
    provider = FakeEmbeddingProvider(dimensions=128)
    r1 = await provider.embed_batch(texts=["consistent input"], model="m")
    r2 = await provider.embed_batch(texts=["consistent input"], model="m")

    assert r1.embeddings[0].vector == r2.embeddings[0].vector


@pytest.mark.asyncio
async def test_fake_provider_different_texts_different_vectors():
    """Different texts produce different vectors."""
    provider = FakeEmbeddingProvider(dimensions=128)
    result = await provider.embed_batch(texts=["text A", "text B"], model="m")

    assert len(result.embeddings) == 2
    assert result.embeddings[0].vector != result.embeddings[1].vector


@pytest.mark.asyncio
async def test_fake_provider_batch_ordering():
    """Batch results are returned in the same order as input texts."""
    provider = FakeEmbeddingProvider(dimensions=64)
    texts = ["first", "second", "third"]
    result = await provider.embed_batch(texts=texts, model="m")

    assert len(result.embeddings) == 3
    # Each should have consistent output if called individually
    for i, text in enumerate(texts):
        single = await provider.embed_batch(texts=[text], model="m")
        assert result.embeddings[i].vector == single.embeddings[0].vector


@pytest.mark.asyncio
async def test_gateway_embed_single():
    """EmbeddingGateway.embed() wraps embed_batch for single text."""
    provider = FakeEmbeddingProvider(dimensions=128)
    gateway = EmbeddingGateway(provider=provider, model="test-model")

    org_id = uuid.uuid4()
    result = await gateway.embed("hello", organization_id=org_id)

    assert isinstance(result, EmbeddingResult)
    assert result.dimensions == 128
    assert result.model == "test-model"


@pytest.mark.asyncio
async def test_gateway_embed_batch():
    """EmbeddingGateway.embed_batch() returns BatchEmbeddingResult."""
    provider = FakeEmbeddingProvider(dimensions=256)
    gateway = EmbeddingGateway(provider=provider, model="test-model")

    org_id = uuid.uuid4()
    result = await gateway.embed_batch(
        ["text one", "text two", "text three"],
        organization_id=org_id,
    )

    assert isinstance(result, BatchEmbeddingResult)
    assert len(result.embeddings) == 3
    assert result.total_tokens is not None


@pytest.mark.asyncio
async def test_gateway_embed_empty_batch():
    """Empty batch returns empty result without calling provider."""
    provider = FakeEmbeddingProvider(dimensions=128)
    gateway = EmbeddingGateway(provider=provider, model="test-model")

    org_id = uuid.uuid4()
    result = await gateway.embed_batch([], organization_id=org_id)

    assert len(result.embeddings) == 0
    assert result.total_tokens == 0


@pytest.mark.asyncio
async def test_gateway_properties():
    """Gateway exposes model and provider names."""
    provider = FakeEmbeddingProvider(dimensions=128)
    gateway = EmbeddingGateway(provider=provider, model="my-embed-model")

    assert gateway.model_name == "my-embed-model"
    assert gateway.provider_name == "fake"


@pytest.mark.asyncio
async def test_gateway_wraps_provider_errors():
    """Provider exceptions are wrapped in EmbeddingError."""

    class FailingProvider:
        name = "failing"

        async def embed_batch(self, *, texts, model):
            raise RuntimeError("connection refused")

    gateway = EmbeddingGateway(provider=FailingProvider(), model="m")

    with pytest.raises(EmbeddingError, match="connection refused"):
        await gateway.embed("test", organization_id=uuid.uuid4())


@pytest.mark.asyncio
async def test_embedding_result_frozen():
    """EmbeddingResult is immutable."""
    result = EmbeddingResult(vector=[1.0, 2.0], model="m", dimensions=2)
    with pytest.raises(AttributeError):
        result.vector = [3.0]  # type: ignore


@pytest.mark.asyncio
async def test_vectors_are_normalized_range():
    """FakeEmbeddingProvider vectors are in [-1, 1] range."""
    provider = FakeEmbeddingProvider(dimensions=768)
    result = await provider.embed_batch(texts=["sample text for testing"], model="m")

    for val in result.embeddings[0].vector:
        assert -1.0 <= val <= 1.0, f"Vector value {val} out of range"
