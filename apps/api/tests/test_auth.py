from httpx import ASGITransport, AsyncClient

from tests.conftest import register_user


async def test_livez(client: AsyncClient) -> None:
    response = await client.get("/livez")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_readyz(client: AsyncClient) -> None:
    response = await client.get("/readyz")
    assert response.status_code == 200


async def test_register_login_me_logout(client: AsyncClient) -> None:
    created = await register_user(client, email="ada@example.com", organization_name="Ada Org")
    me = await client.get("v1/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["email"] == "ada@example.com"
    assert body["organization_id"] == created["organization_id"]

    await client.post("/v1/auth/logout")
    denied = await client.get("/v1/auth/me")
    assert denied.status_code == 401

    login = await client.post(
        "/v1/auth/login",
        json={"email": "ada@example.com", "password": "password123"},
    )
    assert login.status_code == 200
    assert "recruiter_ai_session" in login.cookies
    me2 = await client.get("/v1/auth/me")
    assert me2.status_code == 200


async def test_duplicate_email_rejected(client: AsyncClient, app) -> None:
    await register_user(client, email="dup@example.com", organization_name="One")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as second:
        response = await second.post(
            "/v1/auth/register",
            json={
                "email": "dup@example.com",
                "password": "password123",
                "organization_name": "Two",
            },
        )
    assert response.status_code == 409


async def test_protected_routes_require_auth(client: AsyncClient) -> None:
    response = await client.get("/v1/hiring-goals")
    assert response.status_code == 401


async def test_wrong_password(client: AsyncClient, app) -> None:
    await register_user(client, email="pw@example.com", organization_name="PW")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other:
        response = await other.post(
            "/v1/auth/login", json={"email": "pw@example.com", "password": "nope-nope"}
        )
    assert response.status_code == 401


async def test_session_status_never_fails_for_a_signed_out_visitor(client) -> None:
    """The app's start-up check used to log a 401 in every signed-out browser."""
    from tests.conftest import register_user

    anon = await client.get("/v1/auth/session")
    assert anon.status_code == 200 and anon.json() == {"authenticated": False, "user": None}
    await register_user(client, email="session@example.com", organization_name="SessionCo")
    signed_in = (await client.get("/v1/auth/session")).json()
    assert signed_in["authenticated"] is True and signed_in["user"]["email"] == "session@example.com"
    await client.post("/v1/auth/logout")
    assert (await client.get("/v1/auth/session")).json()["authenticated"] is False
    assert (await client.get("/v1/auth/me")).status_code == 401  # still required where a session is
