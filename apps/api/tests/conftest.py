from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from recruiter_ai.http.app import create_app
from recruiter_ai.infra.db import create_engine, create_session_factory
from recruiter_ai.infra.settings import Settings, get_settings

TEST_DATABASE_URL = os.environ.get(
    "RECRUITER_AI_TEST_DATABASE_URL",
    "postgresql+asyncpg://recruiter_ai@127.0.0.1:5432/recruiter_ai_test",
)

# --- Hermetic test configuration --------------------------------------------
# Tests must never pick up a developer's real credentials or databases.
# 1. Never read `.env`. `Settings` resolves `.env` relative to the CWD, and
#    some code paths call `get_settings()` directly instead of using the
#    `settings` fixture (e.g. the email task, the sourcing diagnostics route).
#    This changes the test process only; production settings are untouched.
Settings.model_config["env_file"] = None
# 2. Remove credentials that settings or third-party SDKs (boto3, openai,
#    anthropic, google-genai) would otherwise read from the OS environment.
_CREDENTIAL_ENV_VARS = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "RESEND_API_KEY",
    "STORAGE_S3_ACCESS_KEY_ID",
    "STORAGE_S3_SECRET_ACCESS_KEY",
    "STORAGE_S3_ENDPOINT_URL",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_PROFILE",
    "GMAIL_APP_PASSWORD",
    "ZOHO_CLIENT_SECRET",
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "MICROSOFT_OAUTH_CLIENT_ID",
    "MICROSOFT_OAUTH_CLIENT_SECRET",
    "CALENDAR_TOKEN_KEY",
    "CALENDAR_PROVIDER_MODE",
    "ATS_ENCRYPTION_KEY",
)
for _name in _CREDENTIAL_ENV_VARS:
    os.environ.pop(_name, None)
# Keep boto3 away from ~/.aws credentials and the instance-metadata endpoint.
os.environ["AWS_SHARED_CREDENTIALS_FILE"] = os.devnull
os.environ["AWS_CONFIG_FILE"] = os.devnull
os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
# 3. Safe dummy values for everything else settings read directly.
os.environ["APP_ENV"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-please-change"
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["STORAGE_BACKEND"] = "local"
os.environ["LLM_DEFAULT_PROVIDER"] = "gemini"
get_settings.cache_clear()


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        secret_key="test-secret-key-please-change",
        database_url=TEST_DATABASE_URL,
        cookie_secure=False,
        cookie_samesite="lax",
    )


@pytest.fixture(scope="session")
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(settings, null_pool=True)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(engine)


# What every test starts without: these tables, and every table that refers to them.
_CLEANED = (
    "attention_items",
    "extension_tokens",
    "sourcing_candidate_links",
    "sourcing_runs",
    "candidate_applications",
    "candidates",
    "requirements",
    "roles",
    "hiring_goals",
    "public_jobs",
    "investigations",
    "investigation_communications",
    "sessions",
    "recruiter_profiles",
    "memberships",
    "users",
    "organizations",
)
# The tables `TRUNCATE ... CASCADE` would empty, found the same way (foreign keys, followed to the end),
# but only the ones holding rows are touched. TRUNCATE writes new files for every table and index each
# time (about 280), which took most of the suite's time when several suites ran at once.
_CLEAN_SQL = text(
    """
    DO $$
    DECLARE t regclass; used boolean;
    BEGIN
      SET LOCAL session_replication_role = replica;  -- the order of the deletes does not matter
      FOR t IN
        WITH RECURSIVE reached(id) AS (
          SELECT unnest(ARRAY[%s]::regclass[])::oid
          UNION SELECT c.conrelid FROM pg_constraint c JOIN reached r ON c.confrelid = r.id WHERE c.contype = 'f'
        ) SELECT id::regclass FROM reached
      LOOP
        EXECUTE format('SELECT EXISTS (SELECT 1 FROM %%s)', t) INTO used;
        IF used THEN EXECUTE format('DELETE FROM %%s', t); END IF;
      END LOOP;
    END $$
    """
    % ", ".join(f"'{name}'" for name in _CLEANED)
)


@pytest.fixture(autouse=True)
async def clean_db(engine: AsyncEngine) -> AsyncIterator[None]:
    yield
    async with engine.begin() as conn:
        await conn.execute(_CLEAN_SQL)


@pytest.fixture
def app(settings: Settings, engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]):
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider
    
    application = create_app(settings, engine=engine, session_factory=session_factory)
    
    # Provide a fake LLM gateway
    fake_payload = {
        "title": "test", 
        "summary": "A great role", 
        "function_label": "Software Engineering", 
        "seniority": "Senior", 
        "location": "Remote", 
        "requirements": [],
        "candidate_name": "Fake Name",
        "candidate_name_source_span": "Fake Name",
        "spans": [],
        "function_state": "supported",
        "function_confidence": "known",
        "judgments": [],
        "narrative": "A strong backend engineer with distributed systems experience.",
        "characteristics": [],
        "decision_type": "needs_investigation",
        "reason": "Test reason",
        "next_action": "Test action"
    }
    fake_provider = FakeProvider("gemini", fake_payload)
    fake_gateway = build_gateway(settings, {"gemini": fake_provider})
    application.dependency_overrides[get_llm] = lambda: fake_gateway

    # Provide a fake embedding gateway (deterministic, offline). Production
    # still fails loudly via `build_embedding_gateway` when no provider is
    # configured; this override exists only in the test application.
    from recruiter_ai.http.deps import get_embedding_gateway
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider

    fake_embedding_gateway = EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake")
    application.dependency_overrides[get_embedding_gateway] = lambda: fake_embedding_gateway

    from unittest.mock import AsyncMock
    application.state.arq_pool = AsyncMock()
    
    return application


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


async def register_user(
    client: AsyncClient,
    *,
    email: str,
    organization_name: str,
    password: str = "password123",
    name: str = "Recruiter",
) -> dict[str, str]:
    response = await client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "name": name,
            "organization_name": organization_name,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
async def session(session_factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest.fixture
async def auth_headers(client: AsyncClient) -> dict[str, str]:
    await register_user(
        client,
        email="test@example.com",
        organization_name="Test Org",
        password="password123",
    )
    resp = await client.post(
        "/v1/auth/login",
        json={"email": "test@example.com", "password": "password123"},
    )
    assert resp.status_code == 200
    # login sets a session cookie, but httpx AsyncClient handles cookies automatically
    # we just need to return empty dict or the client will have cookies
    return {}


async def add_must_have(client, goal_id, headers=None, name: str = "Python backend development") -> None:
    """Give a search one must-have through the real API. Publishing refuses a
    search without one (audit 2026-12: it would otherwise recommend everyone)."""
    res = await client.put(
        f"/v1/hiring-goals/{goal_id}/requirements",
        headers=headers,
        json={"requirements": [{
            "name": name, "description": f"{name}.", "importance": "must_have", "type": "skill",
            "source": "recruiter", "confirmation_state": "confirmed",
        }]},
    )
    assert res.status_code == 200, res.text
