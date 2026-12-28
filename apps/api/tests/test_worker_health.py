"""F6 (CTO review 2026-12-23): with the worker killed, the health check went on
saying "ready" and "workers up" for up to an hour, and nobody was told."""

from __future__ import annotations

import asyncio

import pytest
from arq import create_pool
from arq.connections import RedisSettings
from httpx import ASGITransport, AsyncClient

from recruiter_ai import worker
from recruiter_ai.infra import heartbeat


@pytest.fixture
async def redis(settings):
    pool = await create_pool(RedisSettings(host=worker.get_settings().redis_host, port=worker.get_settings().redis_port))
    await pool.delete(heartbeat.KEY)
    yield pool
    await pool.delete(heartbeat.KEY)
    await pool.aclose()


@pytest.fixture
async def ready(app, redis):
    app.state.arq_pool = redis
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        async def ask():
            res = await c.get("/readyz")
            return res.status_code, res.json()["components"]["workers"]
        yield ask


async def test_a_dead_worker_makes_the_service_not_ready_within_two_minutes(ready, redis, monkeypatch) -> None:
    monkeypatch.setattr(worker, "build_embedding_gateway", lambda _s: None)
    ctx = {"redis": redis}
    await worker.startup(ctx)
    assert await ready() == (200, "up")
    # It dies without a word: nothing renews its sign of life any more.
    ctx["heartbeat"].cancel()
    await asyncio.gather(ctx["heartbeat"], return_exceptions=True)
    assert 0 < await redis.pttl(heartbeat.KEY) <= 100_000  # gone in under 2 minutes, by itself
    await redis.delete(heartbeat.KEY)
    assert await ready() == (503, "down")
    await worker.shutdown(ctx)


async def test_the_sign_of_life_is_renewed_well_before_it_runs_out(redis, monkeypatch) -> None:
    monkeypatch.setattr(heartbeat, "EVERY_SECONDS", 0.05)
    task = asyncio.create_task(heartbeat.keep_beating(redis))
    await asyncio.sleep(0.02)
    await redis.expire(heartbeat.KEY, 1)
    await asyncio.sleep(0.15)
    assert await redis.ttl(heartbeat.KEY) > 60
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert heartbeat.LASTS_SECONDS >= 4 * 20


async def test_a_moment_without_redis_does_not_end_it(redis, monkeypatch) -> None:
    monkeypatch.setattr(heartbeat, "EVERY_SECONDS", 0.02)
    calls = []

    class Flaky:
        async def set(self, *a, **k):
            calls.append(1)
            if len(calls) < 3:
                raise ConnectionError("redis is restarting")
            return await redis.set(*a, **k)

    task = asyncio.create_task(heartbeat.keep_beating(Flaky()))
    await asyncio.sleep(0.2)
    assert await redis.get(heartbeat.KEY)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_a_local_worker_starts_without_an_ai_key_and_says_what_will_not_work(redis, capsys) -> None:
    from uuid import uuid4

    from recruiter_ai.infra.embeddings import EmbeddingError

    ctx = {"redis": redis}
    await worker.startup(ctx)
    try:
        assert "No AI key is set" in capsys.readouterr().out
        with pytest.raises(EmbeddingError, match="Set GEMINI_API_KEY"):
            await ctx["embedding_gateway"].embed("text", organization_id=uuid4())
    finally:
        await worker.shutdown(ctx)
        await redis.delete(heartbeat.KEY)


async def test_a_production_worker_still_refuses_to_start_without_an_ai_key(redis, monkeypatch) -> None:
    from recruiter_ai.infra.embeddings import EmbeddingProviderNotConfigured

    settings = worker.get_settings().model_copy(update={"app_env": "production"})
    monkeypatch.setattr(worker, "get_settings", lambda: settings)
    monkeypatch.setattr(worker, "assert_production_ready", lambda _s: None)
    ctx = {"redis": redis}
    with pytest.raises(EmbeddingProviderNotConfigured):
        await worker.startup(ctx)
    await worker.shutdown(ctx)
