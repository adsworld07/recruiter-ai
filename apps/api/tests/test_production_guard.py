"""G-18: the API refuses to start in production with unsafe configuration,
and CORS origins come from configuration."""

from __future__ import annotations

import pytest

from recruiter_ai.infra.settings import (
    Settings,
    assert_production_ready,
    cors_origin_regex,
    cors_origins,
    production_config_problems,
)


def _prod(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        app_env="production",
        secret_key="s" * 48,
        cookie_secure=True,
        app_url="https://app.example.com",
        cors_allowed_origins="https://app.example.com",
        database_url="postgresql+asyncpg://recruiter_ai@db.internal:5432/recruiter_ai",
        gemini_api_key="g-key",
        resend_api_key="re-key",
        storage_backend="s3",
    )
    values.update(overrides)
    return Settings(**values)


def test_safe_production_config_boots() -> None:
    assert production_config_problems(_prod()) == []
    assert_production_ready(_prod())


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"secret_key": "dev-only-change-me"}, "SECRET_KEY"),
        ({"secret_key": "short"}, "SECRET_KEY"),
        ({"secret_key": "change-me-to-a-secure-random-string-at-least-32-chars-long"}, "SECRET_KEY"),
        ({"cookie_secure": False}, "COOKIE_SECURE"),
        ({"app_url": "http://localhost:3000"}, "APP_URL"),
        ({"app_url": "http://app.example.com"}, "APP_URL"),
        ({"cors_allowed_origins": "https://app.example.com,http://localhost:3000"}, "CORS_ALLOWED_ORIGINS"),
        ({"cors_allowed_origins": ""}, "CORS_ALLOWED_ORIGINS"),
        ({"database_url": "postgresql+asyncpg://u@127.0.0.1:5432/x"}, "DATABASE_URL"),
    ],
)
def test_each_unsafe_setting_blocks_production_boot(override, fragment) -> None:
    settings = _prod(**override)
    with pytest.raises(RuntimeError) as excinfo:
        assert_production_ready(settings)
    assert fragment in str(excinfo.value)
    # The error never echoes the secret itself.
    assert settings.secret_key.get_secret_value() not in str(excinfo.value) or len(settings.secret_key.get_secret_value()) < 8


def test_unset_app_env_is_treated_as_production(monkeypatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    settings = Settings(_env_file=None)
    assert settings.app_env == "production"
    with pytest.raises(RuntimeError):
        assert_production_ready(settings)


def test_development_and_test_are_not_blocked() -> None:
    for env in ("development", "test"):
        assert_production_ready(Settings(_env_file=None, app_env=env))


def test_cors_comes_from_configuration() -> None:
    s = _prod(cors_allowed_origins="https://a.example.com, https://b.example.com", cors_extension_ids="abcdefghijklmnop")
    assert cors_origins(s) == ["https://a.example.com", "https://b.example.com"]
    assert cors_origin_regex(s) == r"^chrome-extension://(abcdefghijklmnop)$"


def test_production_allows_no_extension_origin_unless_configured() -> None:
    assert cors_origin_regex(_prod()) is None
    assert cors_origin_regex(Settings(_env_file=None, app_env="development")) == r"^chrome-extension://.*"


async def test_cors_headers_follow_configuration(engine, session_factory) -> None:
    from unittest.mock import AsyncMock, patch

    from httpx import ASGITransport, AsyncClient

    from recruiter_ai.http.app import create_app

    settings = _prod()
    with patch("recruiter_ai.http.app.assert_production_ready"):
        application = create_app(settings, engine=engine, session_factory=session_factory)
    application.state.arq_pool = AsyncMock()
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as ac:
        allowed = await ac.options(
            "/livez", headers={"Origin": "https://app.example.com", "Access-Control-Request-Method": "GET"}
        )
        denied = await ac.options(
            "/livez", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"}
        )
        ext = await ac.options(
            "/livez", headers={"Origin": "chrome-extension://someid", "Access-Control-Request-Method": "GET"}
        )
    assert allowed.headers.get("access-control-allow-origin") == "https://app.example.com"
    assert "access-control-allow-origin" not in denied.headers
    assert "access-control-allow-origin" not in ext.headers
