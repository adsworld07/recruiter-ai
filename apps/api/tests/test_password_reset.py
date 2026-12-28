"""Locked-out recruiters can get back in without an engineer (recruiter simulation).

Self-service: "forgot password" emails a one-hour single-use link and never
reveals whether an account exists. Admin-issued: an admin gets a 24-hour link
for a teammate. Either way, setting the password signs the person out everywhere.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from tests.conftest import register_user
from recruiter_ai.domain.models.user import PasswordResetToken

PASSWORD = "password123"


@pytest.fixture
def outbox(monkeypatch):
    sent: list[dict] = []

    async def fake_send(self, **kwargs):
        sent.append(kwargs)

    monkeypatch.setattr("recruiter_ai.communication.email.ResendEmailProvider.send_email", fake_send)
    return sent


def _token_from(mail: dict) -> str:
    return mail["text"].split("/reset-password/")[1].split()[0]


async def test_forgot_password_end_to_end(client, outbox) -> None:
    await register_user(client, email="lost@reset.example.com", organization_name="ResetCo", password=PASSWORD)
    assert (await client.get("/v1/auth/me")).status_code == 200

    unknown = await client.post("/v1/auth/password-reset", json={"email": "nobody@reset.example.com"})
    known = await client.post("/v1/auth/password-reset", json={"email": "LOST@reset.example.com"})
    assert unknown.status_code == known.status_code == 202
    assert unknown.json() == known.json()  # no account enumeration
    assert len(outbox) == 1 and outbox[0]["to_email"] == "lost@reset.example.com"
    assert outbox[0]["subject"] == "Reset your Recruiter AI password"
    token = _token_from(outbox[0])

    view = await client.get(f"/v1/auth/password-reset/{token}")
    assert view.status_code == 200 and view.json()["email"] == "lost@reset.example.com"

    weak = await client.post(f"/v1/auth/password-reset/{token}", json={"password": "short"})
    assert weak.status_code == 422

    done = await client.post(f"/v1/auth/password-reset/{token}", json={"password": "a-new-password-9"})
    assert done.status_code == 200, done.text
    # Signed out everywhere, including this browser.
    assert (await client.get("/v1/auth/me")).status_code == 401
    old = await client.post("/v1/auth/login", json={"email": "lost@reset.example.com", "password": PASSWORD})
    assert old.status_code == 401
    new = await client.post("/v1/auth/login", json={"email": "lost@reset.example.com", "password": "a-new-password-9"})
    assert new.status_code == 200
    # Single use.
    again = await client.post(f"/v1/auth/password-reset/{token}", json={"password": "another-password-9"})
    assert again.status_code == 404


async def test_only_a_hash_is_stored_and_old_links_stop_working(client, outbox, session_factory) -> None:
    await register_user(client, email="hash@reset.example.com", organization_name="HashCo", password=PASSWORD)
    await client.post("/v1/auth/password-reset", json={"email": "hash@reset.example.com"})
    await client.post("/v1/auth/password-reset", json={"email": "hash@reset.example.com"})
    first, second = _token_from(outbox[0]), _token_from(outbox[1])
    async with session_factory() as session:
        hashes = (await session.execute(select(PasswordResetToken.token_hash))).scalars().all()
    assert first not in hashes and second not in hashes
    assert (await client.get(f"/v1/auth/password-reset/{first}")).status_code == 404
    assert (await client.get(f"/v1/auth/password-reset/{second}")).status_code == 200


async def test_expired_link_is_refused(client, outbox, session_factory) -> None:
    await register_user(client, email="late@reset.example.com", organization_name="LateCo", password=PASSWORD)
    await client.post("/v1/auth/password-reset", json={"email": "late@reset.example.com"})
    async with session_factory() as session:
        row = (await session.execute(select(PasswordResetToken))).scalar_one()
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()
    res = await client.post(f"/v1/auth/password-reset/{_token_from(outbox[0])}", json={"password": "a-new-password-9"})
    assert res.status_code == 410
    assert res.json()["error"]["code"] == "reset_link_expired"


async def test_a_failed_email_still_gives_the_same_answer(client, monkeypatch) -> None:
    from recruiter_ai.communication.email import EmailNotSent

    async def failing(self, **kwargs):
        raise EmailNotSent("Email provider is not configured")

    monkeypatch.setattr("recruiter_ai.communication.email.ResendEmailProvider.send_email", failing)
    await register_user(client, email="nomail@reset.example.com", organization_name="NoMailCo", password=PASSWORD)
    res = await client.post("/v1/auth/password-reset", json={"email": "nomail@reset.example.com"})
    assert res.status_code == 202


async def test_admin_issues_a_link_for_a_teammate_only_in_their_workspace(client, outbox) -> None:
    admin = await register_user(client, email="admin@reset.example.com", organization_name="TeamCo", password=PASSWORD)
    invite = (await client.post("/v1/team/invitations", json={"email": "mate@reset.example.com"})).json()
    invite_token = invite["invite_url"].rsplit("/", 1)[1]
    await client.post("/v1/auth/logout")
    await client.post(f"/v1/invitations/{invite_token}/accept", json={"name": "Mate", "password": PASSWORD})
    mate = (await client.get("/v1/auth/me")).json()

    # A recruiter cannot issue links.
    assert (await client.post(f"/v1/team/members/{admin['user_id']}/password-reset")).status_code == 403

    await client.post("/v1/auth/login", json={"email": "admin@reset.example.com", "password": PASSWORD})
    res = await client.post(f"/v1/team/members/{mate['user_id']}/password-reset")
    assert res.status_code == 201, res.text
    token = res.json()["reset_url"].rsplit("/reset-password/", 1)[1]
    assert outbox == []  # shared by the admin, not emailed

    # Not for people outside the workspace.
    await client.post("/v1/auth/logout")
    await register_user(client, email="other@reset.example.com", organization_name="OtherCo", password=PASSWORD)
    assert (await client.post(f"/v1/team/members/{mate['user_id']}/password-reset")).status_code == 404

    done = await client.post(f"/v1/auth/password-reset/{token}", json={"password": "mate-new-password-9"})
    assert done.status_code == 200
    ok = await client.post("/v1/auth/login", json={"email": "mate@reset.example.com", "password": "mate-new-password-9"})
    assert ok.status_code == 200
