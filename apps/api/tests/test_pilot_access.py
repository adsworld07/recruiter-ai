"""Pilot access (audit 2026-12-13).

- A new workspace is created only by someone the pilot expects: an allowed
  email domain or a sign-up code; production with neither accepts no one
  (invitations still work).
- An account confirms its email before Recruiter AI emails candidates or publishes
  a job page under its company name.
- Every workspace together stays under one daily AI ceiling.
- "Report a problem" is stored, emailed to support, and scrubbed by erasure.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from sqlalchemy import select

from tests.conftest import register_user
from recruiter_ai.domain import access
from recruiter_ai.domain.models.user import EmailVerificationToken, PilotFeedback, User
from recruiter_ai.domain.repositories import DomainError
from recruiter_ai.http.app import create_app
from recruiter_ai.infra.settings import Settings, production_config_problems

PASSWORD = "password123"


def _settings(base: Settings, **overrides) -> Settings:
    return base.model_copy(update=overrides)


@pytest.fixture
def outbox(monkeypatch):
    sent: list[dict] = []

    async def fake_send(self, **kwargs):
        sent.append(kwargs)

    monkeypatch.setattr("recruiter_ai.communication.email.ResendEmailProvider.send_email", fake_send)
    return sent


async def _client_for(settings: Settings, engine, session_factory):
    application = create_app(settings, engine=engine, session_factory=session_factory)
    application.state.arq_pool = AsyncMock()
    return AsyncClient(transport=ASGITransport(app=application), base_url="http://test")


def _token(mail: dict) -> str:
    return mail["text"].split("/verify-email/")[1].split()[0]


# ── Who may create a workspace ────────────────────────────────────────────


def test_policy_modes(settings) -> None:
    assert access.registration_policy(settings).mode == "open"
    prod = _settings(settings, app_env="production")
    assert access.registration_policy(prod).mode == "closed"
    with pytest.raises(DomainError) as closed:
        access.check_registration(prod, "a@anywhere.example", None)
    assert closed.value.code == "registration_closed" and closed.value.status_code == 403

    gated = _settings(settings, registration_allowed_domains="Partner.example, @other.example")
    assert access.registration_policy(gated).mode == "invite_only"
    access.check_registration(gated, "lead@partner.example", None)
    access.check_registration(gated, "lead@OTHER.example", None)
    with pytest.raises(DomainError) as refused:
        access.check_registration(gated, "lead@partner.example.evil.example", None)
    assert refused.value.code == "registration_not_allowed"


def test_codes(settings) -> None:
    from pydantic import SecretStr

    gated = _settings(settings, registration_codes=SecretStr("alpha-7Q, beta-3Z"))
    assert access.registration_policy(gated).accepts_code
    access.check_registration(gated, "x@personal.example", " beta-3Z ")
    for wrong in (None, "", "ALPHA-7Q", "alpha"):
        with pytest.raises(DomainError):
            access.check_registration(gated, "x@personal.example", wrong)


async def test_register_endpoint_enforces_the_policy(settings, engine, session_factory) -> None:
    gated = _settings(settings, registration_allowed_domains="partner.example")
    async with await _client_for(gated, engine, session_factory) as client:
        status = (await client.get("/v1/auth/registration")).json()
        assert status == {"mode": "invite_only", "accepts_code": False}
        assert "partner.example" not in str(status)  # partners are not listed publicly

        body = {"password": PASSWORD, "name": "R", "organization_name": "Impostor"}
        refused = await client.post("/v1/auth/register", json={**body, "email": "ceo@bigco.example"})
        assert refused.status_code == 403
        assert refused.json()["error"]["code"] == "registration_not_allowed"
        async with session_factory() as s:
            assert (await s.execute(select(User).where(User.email == "ceo@bigco.example"))).first() is None

        ok = await client.post("/v1/auth/register", json={**body, "email": "lead@partner.example"})
        assert ok.status_code == 200, ok.text


# ── Email verification ────────────────────────────────────────────────────


async def test_without_an_email_provider_outside_production_accounts_are_verified(client) -> None:
    created = await register_user(client, email="dev@local.example", organization_name="Dev")
    assert created["email_verified"] is True
    assert (await client.get("/v1/auth/me")).json()["email_verified"] is True


async def test_unverified_account_cannot_reach_candidates_until_it_confirms(
    settings, engine, session_factory, outbox
) -> None:
    from pydantic import SecretStr

    with_mail = _settings(settings, resend_api_key=SecretStr("re_test"))
    async with await _client_for(with_mail, engine, session_factory) as client:
        created = await register_user(client, email="new@verify.example", organization_name="VerifyCo", name="Asha K")
        assert created["email_verified"] is False
        assert len(outbox) == 1 and outbox[0]["to_email"] == "new@verify.example"
        assert outbox[0]["subject"] == "Confirm your email for Recruiter AI"
        assert "Hi Asha," in outbox[0]["text"]
        token = _token(outbox[0])

        # Everything that reaches people outside the workspace is refused,
        # with a reason that says what to do.
        blocked = [
            await client.post("/v1/messages/approve", json={"items": []}),
            await client.post(f"/v1/messages/{uuid4()}/send"),
            await client.post(f"/v1/hiring-goals/{uuid4()}/publish"),
            await client.post(
                f"/v1/applications/{uuid4()}/screening-communications/{uuid4()}/approve",
                json={"recipient_email": "c@x.example", "content_hash": "h"},
            ),
            await client.post(f"/v1/applications/{uuid4()}/screening-communications/{uuid4()}/send"),
            await client.post("/v1/team/invitations", json={"email": "mate@verify.example", "role": "recruiter"}),
        ]
        for r in blocked:
            assert r.status_code == 403, r.text
            assert r.json()["error"]["code"] == "email_not_verified"
            assert "new@verify.example" in r.json()["error"]["message"]

        # Work inside the workspace is not blocked.
        assert (await client.get("/v1/hiring-goals")).status_code == 200

        # Only a hash is stored.
        async with session_factory() as s:
            hashes = (await s.execute(select(EmailVerificationToken.token_hash))).scalars().all()
        assert token not in hashes

        # A new link replaces the old one.
        again = await client.post("/v1/auth/verify-email/resend")
        assert again.status_code == 202 and len(outbox) == 2
        assert (await client.post(f"/v1/auth/verify-email/{token}")).status_code == 404
        token = _token(outbox[1])

        done = await client.post(f"/v1/auth/verify-email/{token}")
        assert done.status_code == 200 and done.json() == {"email_verified": True, "email": "new@verify.example"}
        # Opening it twice (mail scanners do) is fine once confirmed.
        assert (await client.post(f"/v1/auth/verify-email/{token}")).status_code == 200
        assert (await client.get("/v1/auth/me")).json()["email_verified"] is True

        # Now the same calls get past the check (and fail for their own reasons).
        r = await client.post(f"/v1/hiring-goals/{uuid4()}/publish")
        assert r.status_code == 404
        r = await client.post("/v1/team/invitations", json={"email": "mate@verify.example", "role": "recruiter"})
        assert r.status_code == 201, r.text
        assert (await client.post("/v1/auth/verify-email/resend")).json()["email_verified"] is True


async def test_expired_and_unknown_links(settings, engine, session_factory, outbox) -> None:
    from pydantic import SecretStr

    with_mail = _settings(settings, resend_api_key=SecretStr("re_test"))
    async with await _client_for(with_mail, engine, session_factory) as client:
        await register_user(client, email="late@verify.example", organization_name="LateCo")
        token = _token(outbox[0])
        async with session_factory() as s:
            row = (await s.execute(select(EmailVerificationToken))).scalar_one()
            row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
            await s.commit()
        assert (await client.post(f"/v1/auth/verify-email/{token}")).status_code == 410
        assert (await client.post("/v1/auth/verify-email/not-a-token")).status_code == 404
        assert (await client.get("/v1/auth/me")).json()["email_verified"] is False


async def test_an_invitation_from_a_confirmed_admin_confirms_the_invitee(app, client) -> None:
    await register_user(client, email="admin@team.example", organization_name="TeamCo")
    inv = await client.post("/v1/team/invitations", json={"email": "mate@team.example", "role": "recruiter"})
    assert inv.status_code == 201, inv.text
    token = inv.json()["invite_url"].rstrip("/").split("/")[-1]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as mate:
        joined = await mate.post(f"/v1/invitations/{token}/accept", json={"name": "Mate", "password": PASSWORD})
        assert joined.status_code == 200, joined.text
        assert (await mate.get("/v1/auth/me")).json()["email_verified"] is True


# ── Overall AI ceiling ────────────────────────────────────────────────────


class _Out(BaseModel):
    ok: bool


async def test_overall_ceiling_holds_across_workspaces(settings, session_factory) -> None:
    from recruiter_ai.llm.calls import set_llm_scope
    from recruiter_ai.llm.gateway import DailyLimitReached, build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider
    from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage, LLMTask

    class Counting(FakeProvider):
        def __init__(self) -> None:
            super().__init__("gemini", {})
            self.calls = 0

        async def complete_json(self, **kwargs):
            self.calls += 1
            return '{"ok": true}'

    b_id = uuid4()
    provider = Counting()
    gateway = build_gateway(settings, {"gemini": provider}, session_factory=session_factory)
    gateway.daily_limit = 100  # B is far under its own share
    gateway.total_daily_limit = 3

    async def calls_today(organization_id, now=None):
        # Workspace A used the whole ceiling; B has used nothing.
        return 3 if organization_id is None else 0

    gateway.recorder.calls_today = calls_today
    set_llm_scope(organization_id=b_id)
    with pytest.raises(DailyLimitReached) as exc:
        await gateway.complete_structured(
            task=LLMTask.JUDGE,
            messages=[EnvelopeMessage(trust=ContentTrust.UNTRUSTED_CANDIDATE, text="x")],
            response_model=_Out,
        )
    assert exc.value.scope == "total" and provider.calls == 0
    assert "overall" in str(exc.value)
    set_llm_scope(organization_id=None)


def test_ceiling_is_configured_by_default(settings) -> None:
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    gw = build_gateway(settings, {"gemini": FakeProvider("gemini", {})})
    assert gw.total_daily_limit == settings.llm_daily_calls_total >= settings.llm_daily_calls_per_organization


# ── Report a problem ──────────────────────────────────────────────────────


async def test_report_is_stored_and_emailed_to_support(settings, engine, session_factory, outbox) -> None:
    with_support = _settings(settings, support_email="pilot@recruiter-ai.example")
    async with await _client_for(with_support, engine, session_factory) as client:
        await register_user(client, email="rec@fb.example", organization_name="FeedbackCo", name="Rec")
        blank = await client.post("/v1/feedback", json={"message": "   "})
        assert blank.status_code == 422
        r = await client.post(
            "/v1/feedback",
            json={"message": "Upload <b>stuck</b> at 3 of 8", "page_path": "/goals/abc"},
        )
        assert r.status_code == 201, r.text
        assert "reply" in r.json()["message"]
        # A full URL is not stored as a path.
        await client.post("/v1/feedback", json={"message": "x", "page_path": "https://evil.example/"})
    async with session_factory() as s:
        rows = (await s.execute(select(PilotFeedback).order_by(PilotFeedback.created_at))).scalars().all()
    assert [r.page_path for r in rows] == ["/goals/abc", None]
    assert len(outbox) == 2
    mail = outbox[0]
    assert mail["to_email"] == "pilot@recruiter-ai.example" and mail["reply_to"] == "rec@fb.example"
    assert "&lt;b&gt;stuck&lt;/b&gt;" in mail["html"]  # escaped
    assert "FeedbackCo" in mail["subject"]


async def test_report_without_support_address_is_still_stored(client, session_factory, outbox) -> None:
    await register_user(client, email="rec2@fb.example", organization_name="FeedbackCo2")
    assert (await client.post("/v1/feedback", json={"message": "Something broke"})).status_code == 201
    assert outbox == []
    async with session_factory() as s:
        assert (await s.execute(select(PilotFeedback))).scalar_one().message == "Something broke"


async def test_unauthenticated_report_is_refused(client) -> None:
    assert (await client.post("/v1/feedback", json={"message": "hi"})).status_code == 401


# ── Production refuses to start without the pieces the pilot depends on ───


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


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"gemini_api_key": ""}, "GEMINI_API_KEY"),
        ({"resend_api_key": None}, "RESEND_API_KEY"),
        ({"storage_backend": "local"}, "STORAGE_BACKEND"),
    ],
)
def test_production_needs_model_email_and_durable_storage(override, fragment) -> None:
    assert production_config_problems(_prod()) == []
    problems = production_config_problems(_prod(**override))
    assert any(fragment in p for p in problems), problems
