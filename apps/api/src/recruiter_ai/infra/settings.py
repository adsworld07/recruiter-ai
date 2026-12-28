from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Fail-closed (G-18): an unset APP_ENV is treated as production, so a
    # deployment that forgets it refuses to boot with unsafe defaults instead
    # of silently running in development mode. Local dev, compose and tests
    # set APP_ENV explicitly.
    app_env: Literal["development", "test", "production"] = "production"
    secret_key: SecretStr = Field(default=SecretStr("dev-only-change-me"))
    database_url: str = "postgresql+asyncpg://recruiter_ai@127.0.0.1:5432/recruiter_ai"

    cookie_name: str = "recruiter_ai_session"
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    session_ttl_seconds: int = 60 * 60 * 24 * 14

    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    upload_dir: str = "/tmp/recruiter_ai_uploads"

    # Storage Backend Configuration
    storage_backend: Literal["local", "s3"] = "local"
    storage_s3_endpoint_url: str | None = None
    storage_s3_bucket: str = "recruiter-ai-resumes"
    storage_s3_region: str = "us-east-1"
    storage_s3_access_key_id: SecretStr | None = None
    storage_s3_secret_access_key: SecretStr | None = None

    # Worker Lease & Recovery Configuration
    job_lease_seconds: int = 180

    gemini_api_key: SecretStr | None = None
    llm_default_provider: Literal["anthropic", "openai", "gemini"] = "gemini"
    llm_model_config_version: str = "llm-config-v1"
    llm_understand_model: str = "gemini-3.5-flash-lite"
    llm_extract_model: str = "gemini-3.5-flash-lite"
    llm_judge_model: str = "gemini-3.5-flash-lite"
    llm_synthesize_model: str = "gemini-3.5-flash-lite"
    # G-35: per-call limit for any model request.
    llm_call_timeout_seconds: float = 90.0
    # Model calls one workspace may make per UTC day (about 3.3 per candidate).
    # Protects every other workspace's share of the provider quota and bounds
    # spend. Reaching it defers candidate reading to the next day; nothing is
    # judged on less evidence and no one is rejected.
    llm_daily_calls_per_organization: int = Field(default=3000, ge=1)
    # Model calls across ALL workspaces per UTC day: the ceiling on total
    # spend, whatever the number of workspaces. Same behaviour as the
    # per-workspace limit when reached (reading waits for the reset).
    llm_daily_calls_total: int = Field(default=20000, ge=1)
    # F7: model calls per UTC day spent on people who applied through ONE public
    # job page (about 300 applicants), so a flood of fake applications to one
    # page cannot use up the two limits above. Reading waits for the reset.
    llm_daily_calls_per_public_job: int = Field(default=1000, ge=1)

    # Who may create a new workspace (pilot). Invited teammates always join.
    # Comma-separated. A sign-up is accepted when its email domain is listed
    # in REGISTRATION_ALLOWED_DOMAINS or it carries one of REGISTRATION_CODES.
    # With neither set, production accepts no new workspaces (invitations
    # still work) and other environments accept anyone.
    registration_allowed_domains: str = ""
    registration_codes: SecretStr | None = None

    # Where "Report a problem" is sent (it is always stored as well).
    support_email: str | None = None
    # D30: list prices for the admin dashboard's AI cost estimate, JSON
    # {"model-prefix": [input_usd_per_mtok, output_usd_per_mtok]}; merged over
    # the defaults in platform/pricing.py.
    llm_prices_usd_per_mtok: str = ""
    # D65 (amended 2026-12-21): live Hire Benchmark Lab runs an owner may start
    # from /admin/benchmark per UTC day, across the server. 0 means none.
    benchmark_live_runs_per_day: int = Field(default=3, ge=0)

    # CORS (G-18). Comma-separated lists so they can be set from plain env vars.
    cors_allowed_origins: str = (
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3002,http://127.0.0.1:3002"
    )
    # Chrome extension ids allowed to call the API. Empty outside production
    # means any extension origin (developer convenience); in production an
    # empty value means no extension origin is allowed.
    cors_extension_ids: str = ""
    # Rate limits count the address our own proxy (Caddy, a load balancer) saw
    # connect. Enable only behind one that writes X-Forwarded-For itself.
    trust_forwarded_for: bool = False
    # F7: shared with the website (Vercel env PROXY_SECRET), whose word for the
    # visitor's address is taken only with it. `openssl rand -hex 32`.
    proxy_secret: SecretStr | None = None

    resend_api_key: SecretStr | None = None
    from_email: str = "no-reply@recruiter-ai.example"
    # B-16: the domain whose mail Resend receives for us, and its webhook secret
    # ("whsec_…"). Both unset: roles have no forwarding address, and say so.
    inbound_domain: str | None = None
    resend_webhook_secret: SecretStr | None = None
    app_url: str = "http://localhost:3000"

    # Calendar sync (D28). Each provider is available once its OAuth client is
    # set; a missing client is a credential fact shown in Settings, not a flag.
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: SecretStr | None = None
    microsoft_oauth_client_id: str | None = None
    microsoft_oauth_client_secret: SecretStr | None = None
    # 32 random bytes, base64. Encrypts stored calendar refresh tokens.
    # Required in production once any provider is configured.
    calendar_token_key: SecretStr | None = None
    # "fake" serves an in-memory calendar for development and tests only.
    calendar_provider_mode: Literal["live", "fake"] = "live"

    @field_validator(
        "gemini_api_key", "resend_api_key", "resend_webhook_secret", "inbound_domain", "storage_s3_access_key_id", "storage_s3_secret_access_key",
        "google_oauth_client_secret", "microsoft_oauth_client_secret", "calendar_token_key",
        "registration_codes", "proxy_secret",
        mode="before",
    )
    @classmethod
    def _empty_secret_is_unset(cls, value):
        # A secret store placeholder ("") means "not configured", so the code
        # paths that check for a key report it as missing instead of using "".
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        return value


DEFAULT_SECRET_KEYS = {"dev-only-change-me"}
MIN_SECRET_KEY_LENGTH = 32


def _split(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def registration_domains(settings: Settings) -> list[str]:
    return [d.lower().lstrip("@") for d in _split(settings.registration_allowed_domains)]


def registration_code_list(settings: Settings) -> list[str]:
    raw = settings.registration_codes.get_secret_value() if settings.registration_codes else ""
    return _split(raw)


def cors_origins(settings: Settings) -> list[str]:
    return _split(settings.cors_allowed_origins)


def cors_origin_regex(settings: Settings) -> str | None:
    ids = _split(settings.cors_extension_ids)
    if ids:
        import re

        return r"^chrome-extension://(" + "|".join(re.escape(i) for i in ids) + r")$"
    if settings.app_env == "production":
        return None
    return r"^chrome-extension://.*"


def _is_local(url: str) -> bool:
    lowered = url.lower()
    return "localhost" in lowered or "127.0.0.1" in lowered or "0.0.0.0" in lowered


def production_config_problems(settings: Settings) -> list[str]:
    """Unsafe settings that must never reach production (G-18). Never includes secret values."""
    problems: list[str] = []
    secret = settings.secret_key.get_secret_value()
    if secret in DEFAULT_SECRET_KEYS or "change-me" in secret.lower() or len(secret) < MIN_SECRET_KEY_LENGTH:
        problems.append(f"SECRET_KEY is a default or shorter than {MIN_SECRET_KEY_LENGTH} characters")
    if not settings.cookie_secure:
        problems.append("COOKIE_SECURE must be true")
    if _is_local(settings.app_url) or not settings.app_url.startswith("https://"):
        problems.append("APP_URL must be a public https:// URL")
    origins = cors_origins(settings)
    if not origins:
        problems.append("CORS_ALLOWED_ORIGINS must list the web app origin(s)")
    for origin in origins:
        if _is_local(origin) or not origin.startswith("https://"):
            problems.append(f"CORS_ALLOWED_ORIGINS contains a non-production origin: {origin}")
    if _is_local(settings.database_url):
        problems.append("DATABASE_URL points at a local database")
    if settings.llm_default_provider == "gemini" and settings.gemini_api_key is None:
        problems.append("GEMINI_API_KEY is required: without it no resume can be read")
    if settings.resend_api_key is None:
        problems.append(
            "RESEND_API_KEY is required: without it no candidate email, password reset or "
            "email verification can be sent"
        )
    if settings.storage_backend != "s3":
        problems.append("STORAGE_BACKEND must be s3: local files are lost when a container is replaced")
    if settings.trust_forwarded_for and (
        settings.proxy_secret is None or len(settings.proxy_secret.get_secret_value()) < MIN_SECRET_KEY_LENGTH
    ):
        problems.append(
            f"PROXY_SECRET ({MIN_SECRET_KEY_LENGTH}+ characters, the same as the website's) is required with "
            "TRUST_FORWARDED_FOR: without it every visitor shares one rate limit"
        )
    problems.extend(calendar_config_problems(settings))
    return problems


def calendar_config_problems(settings: Settings) -> list[str]:
    """Calendar sync settings that must never reach production (D28)."""
    problems: list[str] = []
    if settings.calendar_provider_mode == "fake":
        problems.append("CALENDAR_PROVIDER_MODE=fake is for development and tests only")
    configured = False
    for name, client_id, secret in (
        ("GOOGLE", settings.google_oauth_client_id, settings.google_oauth_client_secret),
        ("MICROSOFT", settings.microsoft_oauth_client_id, settings.microsoft_oauth_client_secret),
    ):
        if bool((client_id or "").strip()) != bool(secret):
            problems.append(f"{name}_OAUTH_CLIENT_ID and {name}_OAUTH_CLIENT_SECRET must be set together")
        configured = configured or bool((client_id or "").strip() and secret)
    if configured:
        key = settings.calendar_token_key
        if key is None:
            problems.append("CALENDAR_TOKEN_KEY is required when a calendar provider is configured")
        else:
            import base64
            import binascii

            try:
                if len(base64.b64decode(key.get_secret_value(), validate=True)) != 32:
                    raise ValueError
            except (ValueError, binascii.Error):
                problems.append("CALENDAR_TOKEN_KEY must be 32 bytes, base64-encoded")
    return problems


def assert_production_ready(settings: Settings) -> None:
    if settings.app_env != "production":
        return
    problems = production_config_problems(settings)
    if problems:
        raise RuntimeError(
            "Refusing to start in production with unsafe configuration: "
            + "; ".join(problems)
            + ". (For local development set APP_ENV=development.)"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
