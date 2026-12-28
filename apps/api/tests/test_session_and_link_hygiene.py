"""G-31: a password change ends other sessions and extension tokens.
G-30: screening links expire, lookups are exact, answers are bounded."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from recruiter_ai.domain.models.investigation import InvestigationCommunication
from recruiter_ai.domain.models.sourcing import ExtensionToken

from tests.conftest import register_user
from tests.test_screening_approval import _seed

EMAIL = "hygiene@example.com"


async def test_password_change_revokes_other_sessions_and_extension_tokens(app, client, session_factory) -> None:
    await register_user(client, email=EMAIL, organization_name="Hygiene Org")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other:
        assert (await other.post("/v1/auth/login", json={"email": EMAIL, "password": "password123"})).status_code == 200
        assert (await other.get("/v1/auth/me")).status_code == 200
        ext = await other.post("/v1/auth/extension/login", json={"email": EMAIL, "password": "password123"})
        assert ext.status_code == 200, ext.text

        res = await client.post(
            "/v1/settings/security/change-password",
            json={"current_password": "password123", "new_password": "a-new-long-password-9"},
        )
        assert res.status_code == 200, res.text
        assert "Signed out 1 other session" in res.json()["message"]

        assert (await other.get("/v1/auth/me")).status_code == 401  # other session ended
        assert (await client.get("/v1/auth/me")).status_code == 200  # this one kept
    async with session_factory() as session:
        tokens = (await session.execute(select(ExtensionToken))).scalars().all()
    assert tokens and all(t.is_revoked for t in tokens)


async def _released(app, client, session_factory, org: str, *, days_ago: float) -> dict:
    s = await _seed(client, session_factory, org=org)
    async with session_factory() as session:
        comm = await session.get(InvestigationCommunication, s["comm_id"])
        comm.status = "sent"
        comm.sent_at = datetime.now(UTC) - timedelta(days=days_ago)
        await session.commit()
    return s


async def test_links_expire_after_14_days(app, client, session_factory) -> None:
    fresh = await _released(app, client, session_factory, "Fresh Link Org", days_ago=13)
    old = await _released(app, client, session_factory, "Old Link Org", days_ago=15)
    assert (await client.get(f"/v1/s/{fresh['token']}")).status_code == 200
    assert (await client.get(f"/v1/s/{old['token']}")).status_code == 410
    assert (await client.post(f"/v1/s/{old['token']}", json={"response_text": "late answer"})).status_code == 410


async def test_lookup_is_exact_but_tolerates_uppercase_links(app, client, session_factory) -> None:
    s = await _released(app, client, session_factory, "Case Link Org", days_ago=1)
    assert (await client.get(f"/v1/s/{s['token'].upper()}")).status_code == 200
    assert (await client.get(f"/v1/s/{s['token'][:-1]}")).status_code == 404


async def test_answers_are_bounded(app, client, session_factory) -> None:
    s = await _released(app, client, session_factory, "Long Answer Org", days_ago=1)
    app.state.arq_pool = AsyncMock()
    too_long = await client.post(f"/v1/s/{s['token']}", json={"response_text": "x" * 5001})
    assert too_long.status_code == 422
    empty = await client.post(f"/v1/s/{s['token']}", json={"response_text": ""})
    assert empty.status_code == 422
