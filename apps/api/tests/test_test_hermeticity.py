"""Guards for the hermetic test configuration set up in conftest.py.

Tests must never load a developer's `.env`, real provider credentials, or a
non-test database, and the test app must use offline embedding/LLM fakes.
"""

from __future__ import annotations

import os

import pytest

from recruiter_ai.http.deps import get_embedding_gateway, get_llm
from recruiter_ai.infra.embeddings import EmbeddingProviderNotConfigured, build_embedding_gateway
from recruiter_ai.infra.settings import Settings, get_settings

from tests.conftest import TEST_DATABASE_URL


def _assert_no_credentials(cfg: Settings) -> None:
    assert cfg.gemini_api_key is None
    assert cfg.resend_api_key is None
    assert cfg.storage_s3_access_key_id is None
    assert cfg.storage_s3_secret_access_key is None
    assert cfg.storage_backend == "local"
    assert cfg.database_url == TEST_DATABASE_URL
    assert cfg.app_env == "test"


def test_settings_fixture_has_no_real_credentials(settings: Settings) -> None:
    _assert_no_credentials(settings)


def test_get_settings_does_not_read_env_file() -> None:
    # Code paths that bypass the fixture (email task, diagnostics route) use this.
    get_settings.cache_clear()
    _assert_no_credentials(get_settings())
    assert Settings.model_config.get("env_file") is None


def test_credential_env_vars_are_absent() -> None:
    for name in (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "RESEND_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
    ):
        assert name not in os.environ, name


def test_test_app_uses_offline_fakes(app) -> None:
    assert get_embedding_gateway in app.dependency_overrides
    assert get_llm in app.dependency_overrides
    gateway = app.dependency_overrides[get_embedding_gateway]()
    assert gateway.model_name == "fake"
    assert gateway._provider.name == "fake"


def test_production_embedding_gateway_still_fails_loudly(settings: Settings) -> None:
    # The test override must not mask the production behaviour.
    with pytest.raises(EmbeddingProviderNotConfigured):
        build_embedding_gateway(settings)


def test_a_request_without_an_ai_key_says_the_ai_service_failed(settings: Settings) -> None:
    from recruiter_ai.llm.gateway import ProviderError

    with pytest.raises(ProviderError):
        get_embedding_gateway(settings)
