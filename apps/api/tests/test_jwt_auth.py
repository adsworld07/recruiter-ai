"""Sign-in credentials are signed JWTs tied to a revocable database row."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from tests.conftest import register_user
from recruiter_ai.infra import tokens

LOGIN = {"email": "jwt@example.com", "password": "password123"}


@pytest.fixture
async def web_token(client) -> str:
    await register_user(client, email=LOGIN["email"], organization_name="JWT Org")
    return client.cookies["recruiter_ai_session"]


def _claims(token: str) -> dict:
    return jwt.decode(token, options={"verify_signature": False})


async def _me(app, *, cookie: str | None = None, bearer: str | None = None) -> int:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        if cookie:
            c.cookies.set("recruiter_ai_session", cookie)
        headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
        return (await c.get("/v1/auth/me", headers=headers)).status_code


async def test_session_cookie_is_a_jwt_without_personal_data(app, client, web_token, settings) -> None:
    assert jwt.get_unverified_header(web_token)["alg"] == "HS256"
    claims = _claims(web_token)
    me = (await client.get("/v1/auth/me")).json()
    assert set(claims) == {"iss", "aud", "sub", "org", "sid", "jti", "iat", "exp"}
    assert (claims["sub"], claims["org"]) == (me["user_id"], me["organization_id"])
    assert claims["exp"] - claims["iat"] == settings.session_ttl_seconds
    assert LOGIN["email"] not in str(claims)
    assert await _me(app, cookie=web_token) == 200


async def test_forged_tokens_are_refused(app, web_token) -> None:
    claims = _claims(web_token)
    assert await _me(app, cookie=jwt.encode(claims, "x" * 32, algorithm="HS256")) == 401
    assert await _me(app, cookie=jwt.encode(claims, None, algorithm="none")) == 401
    assert await _me(app, cookie="not-a-jwt") == 401


@pytest.mark.parametrize("change", [{"exp": 1}, {"aud": "other"}, {"iss": "other"}, {"sid": None}, {"sub": "x"}])
def test_decode_refuses_wrong_claims(settings, change) -> None:
    good, _ = _issue(settings)
    claims = {k: v for k, v in (_claims(good) | change).items() if v is not None}
    bad = jwt.encode(claims, tokens._signing_key(settings), algorithm="HS256")
    assert tokens.decode_token(settings, good, audience=tokens.WEB_AUDIENCE) is not None
    assert tokens.decode_token(settings, bad, audience=tokens.WEB_AUDIENCE) is None


def _issue(settings):
    now = datetime.now(UTC)
    sid = uuid4()
    return tokens.issue_token(
        settings, audience=tokens.WEB_AUDIENCE, user_id=uuid4(), organization_id=uuid4(),
        session_id=sid, issued_at=now, expires_at=now + timedelta(hours=1),
    ), sid


async def test_valid_signature_without_a_session_row_is_refused(app, settings, web_token) -> None:
    assert await _me(app, cookie=_issue(settings)[0]) == 401


async def test_logout_ends_a_jwt_before_it_expires(app, client, web_token) -> None:
    assert (await client.post("/v1/auth/logout")).status_code == 200
    assert await _me(app, cookie=web_token) == 401


async def test_extension_access_token_is_a_jwt_and_rotation_ends_the_old_one(app, client, web_token) -> None:
    first = (await client.post("/v1/auth/extension/login", json=LOGIN)).json()
    claims = _claims(first["access_token"])
    assert claims["exp"] - claims["iat"] == first["expires_in"]
    assert await _me(app, bearer=first["access_token"]) == 200
    res = await client.post("/v1/auth/extension/refresh", json={"refresh_token": first["refresh_token"]})
    second = res.json()
    assert await _me(app, bearer=first["access_token"]) == 401
    assert await _me(app, bearer=second["access_token"]) == 200


async def test_web_and_extension_tokens_are_not_interchangeable(app, client, web_token) -> None:
    ext = (await client.post("/v1/auth/extension/login", json=LOGIN)).json()["access_token"]
    assert await _me(app, bearer=web_token) == 401
    assert await _me(app, cookie=ext) == 401
