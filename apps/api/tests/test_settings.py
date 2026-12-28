from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from tests.conftest import register_user


@pytest.mark.asyncio
async def test_settings_unauthenticated(client: AsyncClient) -> None:
    res = await client.get("/v1/settings/profile")
    assert res.status_code == 401

    res = await client.get("/v1/settings/organization")
    assert res.status_code == 401

    res = await client.get("/v1/settings/notifications")
    assert res.status_code == 401

    res = await client.get("/v1/settings/preferences")
    assert res.status_code == 401

    res = await client.get("/v1/settings/integrations")
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_settings_profile_flow(client: AsyncClient) -> None:
    created = await register_user(
        client, email="profile_tester@example.com", name="Initial Name", organization_name="Profile Org"
    )

    # Get profile
    res = await client.get("/v1/settings/profile")
    assert res.status_code == 200
    profile = res.json()
    assert profile["email"] == "profile_tester@example.com"
    assert profile["name"] == "Initial Name"
    assert profile["role"] == "admin"  # G-16: the workspace creator is its admin
    assert profile["organization_id"] == created["organization_id"]

    # Update profile
    patch_res = await client.patch("/v1/settings/profile", json={"name": "Updated Recruiter"})
    assert patch_res.status_code == 200
    assert patch_res.json()["name"] == "Updated Recruiter"

    # Verify persistence
    verify_res = await client.get("/v1/settings/profile")
    assert verify_res.status_code == 200
    assert verify_res.json()["name"] == "Updated Recruiter"

    # Reject empty name
    bad_res = await client.patch("/v1/settings/profile", json={"name": "   "})
    assert bad_res.status_code == 422


@pytest.mark.asyncio
async def test_settings_organization_flow(client: AsyncClient) -> None:
    await register_user(
        client, email="org_admin@example.com", name="Admin User", organization_name="Original Corp"
    )

    # Get organization
    res = await client.get("/v1/settings/organization")
    assert res.status_code == 200
    org = res.json()
    assert org["name"] == "Original Corp"
    assert len(org["members"]) >= 1
    assert org["members"][0]["email"] == "org_admin@example.com"
    assert org["members"][0]["role"] == "admin"  # G-16

    # Update organization name
    patch_res = await client.patch("/v1/settings/organization", json={"name": "Renamed Enterprises"})
    assert patch_res.status_code == 200
    assert patch_res.json()["name"] == "Renamed Enterprises"

    # Verify persistence
    verify_res = await client.get("/v1/settings/organization")
    assert verify_res.status_code == 200
    assert verify_res.json()["name"] == "Renamed Enterprises"

    # Reject empty organization name
    bad_res = await client.patch("/v1/settings/organization", json={"name": "   "})
    assert bad_res.status_code == 422


@pytest.mark.asyncio
async def test_settings_notifications_flow(client: AsyncClient) -> None:
    await register_user(
        client, email="notif_user@example.com", name="Notif User", organization_name="Notif Org"
    )

    # Get default notifications
    res = await client.get("/v1/settings/notifications")
    assert res.status_code == 200
    data = res.json()
    assert data["email_candidate_applied"] is True
    assert data["email_promising_candidate"] is True
    assert data["email_attention_required"] is True
    assert data["email_weekly_summary"] is False

    # Update notifications
    new_prefs = {
        "email_candidate_applied": False,
        "email_promising_candidate": True,
        "email_attention_required": False,
        "email_weekly_summary": True,
    }
    put_res = await client.put("/v1/settings/notifications", json=new_prefs)
    assert put_res.status_code == 200
    assert put_res.json() == new_prefs

    # Verify persistence
    verify_res = await client.get("/v1/settings/notifications")
    assert verify_res.status_code == 200
    assert verify_res.json() == new_prefs


@pytest.mark.asyncio
async def test_settings_preferences_flow(client: AsyncClient) -> None:
    await register_user(
        client, email="pref_user@example.com", name="Pref User", organization_name="Pref Org"
    )

    # Get default UI preferences
    res = await client.get("/v1/settings/preferences")
    assert res.status_code == 200
    data = res.json()
    assert data["theme"] == "system"
    assert data["default_landing_page"] == "/hiring"
    assert data["candidate_display_mode"] == "comfortable"
    assert data["evidence_auto_expand"] is True

    # Update preferences
    new_prefs = {
        "theme": "dark",
        "default_landing_page": "/candidates",
        "candidate_display_mode": "compact",
        "evidence_auto_expand": False,
    }
    put_res = await client.put("/v1/settings/preferences", json=new_prefs)
    assert put_res.status_code == 200
    assert put_res.json() == new_prefs

    # Verify persistence
    verify_res = await client.get("/v1/settings/preferences")
    assert verify_res.status_code == 200
    assert verify_res.json() == new_prefs

    # Reject invalid theme or invalid route
    bad_res = await client.put(
        "/v1/settings/preferences",
        json={
            "theme": "invalid-theme",
            "default_landing_page": "/hiring",
            "candidate_display_mode": "comfortable",
            "evidence_auto_expand": True,
        },
    )
    assert bad_res.status_code == 422


@pytest.mark.asyncio
async def test_settings_security_and_password_change(client: AsyncClient, app) -> None:
    await register_user(
        client, email="sec_user@example.com", name="Sec User", organization_name="Sec Org"
    )

    # Check session info
    session_res = await client.get("/v1/settings/security/session")
    assert session_res.status_code == 200
    session_info = session_res.json()
    assert "session_id" in session_info
    assert session_info["is_current"] is True

    # Wrong current password fails
    wrong_res = await client.post(
        "/v1/settings/security/change-password",
        json={"current_password": "wrongpassword", "new_password": "newSecurePassword123"},
    )
    assert wrong_res.status_code == 400
    assert "Current password is incorrect" in wrong_res.json()["error"]["message"]

    # Identical new password fails
    same_res = await client.post(
        "/v1/settings/security/change-password",
        json={"current_password": "password123", "new_password": "password123"},
    )
    assert same_res.status_code == 400
    assert "same as your current password" in same_res.json()["error"]["message"]

    # Short new password fails schema validation
    short_res = await client.post(
        "/v1/settings/security/change-password",
        json={"current_password": "password123", "new_password": "short"},
    )
    assert short_res.status_code == 422

    # Successful password update
    change_res = await client.post(
        "/v1/settings/security/change-password",
        json={"current_password": "password123", "new_password": "newSecurePassword123"},
    )
    assert change_res.status_code == 200
    assert change_res.json()["status"] == "password_updated"

    # Verify old password cannot log in
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as other_client:
        failed_login = await other_client.post(
            "/v1/auth/login",
            json={"email": "sec_user@example.com", "password": "password123"},
        )
        assert failed_login.status_code == 401

        # Verify new password logs in successfully
        good_login = await other_client.post(
            "/v1/auth/login",
            json={"email": "sec_user@example.com", "password": "newSecurePassword123"},
        )
        assert good_login.status_code == 200
        assert "recruiter_ai_session" in good_login.cookies


@pytest.mark.asyncio
async def test_settings_integrations_catalog(client: AsyncClient) -> None:
    await register_user(
        client, email="int_user@example.com", name="Int User", organization_name="Int Org"
    )

    res = await client.get("/v1/settings/integrations")
    assert res.status_code == 200
    catalog = res.json()
    assert len(catalog["active_intake_channels"]) == 7
    assert any(c["channel"] == "Public Application Portal" for c in catalog["active_intake_channels"])
    # D31: Greenhouse import is live, so it is an intake channel, not a planned connector.
    assert any(c["channel"] == "Greenhouse Import" for c in catalog["active_intake_channels"])
    assert any(c["channel"] == "Direct Resume Ingestion" for c in catalog["active_intake_channels"])

    providers = catalog["ats_providers"]
    assert len(providers) >= 3
    provider_ids = [p["id"] for p in providers]
    assert "greenhouse" not in provider_ids
    assert "ashby" in provider_ids
    assert "workable" in provider_ids
    assert "zoho" in provider_ids

    for p in providers:
        assert p["connected"] is False
        assert p["status"] == "planned"


@pytest.mark.asyncio
async def test_settings_tenancy_isolation(client: AsyncClient, app) -> None:
    # Org A
    await register_user(
        client, email="tenant_a@example.com", name="User A", organization_name="Tenant Alpha Corp"
    )
    res_a = await client.get("/v1/settings/organization")
    assert res_a.json()["name"] == "Tenant Alpha Corp"

    # Org B on a separate client
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client_b:
        await register_user(
            client_b, email="tenant_b@example.com", name="User B", organization_name="Tenant Beta Corp"
        )
        res_b = await client_b.get("/v1/settings/organization")
        assert res_b.json()["name"] == "Tenant Beta Corp"

        # Update Org B
        patch_b = await client_b.patch("/v1/settings/organization", json={"name": "Tenant Beta Updated"})
        assert patch_b.status_code == 200

        # Verify Org A remains unchanged
        res_a_check = await client.get("/v1/settings/organization")
        assert res_a_check.json()["name"] == "Tenant Alpha Corp"
        assert res_a_check.json()["id"] != res_b.json()["id"]

