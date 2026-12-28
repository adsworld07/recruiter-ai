"""T3 security regressions: G-06 (no internal error detail in responses),
G-07 (processing-job route authenticated and tenant-scoped), G-33 (test-only
endpoints never mounted in production), plus a route inventory that fails when
a new route is added without authentication and is not explicitly public.
"""

from __future__ import annotations

import re
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from httpx import ASGITransport, AsyncClient

from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.http import errors as errors_module
from recruiter_ai.http.app import create_app
from recruiter_ai.http.deps import get_embedding_gateway, get_llm
from recruiter_ai.infra.settings import Settings

from tests.conftest import TEST_DATABASE_URL, register_user

TEST_ONLY_PATH = "/v1/test/applications/{application_id}/screening-response"

def _production_app(engine, session_factory):
    settings = Settings(
        _env_file=None,
        app_env="production",
        secret_key="p" * 48,
        database_url=TEST_DATABASE_URL,
        cookie_secure=True,
        app_url="https://app.example.com",
        cors_allowed_origins="https://app.example.com",
    )
    # The test database is local by design; only that check is bypassed here.
    with patch("recruiter_ai.http.app.assert_production_ready"):
        application = create_app(settings, engine=engine, session_factory=session_factory)
    # Never invoked for unauthenticated calls; present so dependency
    # resolution cannot fail for unrelated reasons before authentication.
    application.dependency_overrides[get_llm] = lambda: MagicMock()
    application.dependency_overrides[get_embedding_gateway] = lambda: MagicMock()
    application.state.arq_pool = AsyncMock()
    return application


def _concrete_path(template: str) -> str:
    return re.sub(r"\{[^}]+\}", str(uuid4()), template)


# ---------------------------------------------------------------- G-33


async def test_test_only_endpoint_not_mounted_in_production(engine, session_factory) -> None:
    prod = _production_app(engine, session_factory)
    assert TEST_ONLY_PATH not in prod.openapi()["paths"]
    async with AsyncClient(transport=ASGITransport(app=prod), base_url="http://test") as ac:
        response = await ac.post(_concrete_path(TEST_ONLY_PATH), json={"response_text": "x"})
    assert response.status_code == 404


def test_test_only_endpoint_mounted_in_test_env(app) -> None:
    assert TEST_ONLY_PATH in app.openapi()["paths"]


# ---------------------------------------------------------------- G-06


async def test_unhandled_error_returns_generic_body_with_correlation_id(app, monkeypatch) -> None:
    secret_detail = "db password=hunter2 at /srv/app/secret.py line 42"

    async def boom() -> None:
        raise RuntimeError(secret_detail)

    app.add_api_route("/__t3_boom", boom, methods=["GET"])

    logged: list[dict] = []

    class _CapturingLogger:
        def error(self, event: str, **kwargs) -> None:
            logged.append({"event": event, **kwargs})

    monkeypatch.setattr(errors_module, "logger", _CapturingLogger())

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        response = await ac.get("/__t3_boom")

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert body["error"]["message"] == "Something went wrong on our side. Try again in a moment."
    correlation_id = body["error"]["correlation_id"]
    assert re.fullmatch(r"[0-9a-f]{32}", correlation_id)
    assert response.headers["X-Correlation-ID"] == correlation_id
    for leaked in ("traceback", "Traceback", "RuntimeError", "hunter2", "secret.py"):
        assert leaked not in response.text

    # The detail is kept server-side, under the same correlation ID.
    assert len(logged) == 1
    assert logged[0]["correlation_id"] == correlation_id
    assert logged[0]["path"] == "/__t3_boom"
    assert isinstance(logged[0]["exc_info"], RuntimeError)


# ---------------------------------------------------------------- G-07


async def _create_application_with_job(client: AsyncClient, session_factory, org_id: str) -> str:
    """Published goal + candidate application + resume artifact + processing job."""
    from recruiter_ai.domain.models.evidence import ResumeArtifact
    from recruiter_ai.domain.models.hiring import HiringGoal

    goal_res = await client.post("/v1/hiring-goals", json={"title": "T3 goal", "description_raw": "Role."})
    assert goal_res.status_code == 201
    goal_id = goal_res.json()["id"]
    async with session_factory() as session:
        goal = await session.get(HiringGoal, UUID(goal_id))
        goal.status = "published"
        await session.commit()
    cand_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": "Synthetic Candidate", "email": "synthetic.candidate@example.com"},
    )
    assert cand_res.status_code == 201
    app_id = UUID(cand_res.json()["application_id"])
    cand_id = UUID(cand_res.json()["candidate_id"])

    async with session_factory() as session:
        artifact = ResumeArtifact(
            id=uuid4(),
            organization_id=UUID(org_id),
            candidate_id=cand_id,
            application_id=app_id,
            s3_key="t3/not-a-real-file.pdf",
            content_sha256="0" * 64,
            file_name="resume.pdf",
            mime_type="application/pdf",
            parse_status="pending",
        )
        session.add(artifact)
        await session.flush()
        job = CandidateProcessingJob(
            id=uuid4(),
            organization_id=UUID(org_id),
            hiring_goal_id=UUID(goal_id),
            application_id=app_id,
            resume_artifact_id=artifact.id,
        )
        session.add(job)
        await session.commit()
        return str(job.id)


async def test_processing_job_requires_authentication(app, client, session_factory) -> None:
    owner = await register_user(client, email="t3-owner@example.com", organization_name="T3 Owner Org")
    job_id = await _create_application_with_job(client, session_factory, owner["organization_id"])

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anonymous:
        response = await anonymous.get(f"/v1/processing-jobs/{job_id}")
    assert response.status_code == 401


async def test_processing_job_is_tenant_scoped(client, session_factory) -> None:
    owner = await register_user(client, email="t3-owner2@example.com", organization_name="T3 Owner Org 2")
    job_id = await _create_application_with_job(client, session_factory, owner["organization_id"])

    own = await client.get(f"/v1/processing-jobs/{job_id}")
    assert own.status_code == 200
    assert own.json()["id"] == job_id

    # Switch the client's session to another organization.
    await register_user(client, email="t3-other@example.com", organization_name="T3 Other Org")
    other = await client.get(f"/v1/processing-jobs/{job_id}")
    assert other.status_code == 404
    assert job_id not in other.text


# ---------------------------------------------------------------- route inventory

# Every route reachable without a recruiter session in the production app.
# Adding an entry here is a security decision and must be reviewed.
EXPECTED_PUBLIC_ROUTES: set[tuple[str, str]] = {
    # Health probes (no tenant data).
    ("GET", "/livez"),
    ("GET", "/readyz"),
    # Credential endpoints: they establish or revoke a session themselves.
    ("POST", "/v1/auth/register"),
    ("POST", "/v1/auth/login"),
    # Says whether anyone is signed in (200 either way); returns only the caller's own identity.
    ("GET", "/v1/auth/session"),
    ("POST", "/v1/auth/extension/login"),
    ("POST", "/v1/auth/extension/refresh"),  # authenticated by the refresh token in the body
    ("POST", "/v1/auth/extension/revoke"),  # authenticated by the token in the body
    # Public careers page and application form.
    ("GET", "/v1/public/jobs/{slug}"),
    ("POST", "/v1/public/jobs/{slug}/apply"),
    # D35: the invite token is the credential; an unknown token learns only "no resume on file".
    ("GET", "/v1/public/jobs/{slug}/invitation/{token}"),
    # Candidate screening page, authenticated by the unguessable link token.
    ("GET", "/v1/s/{token}"),
    ("POST", "/v1/s/{token}"),
    # D26: a candidate's interview link (works only for an approved, released invitation).
    ("GET", "/v1/i/{token}"),
    ("POST", "/v1/i/{token}"),
    ("GET", "/v1/i/{token}/calendar.ics"),
    # G-16: team invitation links (rate-limited; token hash lookup).
    ("GET", "/v1/invitations/{token}"),
    ("POST", "/v1/invitations/{token}/accept"),
    # Password reset: the request never reveals whether an account exists; the
    # link is a single-use token stored only as a hash (rate-limited).
    ("POST", "/v1/auth/password-reset"),
    ("GET", "/v1/auth/password-reset/{token}"),
    ("POST", "/v1/auth/password-reset/{token}"),
    # Pilot access: the sign-up page asks whether sign-up is open, and the
    # confirmation link works without a session (it is the proof).
    ("GET", "/v1/auth/registration"),
    ("POST", "/v1/auth/verify-email/{token}"),
    # S3: the LinkedIn job feed of published roles, behind a random rotatable token.
    ("GET", "/v1/public/job-feeds/{token}.xml"),
    # D31: the Indeed-format feed (same token), the job sitemap (open jobs only),
    # and an outside interviewer's single-use feedback link.
    ("GET", "/v1/public/job-feeds/{token}/indeed.xml"),
    ("GET", "/v1/public/jobs-sitemap"),
    ("GET", "/v1/public/feedback/{token}"),
    ("POST", "/v1/public/feedback/{token}"),
    # B-14: a hiring manager's shortlist link (single token, stored as a hash, expires, can be closed).
    ("GET", "/v1/public/reviews/{token}"),
    ("POST", "/v1/public/reviews/{token}/responses"),
    # Recruiter label review: a hashed survey token, rate-limited, 404 when bad, revoked or
    # expired; synthetic benchmark data only (tests/test_label_review.py).
    ("GET", "/v1/public/label-review/{token}"),
    ("POST", "/v1/public/label-review/{token}/about"),
    ("POST", "/v1/public/label-review/{token}/answers"),
    ("GET", "/v1/public/label-review/{token}/candidates/{candidate_id}/items/{item}/claude"),
    ("POST", "/v1/public/label-review/{token}/verdicts"),
    ("POST", "/v1/public/label-review/{token}/overall"),
    # B-16: resumes forwarded by email. Authenticated by the provider's signature
    # (tests/test_inbound_resumes.py); 404 until a signing secret is set.
    ("POST", "/v1/webhooks/resend"),
}


async def test_route_inventory_requires_auth_unless_explicitly_public(engine, session_factory) -> None:
    prod = _production_app(engine, session_factory)
    paths = prod.openapi()["paths"]

    unauthenticated_ok: set[tuple[str, str]] = set()
    async with AsyncClient(
        transport=ASGITransport(app=prod, raise_app_exceptions=False), base_url="http://test"
    ) as ac:
        for template, methods in sorted(paths.items()):
            for method in sorted(methods):
                method_upper = method.upper()
                if (method_upper, template) in EXPECTED_PUBLIC_ROUTES:
                    continue  # public by design; not exercised here (may have side effects)
                response = await ac.request(method_upper, _concrete_path(template), json={})
                if response.status_code != 401:
                    unauthenticated_ok.add((method_upper, template, response.status_code))

    assert unauthenticated_ok == set(), (
        "Routes reachable without authentication that are not in EXPECTED_PUBLIC_ROUTES: "
        f"{sorted(unauthenticated_ok)}"
    )
    # No stale allow-list entries.
    all_routes = {(m.upper(), p) for p, ms in paths.items() for m in ms}
    assert EXPECTED_PUBLIC_ROUTES <= all_routes, sorted(EXPECTED_PUBLIC_ROUTES - all_routes)


async def test_the_api_describes_itself_only_outside_production(app, engine, session_factory) -> None:
    """F23 (CTO review 2026-12-23): /docs, /redoc and /openapi.json listed every
    endpoint, staff ones included, to anyone."""
    from httpx import ASGITransport, AsyncClient

    pages = ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect")
    async with AsyncClient(transport=ASGITransport(app=_production_app(engine, session_factory)), base_url="http://test") as c:
        assert [(await c.get(p)).status_code for p in pages] == [404] * 4
        assert (await c.get("/livez")).status_code == 200
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.get("/openapi.json")).status_code == 200
