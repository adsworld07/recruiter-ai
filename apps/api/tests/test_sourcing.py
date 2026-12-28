"""Unit and integration tests for external sourcing capabilities."""

from __future__ import annotations

from uuid import UUID, uuid4
import pytest
from httpx import AsyncClient

from tests.conftest import register_user
from recruiter_ai.domain.models.sourcing import SourcingCandidateLink, SourcingRun
from recruiter_ai.sourcing import (
    GitHubSourcingProvider,
    LinkedInSourcingProvider,
    NaukriSourcingProvider,
    ProviderCapability,
    SourcingContext,
    SourcingPlatform,
    SourcingRegistry,
    get_sourcing_registry,
)
from recruiter_ai.twin.search_room.classifier import QueryIntent, _keyword_classify
from recruiter_ai.twin.search_room.blocks import SourcingPlanBlock, serialize_blocks


# ── Provider Unit Tests ──────────────────────────────────────────────────

def test_linkedin_provider_generates_assisted_query():
    provider = LinkedInSourcingProvider()
    assert provider.platform == "linkedin"
    assert ProviderCapability.QUERY_GENERATION in provider.capabilities
    assert ProviderCapability.ASSISTED_SEARCH in provider.capabilities

    ctx = SourcingContext(
        role_title="Senior Backend Engineer",
        must_have_skills=["Python", "FastAPI", "PostgreSQL"],
        preferred_skills=["Docker", "Kubernetes"],
        location="Bengaluru",
        target_count=20,
    )
    result = provider.generate_query(ctx)

    assert result.platform == "linkedin"
    assert '"Senior Backend Engineer"' in result.boolean_expression
    assert '"Python"' in result.boolean_expression
    assert '"FastAPI"' in result.boolean_expression
    assert "https://www.linkedin.com/search/results/people/?keywords=" in result.target_url
    assert len(result.search_tips) > 0


def test_naukri_provider_generates_assisted_query():
    provider = NaukriSourcingProvider()
    assert provider.platform == "naukri"

    ctx = SourcingContext(
        role_title="Fullstack Developer",
        must_have_skills=["React", "Node.js"],
        target_count=15,
    )
    result = provider.generate_query(ctx)

    assert result.platform == "naukri"
    assert '"Fullstack Developer"' in result.boolean_expression
    assert "https://www.naukri.com/candidates?keywords=" in result.target_url
    assert any("Resdex" in tip for tip in result.search_tips)


def test_github_provider_generates_assisted_query():
    provider = GitHubSourcingProvider()
    assert provider.platform == "github"

    ctx = SourcingContext(
        role_title="Backend Go Engineer",
        must_have_skills=["Golang", "Kubernetes"],
        location="India",
        target_count=10,
    )
    result = provider.generate_query(ctx)

    assert result.platform == "github"
    assert "language:go" in result.query_string
    assert 'location:"India"' in result.query_string
    assert "followers:>5" in result.query_string
    assert "https://github.com/search?" in result.target_url


# ── Registry Unit Tests ──────────────────────────────────────────────────

def test_sourcing_registry_defaults():
    registry = get_sourcing_registry()
    providers = registry.list_providers()
    platforms = [p.platform for p in providers]

    assert "linkedin" in platforms
    assert "naukri" in platforms
    assert "github" in platforms

    ctx = SourcingContext(
        role_title="Staff Engineer",
        must_have_skills=["Distributed Systems"],
    )
    # Generate for all default
    all_queries = registry.generate_plan(ctx)
    assert len(all_queries) == 3

    # Filter to LinkedIn only
    linkedin_only = registry.generate_plan(ctx, sources=["linkedin"])
    assert len(linkedin_only) == 1
    assert linkedin_only[0].platform == "linkedin"


# ── Classifier Heuristics ────────────────────────────────────────────────

def test_classifier_detects_external_sourcing():
    queries = [
        "Where can I find candidates for this role?",
        "Source candidates on LinkedIn",
        "Generate a sourcing plan for Naukri",
        "How do I find external candidates?",
        "Search linkedin for engineers",
        "Outbound talent search",
    ]
    for q in queries:
        intent = _keyword_classify(q)
        assert intent == QueryIntent.EXTERNAL_SOURCING, f"Expected EXTERNAL_SOURCING for query: '{q}'"


# ── Sourcing HTTP API Integration Tests ──────────────────────────────────

@pytest.mark.asyncio
async def test_sourcing_routes_flow(client: AsyncClient):
    await register_user(client, email="sourcing_lead@example.com", organization_name="Sourcing Corp")

    # 1. Create a hiring goal
    goal_res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Principal AI Architect", "description_raw": "Lead AI architecture with PyTorch and LLMs."},
    )
    assert goal_res.status_code == 201
    goal_id = goal_res.json()["id"]

    # 2. Preview sourcing plan
    plan_preview_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/plan",
        json={"sources": ["linkedin", "naukri"], "target_count": 25},
    )
    assert plan_preview_res.status_code == 200
    plan_preview = plan_preview_res.json()
    assert plan_preview["role_title"] == "Principal AI Architect"
    assert plan_preview["target_count"] == 25
    assert len(plan_preview["queries"]) == 2
    assert plan_preview["queries"][0]["platform"] == "linkedin"
    assert plan_preview["queries"][1]["platform"] == "naukri"

    # 3. Create / Launch a sourcing run
    create_run_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs",
        json={"sources": ["linkedin", "github"], "target_count": 30},
    )
    assert create_run_res.status_code == 201
    run = create_run_res.json()
    assert run["hiring_goal_id"] == goal_id
    assert run["status"] == "active"
    assert run["target_count"] == 30
    assert run["sources"] == ["linkedin", "github"]
    assert "linkedin" in run["queries"]
    assert "github" in run["queries"]
    run_id = run["id"]

    # 4. List sourcing runs
    list_res = await client.get(f"/v1/hiring-goals/{goal_id}/sourcing/runs")
    assert list_res.status_code == 200
    runs = list_res.json()
    assert len(runs) >= 1
    assert any(r["id"] == run_id for r in runs)

    # 5. Get sourcing run detail
    detail_res = await client.get(f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["id"] == run_id
    assert detail["candidate_links"] == []

    # 6. Update run status
    patch_res = await client.patch(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/status",
        json={"status": "completed"},
    )
    assert patch_res.status_code == 200
    updated = patch_res.json()
    assert updated["status"] == "completed"
    assert updated["completed_at"] is not None


# ── Search Room Twin Chat Integration Test ───────────────────────────────

@pytest.mark.asyncio
async def test_search_room_twin_external_sourcing_chat(client: AsyncClient):
    await register_user(client, email="recruiter_chat@example.com", organization_name="Chat Corp")

    goal_res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Lead DevOps Engineer", "description_raw": "Terraform and AWS infrastructure lead."},
    )
    assert goal_res.status_code == 201
    goal_id = goal_res.json()["id"]

    # Ask the Twin in chat to source candidates
    chat_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/search-room/twin/chat",
        json={"content": "Can you generate a sourcing plan for LinkedIn and Naukri?"},
    )
    assert chat_res.status_code == 200
    chat_data = chat_res.json()
    msg = chat_data["message"]

    assert msg["role"] == "assistant"
    assert msg["intent"] == "external_sourcing"

    # Find the SourcingPlanBlock
    blocks = msg["blocks"]
    sourcing_block = next((b for b in blocks if b.get("type") == "sourcing_plan"), None)
    assert sourcing_block is not None, "Expected sourcing_plan block in Twin response"
    assert sourcing_block["role_title"] == "Lead DevOps Engineer"
    assert len(sourcing_block["queries"]) >= 1

    # Text block introduction exists
    text_block = next((b for b in blocks if b.get("type") == "text"), None)
    assert text_block is not None
    assert "Lead DevOps Engineer" in text_block["content"]


# ── Phase 2: Extension Authentication Tests (Milestone 2A) ─────────────

@pytest.mark.asyncio
async def test_extension_auth_lifecycle(client: AsyncClient):
    # 1. Register a user
    await register_user(client, email="ext_recruiter@example.com", name="Ext Recruiter", organization_name="Ext Corp")

    # 2. Extension Login with invalid credentials returns 401
    bad_login = await client.post(
        "/v1/auth/extension/login",
        json={"email": "ext_recruiter@example.com", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401

    # 3. Extension Login with valid credentials returns scoped access & refresh tokens
    login_res = await client.post(
        "/v1/auth/extension/login",
        json={"email": "ext_recruiter@example.com", "password": "password123"},
    )
    assert login_res.status_code == 200
    auth_data = login_res.json()
    assert "access_token" in auth_data
    assert "refresh_token" in auth_data
    assert auth_data["access_token"].count(".") == 2  # a signed JWT
    assert auth_data["refresh_token"].startswith("twy_ext_ref_")
    assert auth_data["token_type"] == "Bearer"
    assert auth_data["expires_in"] == 3600
    assert auth_data["user"]["email"] == "ext_recruiter@example.com"
    org_id = auth_data["user"]["organization_id"]

    access_token = auth_data["access_token"]
    refresh_token = auth_data["refresh_token"]

    # 4. Access protected endpoint using Bearer token without web cookies
    bearer_client = AsyncClient(transport=client._transport, base_url="http://test")
    me_res = await bearer_client.get(
        "/v1/auth/extension/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert me_res.status_code == 200
    me_data = me_res.json()
    assert me_data["email"] == "ext_recruiter@example.com"
    assert me_data["organization_id"] == org_id

    # 5. Invalid or malformed bearer token returns 401
    bad_bearer = await bearer_client.get(
        "/v1/auth/extension/me",
        headers={"Authorization": "Bearer invalid_token_123"},
    )
    assert bad_bearer.status_code == 401

    # 6. Exchange refresh token for a newly rolled access token
    refresh_res = await client.post(
        "/v1/auth/extension/refresh",
        json={"refresh_token": refresh_token},
    )
    assert refresh_res.status_code == 200
    new_auth_data = refresh_res.json()
    assert "access_token" in new_auth_data
    assert new_auth_data["access_token"].count(".") == 2  # a signed JWT
    new_access_token = new_auth_data["access_token"]

    # Old access token replaced; new access token works
    test_new_res = await bearer_client.get(
        "/v1/auth/extension/me",
        headers={"Authorization": f"Bearer {new_access_token}"},
    )
    assert test_new_res.status_code == 200

    # 7. Explicitly revoke the refresh token
    revoke_res = await client.post(
        "/v1/auth/extension/revoke",
        json={"refresh_token": refresh_token},
    )
    assert revoke_res.status_code == 200

    # Refresh after revocation fails with 401
    refresh_again = await client.post(
        "/v1/auth/extension/refresh",
        json={"refresh_token": refresh_token},
    )
    assert refresh_again.status_code == 401


# ── Phase 2: Candidate Import API & Evaluation Pipeline (Milestone 2B & 2C)

@pytest.mark.asyncio
async def test_candidate_import_and_pipeline_integration(client: AsyncClient):
    # 1. Register User & log in via extension
    await register_user(client, email="sourcer@example.com", name="Lead Sourcer", organization_name="Alpha Tech")
    login_res = await client.post(
        "/v1/auth/extension/login",
        json={"email": "sourcer@example.com", "password": "password123"},
    )
    token = login_res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 2. Create Goal and Sourcing Run
    goal_res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Staff Cloud Engineer", "description_raw": "Expert in AWS, Kubernetes, and Go."},
        headers=headers,
    )
    assert goal_res.status_code == 201
    goal_id = goal_res.json()["id"]

    run_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs",
        json={"sources": ["linkedin", "github"], "target_count": 20},
        headers=headers,
    )
    assert run_res.status_code == 201
    run_id = run_res.json()["id"]

    # 3. Import Candidate (Metadata only, without resume)
    import_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Aarav Patel",
            "candidate_email": "aarav.patel@example.com",
            "current_title": "Senior Cloud Engineer",
            "current_company": "InnoSys",
            "location": "Bengaluru",
            "profile_url": "https://www.linkedin.com/in/aarav-patel-sample-000",
            "skills": "Go, Kubernetes, Terraform, Docker",
            "summary": "Cloud engineer with 7 years of distributed infrastructure experience.",
        },
    )
    assert import_res.status_code == 201
    data = import_res.json()
    assert data["source_platform"] == "linkedin"
    # D32: a LinkedIn profile without a resume is held as "Not yet applied" —
    # not read, not judged — until the person applies.
    assert data["held"] is True
    assert data["is_existing_candidate"] is False
    assert data["is_duplicate_resume"] is False
    assert data["job_id"] is None
    cand_id = data["candidate_id"]

    # Verify sourcing run counter incremented
    run_detail = (await client.get(f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}", headers=headers)).json()
    assert run_detail["imported_count"] == 1
    assert len(run_detail["candidate_links"]) == 1
    assert run_detail["candidate_links"][0]["candidate_id"] == cand_id

    # 4. Import Candidate with PDF Resume and verify background evaluation enqueue (Milestone 2C)
    fake_pdf_content = b"%PDF-1.4\n1 0 obj\n<<\n/Title (Aarav Patel Resume)\n>>\nendobj\ntrailer\n<<\n>>\n%%EOF"
    import_with_resume_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Priya Sharma",
            "candidate_email": "priya.sharma@example.com",
            "current_title": "Staff Kubernetes Architect",
            "current_company": "CloudNative Labs",
            "profile_url": "https://www.linkedin.com/in/priya-sharma-sample-000",
            "skills": "Kubernetes, Go, AWS, Helm",
        },
        files={
            "resume_file": ("priya_sharma_resume.pdf", fake_pdf_content, "application/pdf")
        },
    )
    assert import_with_resume_res.status_code == 201
    resume_import_data = import_with_resume_res.json()
    assert resume_import_data["status"] == "processing"
    assert resume_import_data["job_id"] is not None
    assert resume_import_data["is_duplicate_resume"] is False

    # 5. Entity deduplication: re-importing the same email updates profile and marks is_existing_candidate
    repeat_import_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Priya Sharma",
            "candidate_email": "priya.sharma@example.com",
            "current_title": "Staff Kubernetes Architect (Promoted)",
            "profile_url": "https://www.linkedin.com/in/priya-sharma-sample-000",
        },
    )
    assert repeat_import_res.status_code == 201
    repeat_data = repeat_import_res.json()
    assert repeat_data["is_existing_candidate"] is True
    assert repeat_data["candidate_id"] == resume_import_data["candidate_id"]
    assert repeat_data["status"] == "already_exists"

    # 6. Duplicate resume within goal detection
    duplicate_resume_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Another Candidate",
            "candidate_email": "another@example.com",
            "profile_url": "https://www.linkedin.com/in/another-sample-000",
        },
        files={
            "resume_file": ("another_resume.pdf", fake_pdf_content, "application/pdf")
        },
    )
    assert duplicate_resume_res.status_code == 201
    dup_data = duplicate_resume_res.json()
    assert dup_data["is_duplicate_resume"] is True

    # 7. Unsupported file format rejected with 415
    bad_file_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Bad File User",
        },
        files={
            "resume_file": ("payload.exe", b"binary executable content", "application/octet-stream")
        },
    )
    assert bad_file_res.status_code == 415

    # 8. Invalid source platform rejected with 422
    bad_platform_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "unsupported_platform",
            "candidate_name": "Tester",
        },
    )
    assert bad_platform_res.status_code == 422

    # 9. Invalid URL rejected with 422
    bad_url_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Tester",
            "profile_url": "javascript:alert(1)",
        },
    )
    assert bad_url_res.status_code == 422


# ── Phase 2: Security & IDOR Isolation Tests ─────────────────────────────

@pytest.mark.asyncio
async def test_cross_tenant_isolation_and_idor_prevention(client: AsyncClient):
    # Setup Org A with a goal and sourcing run
    await register_user(client, email="user_a@orga.example", name="User A", organization_name="Org A")
    login_a = await client.post(
        "/v1/auth/extension/login",
        json={"email": "user_a@orga.example", "password": "password123"},
    )
    token_a = login_a.json()["access_token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}

    goal_a = (await client.post(
        "/v1/hiring-goals",
        json={"title": "Org A Confidential Role", "description_raw": "Org A requirements"},
        headers=headers_a,
    )).json()["id"]

    run_a = (await client.post(
        f"/v1/hiring-goals/{goal_a}/sourcing/runs",
        json={"sources": ["linkedin"], "target_count": 10},
        headers=headers_a,
    )).json()["id"]

    # Setup Org B
    await register_user(client, email="user_b@orgb.example", name="User B", organization_name="Org B")
    login_b = await client.post(
        "/v1/auth/extension/login",
        json={"email": "user_b@orgb.example", "password": "password123"},
    )
    token_b = login_b.json()["access_token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Org B user attempts to access Org A's sourcing runs -> 404 (Not Found, no leak)
    idor_list = await client.get(
        f"/v1/hiring-goals/{goal_a}/sourcing/runs",
        headers=headers_b,
    )
    assert idor_list.status_code == 404

    # Org B user attempts to get Org A's run detail -> 404
    idor_get = await client.get(
        f"/v1/hiring-goals/{goal_a}/sourcing/runs/{run_a}",
        headers=headers_b,
    )
    assert idor_get.status_code == 404

    # Org B user attempts to import candidate into Org A's run -> 404
    idor_import = await client.post(
        f"/v1/hiring-goals/{goal_a}/sourcing/runs/{run_a}/import",
        headers=headers_b,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Infiltrator",
        },
    )
    assert idor_import.status_code == 404


@pytest.mark.asyncio
async def test_refresh_token_rotation_and_reuse_attack_revocation(client: AsyncClient):
    """Verify RFC 6819 refresh token rotation and automatic family invalidation upon reuse."""
    await register_user(client, email="token_user@test.example", name="Token Tester", organization_name="Token Org")
    login_res = await client.post(
        "/v1/auth/extension/login",
        json={"email": "token_user@test.example", "password": "password123"},
    )
    assert login_res.status_code == 200
    login_data = login_res.json()
    acc_1 = login_data["access_token"]
    ref_1 = login_data["refresh_token"]

    # 1. First refresh rotates the refresh token
    refresh_1 = await client.post(
        "/v1/auth/extension/refresh",
        json={"refresh_token": ref_1},
    )
    assert refresh_1.status_code == 200
    ref_data_1 = refresh_1.json()
    acc_2 = ref_data_1["access_token"]
    ref_2 = ref_data_1["refresh_token"]
    assert ref_2 != ref_1
    assert acc_2 != acc_1

    # 2. acc_2 is valid
    me_res = await client.get("/v1/auth/extension/me", headers={"Authorization": f"Bearer {acc_2}"})
    assert me_res.status_code == 200

    # 3. Attacker attempts to reuse the invalidated old refresh token ref_1
    reuse_res = await client.post(
        "/v1/auth/extension/refresh",
        json={"refresh_token": ref_1},
    )
    assert reuse_res.status_code == 401

    # 4. As a result of reuse detection, the entire token family has been revoked
    # Even the legitimately issued ref_2 and acc_2 are now rejected
    ref_2_after_breach = await client.post(
        "/v1/auth/extension/refresh",
        json={"refresh_token": ref_2},
    )
    assert ref_2_after_breach.status_code == 401

    acc_2_after_breach = await client.get(
        "/v1/auth/extension/me",
        headers={"Authorization": f"Bearer {acc_2}"},
    )
    assert acc_2_after_breach.status_code == 401


@pytest.mark.asyncio
async def test_magic_byte_validation_rejects_spoofed_files(client: AsyncClient):
    """Verify that file validation enforces binary magic bytes, rejecting spoofed extensions."""
    await register_user(client, email="magic_user@test.example", name="Magic Tester", organization_name="Magic Org")
    login = await client.post(
        "/v1/auth/extension/login",
        json={"email": "magic_user@test.example", "password": "password123"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    goal = (await client.post(
        "/v1/hiring-goals",
        json={"title": "Security Goal", "description_raw": "Security checks"},
        headers=headers,
    )).json()["id"]

    run = (await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs",
        json={"sources": ["linkedin"], "target_count": 5},
        headers=headers,
    )).json()["id"]

    # Spoofed PDF (has .pdf extension but binary content is not PDF)
    spoofed_pdf_res = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run}/import",
        headers=headers,
        data={"source_platform": "linkedin", "candidate_name": "Attacker"},
        files={"resume_file": ("exploit.pdf", b"<html><body>not a pdf</body></html>", "application/pdf")},
    )
    assert spoofed_pdf_res.status_code == 415
    assert "PDF binary signature" in spoofed_pdf_res.json()["error"]["message"]

    # Spoofed DOCX (has .docx extension but binary content is not ZIP/OpenXML)
    spoofed_docx_res = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run}/import",
        headers=headers,
        data={"source_platform": "linkedin", "candidate_name": "Attacker"},
        files={"resume_file": ("exploit.docx", b"malicious binary payload without PK", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert spoofed_docx_res.status_code == 415
    assert "ZIP binary signature" in spoofed_docx_res.json()["error"]["message"]


@pytest.mark.asyncio
async def test_idempotency_key_replay_and_url_deduplication(client: AsyncClient):
    """Verify idempotency key replay and candidate deduplication without email."""
    await register_user(client, email="idem_user@test.example", name="Idem Tester", organization_name="Idem Org")
    login = await client.post(
        "/v1/auth/extension/login",
        json={"email": "idem_user@test.example", "password": "password123"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    goal = (await client.post(
        "/v1/hiring-goals",
        json={"title": "Idem Goal", "description_raw": "Idem checks"},
        headers=headers,
    )).json()["id"]

    run = (await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs",
        json={"sources": ["linkedin"], "target_count": 5},
        headers=headers,
    )).json()["id"]

    fake_pdf = b"%PDF-1.4\n1 0 obj\n<< /Title (Idem Resume) >>\nendobj\ntrailer\n<<>>\n%%EOF"

    # 1. First import with idempotency_key
    res_1 = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Kavita Rao",
            "profile_url": "https://www.linkedin.com/in/kavita-rao-sample-000",
            "idempotency_key": "req-key-001",
        },
        files={"resume_file": ("kavita.pdf", fake_pdf, "application/pdf")},
    )
    assert res_1.status_code == 201
    data_1 = res_1.json()
    assert data_1["candidate_id"] is not None
    assert data_1["import_id"] is not None

    # 2. Retry identical request with same idempotency_key -> Idempotent replay
    res_retry = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Kavita Rao",
            "profile_url": "https://www.linkedin.com/in/kavita-rao-sample-000",
            "idempotency_key": "req-key-001",
        },
        files={"resume_file": ("kavita.pdf", fake_pdf, "application/pdf")},
    )
    assert res_retry.status_code == 201
    data_retry = res_retry.json()
    assert data_retry["import_id"] == data_1["import_id"]
    assert data_retry["candidate_id"] == data_1["candidate_id"]
    assert "Idempotent replay" in data_retry["message"]

    # 3. Candidate deduplication without email (matching profile_url in tenant)
    # Importing without an email but with the exact same profile_url in another run
    run_2 = (await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs",
        json={"sources": ["linkedin"], "target_count": 5},
        headers=headers,
    )).json()["id"]

    res_url_dup = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run_2}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Kavita Rao (Update)",
            "profile_url": "https://www.linkedin.com/in/kavita-rao-sample-000",
            "current_title": "Lead Architect",
        },
    )
    assert res_url_dup.status_code == 201
    data_url_dup = res_url_dup.json()
    assert data_url_dup["is_existing_candidate"] is True
    assert data_url_dup["candidate_id"] == data_1["candidate_id"]


# ── Milestone 3A: Orchestration, Lifecycle & Recovery Tests ─────────────

@pytest.mark.asyncio
async def test_sourcing_run_progress_and_terminal_lifecycle(client: AsyncClient):
    """Verify run status transitions, terminal states, and progress metric computation."""
    await register_user(client, email="orch_user@test.example", name="Orch User", organization_name="Orch Org")
    login = await client.post(
        "/v1/auth/extension/login",
        json={"email": "orch_user@test.example", "password": "password123"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    goal = (await client.post(
        "/v1/hiring-goals",
        json={"title": "Orchestration Goal", "description_raw": "Lifecycle testing"},
        headers=headers,
    )).json()["id"]

    # 1. Create run in active status
    run_res = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs",
        json={"sources": ["linkedin", "github"], "target_count": 10},
        headers=headers,
    )
    run_id = run_res.json()["id"]

    # 2. Import 1 candidate with PDF resume
    fake_pdf = b"%PDF-1.4\n1 0 obj\n<< /Title (Resume) >>\nendobj\ntrailer\n<<>>\n%%EOF"
    cand_1 = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={"source_platform": "linkedin", "candidate_name": "Candidate One", "candidate_email": "one@test.example"},
        files={"resume_file": ("resume1.pdf", fake_pdf, "application/pdf")},
    )
    assert cand_1.status_code == 201
    cand_1_data = cand_1.json()
    app_id = cand_1_data["application_id"]

    # 3. Import 1 candidate without resume
    cand_2 = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={"source_platform": "github", "candidate_name": "Candidate Two", "candidate_email": "two@test.example"},
    )
    assert cand_2.status_code == 201

    # 4. Verify authoritative run metrics
    detail = (await client.get(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run_id}",
        headers=headers,
    )).json()

    assert detail["imported_count"] == 2
    assert detail["processing_count"] == 1
    assert len(detail["candidate_details"]) == 2
    names = [c["candidate_name"] for c in detail["candidate_details"]]
    assert "Candidate One" in names
    assert "Candidate Two" in names

    # 5. Status transitions: active -> completed
    patch_completed = await client.patch(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run_id}/status",
        headers=headers,
        json={"status": "completed"},
    )
    assert patch_completed.status_code == 200
    assert patch_completed.json()["status"] == "completed"

    # 6. Terminal state check: completed run cannot transition back to active (returns 409)
    patch_invalid = await client.patch(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run_id}/status",
        headers=headers,
        json={"status": "active"},
    )
    assert patch_invalid.status_code == 409

    # 7. Terminal state check: completed run rejects new candidate imports (returns 409)
    import_blocked = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={"source_platform": "linkedin", "candidate_name": "Late Candidate"},
    )
    assert import_blocked.status_code == 409
    assert "Cannot import candidates into a completed sourcing run" in import_blocked.json()["error"]["message"]


@pytest.mark.asyncio
async def test_failed_candidate_processing_retry_flow(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]):
    """Verify that a candidate with failed processing can be retried and recovered."""
    await register_user(client, email="retry_user@test.example", name="Retry User", organization_name="Retry Org")
    login = await client.post(
        "/v1/auth/extension/login",
        json={"email": "retry_user@test.example", "password": "password123"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    goal = (await client.post(
        "/v1/hiring-goals",
        json={"title": "Recovery Goal", "description_raw": "Failure testing"},
        headers=headers,
    )).json()["id"]

    run = (await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs",
        json={"sources": ["linkedin"], "target_count": 5},
        headers=headers,
    )).json()["id"]

    fake_pdf = b"%PDF-1.4\n1 0 obj\n<< /Title (Resume) >>\nendobj\ntrailer\n<<>>\n%%EOF"
    cand = (await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run}/import",
        headers=headers,
        data={"source_platform": "linkedin", "candidate_name": "Failed Candidate", "candidate_email": "fail@test.example"},
        files={"resume_file": ("resume.pdf", fake_pdf, "application/pdf")},
    )).json()

    app_id = cand["application_id"]

    # Mark the job failed directly in test database
    from sqlalchemy import update
    from recruiter_ai.domain.models.candidate import CandidateProcessingJob

    async with session_factory() as session:
        await session.execute(
            update(CandidateProcessingJob)
            .where(CandidateProcessingJob.application_id == app_id)
            .values(status="failed", last_error_code="PARSER_TIMEOUT", last_error_detail="Parser timeout: PDF stream damaged")
        )
        await session.commit()

    # Verify run detail reports the failure
    run_detail = (await client.get(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run}",
        headers=headers,
    )).json()
    assert run_detail["failed_count"] == 1
    assert run_detail["candidate_details"][0]["processing_status"] == "failed"
    assert "Parser timeout" in run_detail["candidate_details"][0]["error_message"]

    # Trigger safe retry via retry endpoint
    retry_res = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run}/candidates/{app_id}/retry",
        headers=headers,
    )
    assert retry_res.status_code == 200
    assert retry_res.json()["status"] == "queued"

    # Verify job is now queued again
    run_detail_after = (await client.get(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run}",
        headers=headers,
    )).json()
    assert run_detail_after["failed_count"] == 0
    assert run_detail_after["processing_count"] == 1


@pytest.mark.asyncio
async def test_twin_sourcing_run_summary_query(client: AsyncClient):
    """Verify Twin generates a SourcingRunSummaryBlock when asked about sourcing progress."""
    await register_user(client, email="twin_sourcing@test.example", name="Twin Sourcer", organization_name="Twin Org")
    login = await client.post(
        "/v1/auth/extension/login",
        json={"email": "twin_sourcing@test.example", "password": "password123"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    goal = (await client.post(
        "/v1/hiring-goals",
        json={"title": "Platform Lead", "description_raw": "Platform engineering skills"},
        headers=headers,
    )).json()["id"]

    # Create run and import 1 candidate
    run = (await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs",
        json={"sources": ["linkedin", "github"], "target_count": 8},
        headers=headers,
    )).json()["id"]

    await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run}/import",
        headers=headers,
        data={"source_platform": "github", "candidate_name": "Lio Sample", "candidate_email": "lio@example.com"},
    )

    # Ask Twin about sourcing status
    chat_res = await client.post(
        f"/v1/hiring-goals/{goal}/search-room/twin/chat",
        headers=headers,
        json={"content": "What is the status of our sourcing run? How many imported?"},
    )
    data = chat_res.json()
    blocks = data.get("blocks") or data.get("message", {}).get("blocks", [])
    block_types = [b["type"] for b in blocks]
    assert "sourcing_run_summary" in block_types

    summary_block = next(b for b in blocks if b["type"] == "sourcing_run_summary")
    assert summary_block["imported_count"] == 1
    assert summary_block["target_count"] == 8
    assert summary_block["status"] == "active"


@pytest.mark.asyncio
async def test_search_room_applications_sourcing_attribution_and_retry(
    client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
):
    """Verify application list exposes sourcing attribution, supports filters, and enables safe retries."""
    await register_user(client, email="attribution_test@test.example", name="Attr Tester", organization_name="Attr Org")
    login = await client.post(
        "/v1/auth/extension/login",
        json={"email": "attribution_test@test.example", "password": "password123"},
    )
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    goal = (await client.post(
        "/v1/hiring-goals",
        json={"title": "Data Engineer", "description_raw": "ETL and Python"},
        headers=headers,
    )).json()["id"]

    run = (await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs",
        json={"sources": ["linkedin", "github"], "target_count": 5},
        headers=headers,
    )).json()["id"]

    # Import LinkedIn candidate with resume
    imp = await client.post(
        f"/v1/hiring-goals/{goal}/sourcing/runs/{run}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Ada Sample",
            "candidate_email": "ada@example.com",
            "external_profile_url": "https://linkedin.com/in/ada-sample",
        },
        files={"resume_file": ("resume.pdf", b"%PDF-1.4 test resume", "application/pdf")},
    )
    assert imp.status_code == 201
    app_id = imp.json()["application_id"]

    # 1. Verify candidate application list attribution
    apps_res = await client.get(f"/v1/hiring-goals/{goal}/applications", headers=headers)
    assert apps_res.status_code == 200
    apps_data = apps_res.json()
    assert len(apps_data) == 1
    cand_app = apps_data[0]
    assert cand_app["application_id"] == app_id
    assert cand_app["sourcing_run_id"] == run
    assert cand_app["source_platform"] == "linkedin"
    assert cand_app["external_profile_url"] == "https://linkedin.com/in/ada-sample"
    assert cand_app["processing_status"] in ("queued", "running", "completed", "failed")

    # 2. Verify single application detail attribution
    detail_res = await client.get(f"/v1/applications/{app_id}", headers=headers)
    assert detail_res.status_code == 200
    detail_data = detail_res.json()
    assert detail_data["sourcing_run_id"] == run
    assert detail_data["source_platform"] == "linkedin"
    assert detail_data["external_profile_url"] == "https://linkedin.com/in/ada-sample"

    # 3. Test filtering
    # Platform match
    filter_li = await client.get(f"/v1/hiring-goals/{goal}/applications?source_platform=linkedin", headers=headers)
    assert len(filter_li.json()) == 1

    # Platform mismatch
    filter_nk = await client.get(f"/v1/hiring-goals/{goal}/applications?source_platform=naukri", headers=headers)
    assert len(filter_nk.json()) == 0

    # Run ID match
    filter_run = await client.get(f"/v1/hiring-goals/{goal}/applications?sourcing_run_id={run}", headers=headers)
    assert len(filter_run.json()) == 1

    # Run ID mismatch
    random_run = str(uuid4())
    filter_mismatch_run = await client.get(f"/v1/hiring-goals/{goal}/applications?sourcing_run_id={random_run}", headers=headers)
    assert len(filter_mismatch_run.json()) == 0

    # 4. Safe retry testing
    # Active job retry should conflict (409)
    retry_active = await client.post(
        f"/v1/hiring-goals/{goal}/applications/{app_id}/retry-processing",
        headers=headers,
    )
    assert retry_active.status_code == 409
    assert "already processing" in retry_active.text.lower()

    # Set job to failed in database
    from sqlalchemy import select
    from recruiter_ai.domain.models.candidate import CandidateProcessingJob
    from recruiter_ai.domain.enums import ProcessingJobStatus
    async with session_factory() as session:
        job = (await session.execute(
            select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == UUID(app_id))
        )).scalars().first()
        job.status = ProcessingJobStatus.FAILED.value
        job.last_error_code = "PARSE_ERROR"
        job.last_error_detail = "Corrupted resume format"
        await session.commit()

    # Application list now reflects failed status & error
    apps_after_fail = await client.get(f"/v1/hiring-goals/{goal}/applications", headers=headers)
    assert apps_after_fail.json()[0]["processing_status"] == "failed"
    assert apps_after_fail.json()[0]["processing_error"] == "Corrupted resume format"

    # Execute retry
    retry_res = await client.post(
        f"/v1/hiring-goals/{goal}/applications/{app_id}/retry-processing",
        headers=headers,
    )
    assert retry_res.status_code == 200
    assert retry_res.json()["status"] == "queued"
    assert retry_res.json()["retry_count"] >= 1







def test_sourcing_plan_uses_the_number_the_recruiter_asked_for() -> None:
    from recruiter_ai.twin.search_room.engine import requested_target_count

    assert requested_target_count("Find 15 backend engineers on LinkedIn") == 15
    assert requested_target_count("Plan a sourcing run on Naukri") == 20
    assert requested_target_count("Find 0 people") == 20  # not a real target
    assert requested_target_count("Find 2000 people") == 20  # out of range, not guessed
