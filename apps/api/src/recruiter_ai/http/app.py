from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from arq import create_pool
from arq.connections import RedisSettings

from recruiter_ai.http.errors import register_error_handlers
from recruiter_ai.http.routes import auth, candidates, health, hiring_goals, public, ideal_candidates
from recruiter_ai.http.routes import team as team_route
from recruiter_ai.infra.db import create_engine, create_session_factory
from recruiter_ai.infra.ratelimit import InMemoryRateLimiter, RedisRateLimiter
from recruiter_ai.infra.logging import configure_logging
from recruiter_ai.infra.settings import Settings, assert_production_ready, cors_origin_regex, cors_origins, get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = getattr(app.state, "settings", None) or get_settings()
    app.state.arq_pool = await create_pool(RedisSettings(host=settings.redis_host, port=settings.redis_port))
    # G-13: shared, Redis-backed rate limits across API processes.
    app.state.rate_limiter = RedisRateLimiter(app.state.arq_pool)
    yield
    if getattr(app.state, "dispose_engine", True):
        engine: AsyncEngine = app.state.engine
        await engine.dispose()
    if hasattr(app.state, "arq_pool"):
        await app.state.arq_pool.close()


def create_app(
    settings: Settings | None = None,
    *,
    engine: AsyncEngine | None = None,
    session_factory: async_sessionmaker | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    # G-18: refuse to boot in production with unsafe defaults.
    assert_production_ready(settings)
    configure_logging(settings.app_env)
    owns_engine = engine is None
    engine = engine or create_engine(settings)
    session_factory = session_factory or create_session_factory(engine)

    # F23: the list of every endpoint is for developers, not for the public.
    private = {"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.app_env == "production" else {}
    app = FastAPI(title="Recruiter AI API", version="0.1.0", lifespan=lifespan, **private)
    
    from fastapi.middleware.cors import CORSMiddleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins(settings),
        allow_origin_regex=cors_origin_regex(settings),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.settings = settings
    # Replaced by the Redis-backed limiter in the lifespan.
    app.state.rate_limiter = InMemoryRateLimiter()
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.dispose_engine = owns_engine
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(hiring_goals.router)
    app.include_router(ideal_candidates.router)
    app.include_router(candidates.router)
    # G-33: test-only endpoints are never mounted in production.
    if settings.app_env in ("development", "test"):
        app.include_router(candidates.test_router)
    app.include_router(public.router)
    from recruiter_ai.http.routes import screening
    app.include_router(screening.router, prefix="/v1")
    from recruiter_ai.http.routes import screening_approval
    app.include_router(screening_approval.router)
    from recruiter_ai.http.routes import recruiter_actions
    app.include_router(recruiter_actions.router)
    # B-01: who is waiting on whom, across the workspace.
    from recruiter_ai.http.routes import next_steps as next_steps_route
    from recruiter_ai.http.routes import inbound as inbound_route
    from recruiter_ai.http.routes import people as people_route
    from recruiter_ai.http.routes import role_reviews as role_reviews_route
    from recruiter_ai.http.routes import role_signals as role_signals_route
    app.include_router(next_steps_route.router)
    app.include_router(role_signals_route.router)
    app.include_router(people_route.router)
    app.include_router(inbound_route.router)
    app.include_router(role_reviews_route.router)
    app.include_router(role_reviews_route.public_router)
    from recruiter_ai.http.routes import label_reviews as label_reviews_route
    app.include_router(label_reviews_route.public_router)
    app.include_router(label_reviews_route.router)
    from recruiter_ai.http.routes import search_room
    app.include_router(search_room.router)
    from recruiter_ai.http.routes import settings as settings_route
    app.include_router(settings_route.router)
    app.include_router(team_route.router)
    from recruiter_ai.http.routes import sourcing
    app.include_router(sourcing.router)
    app.include_router(sourcing.ops_router)
    from recruiter_ai.http.routes import candidate_import, rediscovery
    app.include_router(rediscovery.router)
    app.include_router(candidate_import.router)
    from recruiter_ai.http.routes import journey
    app.include_router(journey.router)
    app.include_router(journey.public_router)
    from recruiter_ai.http.routes import calendar as calendar_route
    app.include_router(calendar_route.router)
    from recruiter_ai.http.routes import feedback as feedback_route
    app.include_router(feedback_route.router)
    # D31: posting channels, ATS import, feedback from outside interviewers.
    from recruiter_ai.http.routes import distribution as distribution_route
    from recruiter_ai.http.routes import feedback_requests as feedback_requests_route
    from recruiter_ai.http.routes import greenhouse as greenhouse_route
    app.include_router(distribution_route.router)
    app.include_router(greenhouse_route.router)
    app.include_router(feedback_requests_route.router)
    app.include_router(feedback_requests_route.public_router)
    # D30: the staff admin API (Recruiter AI staff only; 404 for everyone else).
    from recruiter_ai.http.routes import platform as platform_route
    app.include_router(platform_route.router)
    # D65: the Hire Benchmark Lab's staff view (synthetic data only; same D30 gate).
    from recruiter_ai.http.routes import benchmark as benchmark_route
    app.include_router(benchmark_route.router)
    return app

