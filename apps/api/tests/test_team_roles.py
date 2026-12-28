"""G-16: admin / recruiter roles, invitations by link, member removal."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from tests.conftest import register_user
from recruiter_ai.domain.models.user import OrganizationInvitation


def _new_client(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _invite(client, email, role="recruiter"):
    res = await client.post("/v1/team/invitations", json={"email": email, "role": role})
    assert res.status_code == 201, res.text
    return res.json()


async def _join(app, invite_url, name="Teammate"):
    token = invite_url.rsplit("/", 1)[-1]
    member = _new_client(app)
    res = await member.post(f"/v1/invitations/{token}/accept", json={"name": name, "password": "password123"})
    return member, res


async def test_creator_is_admin_and_invitee_joins_the_same_workspace(app, client) -> None:
    owner = await register_user(client, email="owner@teamco.example.com", organization_name="TeamCo")
    assert (await client.get("/v1/auth/me")).json()["role"] == "admin"

    inv = await _invite(client, "Mate@TeamCo.example.com")
    assert inv["email"] == "mate@teamco.example.com" and inv["role"] == "recruiter"
    token = inv["invite_url"].rsplit("/", 1)[-1]

    view = await _new_client(app).get(f"/v1/invitations/{token}")
    assert view.json() == {"organization_name": "TeamCo", "email": "mate@teamco.example.com", "role": "recruiter"}

    member, res = await _join(app, inv["invite_url"])
    assert res.status_code == 200, res.text
    assert res.json()["organization_id"] == owner["organization_id"]
    me = (await member.get("/v1/auth/me")).json()
    assert me["organization_id"] == owner["organization_id"] and me["role"] == "recruiter"

    # Same workspace: the recruiter sees the team and the owner's searches.
    org = (await member.get("/v1/settings/organization")).json()
    assert {m["email"] for m in org["members"]} == {"owner@teamco.example.com", "mate@teamco.example.com"}

    # The link works once.
    _, again = await _join(app, inv["invite_url"])
    assert again.status_code == 404


async def test_only_the_token_hash_is_stored(app, client, session_factory) -> None:
    await register_user(client, email="owner@hashco.example.com", organization_name="HashCo")
    inv = await _invite(client, "x@hashco.example.com")
    token = inv["invite_url"].rsplit("/", 1)[-1]
    async with session_factory() as session:
        row = (await session.execute(select(OrganizationInvitation).where(OrganizationInvitation.email == "x@hashco.example.com"))).scalar_one()
    assert token not in row.token_hash and len(row.token_hash) == 64
    assert "invite_url" not in (await client.get("/v1/team/invitations")).json()[0]


async def test_recruiters_cannot_manage_the_team_or_rename(app, client) -> None:
    await register_user(client, email="owner@permco.example.com", organization_name="PermCo")
    inv = await _invite(client, "rec@permco.example.com")
    member, _ = await _join(app, inv["invite_url"])
    assert (await member.post("/v1/team/invitations", json={"email": "z@permco.example.com"})).status_code == 403
    assert (await member.get("/v1/team/invitations")).status_code == 403
    assert (await member.patch("/v1/settings/organization", json={"name": "Hijack"})).status_code == 403
    owner_id = (await client.get("/v1/auth/me")).json()["user_id"]
    assert (await member.delete(f"/v1/team/members/{owner_id}")).status_code == 403
    assert (await member.patch(f"/v1/team/members/{owner_id}", json={"role": "recruiter"})).status_code == 403
    # Hiring work is open to recruiters.
    assert (await member.get("/v1/attention")).status_code == 200


async def test_workspace_always_keeps_an_admin(app, client) -> None:
    await register_user(client, email="owner@lastco.example.com", organization_name="LastCo")
    owner_id = (await client.get("/v1/auth/me")).json()["user_id"]
    assert (await client.patch(f"/v1/team/members/{owner_id}", json={"role": "recruiter"})).status_code == 409
    assert (await client.delete(f"/v1/team/members/{owner_id}")).status_code == 409

    inv = await _invite(client, "second@lastco.example.com", role="admin")
    second, _ = await _join(app, inv["invite_url"])
    assert (await second.get("/v1/auth/me")).json()["role"] == "admin"
    # With two admins, one may step down.
    assert (await client.patch(f"/v1/team/members/{owner_id}", json={"role": "recruiter"})).status_code == 200


async def test_removed_member_loses_access_immediately(app, client) -> None:
    await register_user(client, email="owner@rmco.example.com", organization_name="RmCo")
    inv = await _invite(client, "gone@rmco.example.com")
    member, res = await _join(app, inv["invite_url"])
    member_id = res.json()["user_id"]
    assert (await member.get("/v1/auth/me")).status_code == 200
    assert (await client.delete(f"/v1/team/members/{member_id}")).status_code == 200
    assert (await member.get("/v1/auth/me")).status_code == 401
    assert (await member.get("/v1/attention")).status_code == 401


async def test_cross_workspace_management_is_impossible(app, client) -> None:
    await register_user(client, email="owner@a-co.example.com", organization_name="ACo")
    other = _new_client(app)
    await register_user(other, email="owner@b-co.example.com", organization_name="BCo")
    b_owner = (await other.get("/v1/auth/me")).json()["user_id"]
    assert (await client.delete(f"/v1/team/members/{b_owner}")).status_code == 404
    assert (await client.patch(f"/v1/team/members/{b_owner}", json={"role": "recruiter"})).status_code == 404
    b_inv = await _invite(other, "x@b-co.example.com")
    assert (await client.delete(f"/v1/team/invitations/{b_inv['id']}")).status_code == 404


async def test_expired_revoked_and_existing_accounts(app, client, session_factory) -> None:
    await register_user(client, email="owner@expco.example.com", organization_name="ExpCo")
    # Existing accounts cannot be invited (one workspace per account in the pilot).
    assert (await client.post("/v1/team/invitations", json={"email": "owner@expco.example.com"})).status_code == 409

    expired = await _invite(client, "late@expco.example.com")
    async with session_factory() as session:
        row = (await session.execute(select(OrganizationInvitation).where(OrganizationInvitation.email == "late@expco.example.com"))).scalar_one()
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()
    _, res = await _join(app, expired["invite_url"])
    assert res.status_code == 410

    revoked = await _invite(client, "nope@expco.example.com")
    assert (await client.delete(f"/v1/team/invitations/{revoked['id']}")).status_code == 200
    _, res = await _join(app, revoked["invite_url"])
    assert res.status_code == 404

    # Re-inviting replaces the earlier link.
    first = await _invite(client, "twice@expco.example.com")
    second = await _invite(client, "twice@expco.example.com")
    _, res = await _join(app, first["invite_url"])
    assert res.status_code == 404
    _, res = await _join(app, second["invite_url"])
    assert res.status_code == 200
