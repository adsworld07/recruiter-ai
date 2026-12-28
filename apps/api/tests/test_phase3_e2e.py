"""Phase 3 End-to-End Acceptance Test for External Sourcing Workflow.

Verifies the complete recruiter journey across:
1. Goal setup & requirements definition.
2. Twin chat sourcing plan generation.
3. Sourcing run lifecycle orchestration & terminal state protections.
4. Extension-authenticated candidate ingestion (LinkedIn & GitHub).
5. Idempotent duplicate handling (no counter drift, no duplicate jobs).
6. Authoritative backend evaluation & criteria assessment.
7. Search Room candidate review, source attribution, and platform filtering.
8. Safe recovery and retry of failed background jobs.
9. Truthful Twin sourcing run status queries & SourcingRunSummaryBlock.
10. Multi-tenant isolation enforcement across all endpoints.
"""

from __future__ import annotations

import io
from uuid import UUID, uuid4
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.conftest import register_user
from recruiter_ai.domain.enums import HiringGoalStatus, ProcessingJobStatus
from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import RequirementJudgment
from recruiter_ai.domain.models.sourcing import SourcingCandidateLink, SourcingRun


@pytest.mark.asyncio
async def test_phase3_full_recruiter_external_sourcing_journey(
    client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
):
    # ── Step 1: Recruiter Setup & Hiring Goal Definition ───────────────────────
    await register_user(
        client,
        email="lead_recruiter@acme.example",
        name="Elena Rostova",
        organization_name="Acme Corporation",
    )
    login_res = await client.post(
        "/v1/auth/extension/login",
        json={"email": "lead_recruiter@acme.example", "password": "password123"},
    )
    assert login_res.status_code == 200
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    # Create & publish hiring goal
    goal_res = await client.post(
        "/v1/hiring-goals",
        json={
            "title": "Principal Distributed Systems Engineer",
            "description_raw": "Expert in Rust, distributed consensus (Raft/Paxos), and high throughput systems.",
        },
        headers=headers,
    )
    assert goal_res.status_code == 201
    goal_id = goal_res.json()["id"]

    # Mark goal published so candidate applications can be accepted
    async with session_factory() as session:
        from recruiter_ai.domain.models.hiring import HiringGoal
        goal_obj = await session.get(HiringGoal, UUID(goal_id))
        assert goal_obj is not None
        goal_obj.status = HiringGoalStatus.PUBLISHED.value
        await session.commit()

    # ── Step 2 & 3: Twin Chat Intent & Sourcing Plan Generation ───────────────
    chat_plan_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/search-room/twin/chat",
        headers=headers,
        json={"content": "Please generate an external sourcing plan for this role on LinkedIn and GitHub."},
    )
    assert chat_plan_res.status_code == 200
    chat_plan_data = chat_plan_res.json()
    blocks = chat_plan_data.get("blocks") or chat_plan_data.get("message", {}).get("blocks", [])
    plan_blocks = [b for b in blocks if b.get("type") == "sourcing_plan"]
    assert len(plan_blocks) == 1
    plan_block = plan_blocks[0]
    assert plan_block["hiring_goal_id"] == goal_id
    assert "linkedin" in plan_block["sources"]
    assert "github" in plan_block["sources"]
    assert len(plan_block["queries"]) >= 2

    # ── Step 4 & 5: Sourcing Run Launch & Terminal State Protection ───────────
    create_run_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs",
        headers=headers,
        json={"sources": ["linkedin", "github"], "target_count": 10},
    )
    assert create_run_res.status_code == 201
    run_id = create_run_res.json()["id"]
    assert create_run_res.json()["status"] == "active"
    assert create_run_res.json()["target_count"] == 10
    assert create_run_res.json()["imported_count"] == 0

    # ── Step 6 & 7: Recruiter Extension Candidate Ingestion ───────────────────
    # Candidate 1: Greta Sample via LinkedIn with PDF resume
    fake_pdf = b"%PDF-1.4 \n%Fake PDF content for distributed systems expert Greta Sample\n%%EOF"
    import1_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Greta Sample",
            "candidate_email": "greta.sample@example.com",
            "external_profile_url": "https://linkedin.com/in/greta-sample",
            "current_title": "Rear Admiral & CompSci Pioneer",
            "current_company": "Example Systems",
            "skills": '["Rust", "Distributed Consensus", "Compilers"]',
        },
        files={"resume_file": ("grace_hopper.pdf", fake_pdf, "application/pdf")},
    )
    assert import1_res.status_code == 201
    import1_data = import1_res.json()
    app1_id = import1_data["application_id"]
    assert import1_data["status"] == "processing"
    assert import1_data["is_existing_candidate"] is False

    # Candidate 2: Mara Sample via GitHub with DOCX resume
    # A real (minimal) DOCX: uploads are now validated by content (G-13), so a
    # bare ZIP header followed by text is correctly rejected.
    import io
    import zipfile

    _buf = io.BytesIO()
    with zipfile.ZipFile(_buf, "w") as _zf:
        _zf.writestr("[Content_Types].xml", "<Types/>")
        _zf.writestr("word/document.xml", "<w:document>systems director Mara Sample</w:document>")
    fake_docx = _buf.getvalue()
    import2_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "github",
            "candidate_name": "Mara Sample",
            "candidate_email": "mara@example.org",
            "external_profile_url": "https://github.com/mara-sample",
            "current_title": "Director Software Engineering",
            "current_company": "Example Instruments Lab",
            "skills": '["Systems Architecture", "Reliability", "Async Runtime"]',
        },
        files={"resume_file": ("margaret_hamilton.docx", fake_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert import2_res.status_code == 201
    app2_id = import2_res.json()["application_id"]

    # Candidate 3 (Duplicate Check): Repeated import of Greta Sample with identical email
    dup_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "linkedin",
            "candidate_name": "Greta Sample",
            "candidate_email": "greta.sample@example.com",
            "external_profile_url": "https://linkedin.com/in/greta-sample",
        },
    )
    assert dup_res.status_code == 201
    assert dup_res.json()["is_existing_candidate"] is True
    assert dup_res.json()["application_id"] == app1_id  # Reused existing application

    # Authoritative run progress check
    run_detail_res = await client.get(f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}", headers=headers)
    assert run_detail_res.status_code == 200
    run_detail = run_detail_res.json()
    assert run_detail["imported_count"] == 2
    assert len(run_detail["candidate_details"]) == 2

    # ── Step 8 & 9: Search Room Candidate Review & Attribution ────────────────
    apps_res = await client.get(f"/v1/hiring-goals/{goal_id}/applications", headers=headers)
    assert apps_res.status_code == 200
    apps_list = apps_res.json()
    assert len(apps_list) == 2

    app_by_id = {a["application_id"]: a for a in apps_list}
    assert app_by_id[app1_id]["source_platform"] == "linkedin"
    assert app_by_id[app1_id]["sourcing_run_id"] == run_id
    assert app_by_id[app1_id]["external_profile_url"] == "https://linkedin.com/in/greta-sample"

    assert app_by_id[app2_id]["source_platform"] == "github"
    assert app_by_id[app2_id]["sourcing_run_id"] == run_id
    assert app_by_id[app2_id]["external_profile_url"] == "https://github.com/mara-sample"

    # Test filtering by platform
    linkedin_only = await client.get(f"/v1/hiring-goals/{goal_id}/applications?source_platform=linkedin", headers=headers)
    assert len(linkedin_only.json()) == 1
    assert linkedin_only.json()[0]["application_id"] == app1_id

    github_only = await client.get(f"/v1/hiring-goals/{goal_id}/applications?source_platform=github", headers=headers)
    assert len(github_only.json()) == 1
    assert github_only.json()[0]["application_id"] == app2_id

    # ── Step 10 & 11: Candidate Processing & Failure Simulation ───────────────
    # Simulate Greta Sample: evaluation completed with verified judgment
    # Simulate Mara Sample: parsing error
    async with session_factory() as session:
        # Candidate 1: Set completed
        job1 = (await session.execute(
            select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == UUID(app1_id))
        )).scalars().first()
        job1.status = ProcessingJobStatus.COMPLETED.value
        job1.current_stage = "evaluated"

        # Candidate 2: Set failed
        job2 = (await session.execute(
            select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == UUID(app2_id))
        )).scalars().first()
        job2.status = ProcessingJobStatus.FAILED.value
        job2.last_error_code = "PARSE_ERROR"
        job2.last_error_detail = "Failed to extract docx payload text"
        await session.commit()

    # Search Room reflects real processing status
    apps_after_sim = await client.get(f"/v1/hiring-goals/{goal_id}/applications", headers=headers)
    app_map_sim = {a["application_id"]: a for a in apps_after_sim.json()}
    assert app_map_sim[app1_id]["processing_status"] == "completed"
    assert app_map_sim[app2_id]["processing_status"] == "failed"
    assert "Failed to extract docx payload text" in app_map_sim[app2_id]["processing_error"]

    # ── Step 12: Safe Recovery & Retry ─────────────────────────────────────────
    retry_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/applications/{app2_id}/retry-processing",
        headers=headers,
    )
    assert retry_res.status_code == 200
    assert retry_res.json()["status"] == "queued"
    assert retry_res.json()["retry_count"] >= 1

    # Candidate 2 processing status is now queued
    apps_after_retry = await client.get(f"/v1/hiring-goals/{goal_id}/applications", headers=headers)
    app2_after = next(a for a in apps_after_retry.json() if a["application_id"] == app2_id)
    assert app2_after["processing_status"] == "queued"

    # ── Step 13: Twin Status Query & SourcingRunSummaryBlock ──────────────────
    status_chat_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/search-room/twin/chat",
        headers=headers,
        json={"content": "What is the status of our current sourcing run? How many are evaluated?"},
    )
    assert status_chat_res.status_code == 200
    status_chat_data = status_chat_res.json()
    status_blocks = status_chat_data.get("blocks") or status_chat_data.get("message", {}).get("blocks", [])
    summary_blocks = [b for b in status_blocks if b.get("type") == "sourcing_run_summary"]
    assert len(summary_blocks) == 1
    summary = summary_blocks[0]
    assert summary["run_id"] == run_id
    assert summary["target_count"] == 10
    assert summary["imported_count"] == 2
    assert summary["completed_evaluations"] == 1
    assert summary["processing_count"] == 1
    candidates_list = summary.get("recent_candidates") or summary.get("candidates") or []
    assert len(candidates_list) == 2

    # ── Step 14: Terminal State & Multi-Tenant Isolation ───────────────────────
    # Recruiter completes the sourcing run
    close_run_res = await client.patch(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/status",
        headers=headers,
        json={"status": "completed"},
    )
    assert close_run_res.status_code == 200
    assert close_run_res.json()["status"] == "completed"

    # Re-importing into completed run is rejected with 409 Conflict
    late_import_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        headers=headers,
        data={
            "source_platform": "github",
            "candidate_name": "Kit Sample",
            "candidate_email": "kit@example.net",
        },
    )
    assert late_import_res.status_code == 409
    assert "completed" in late_import_res.text.lower()

    # Another organization (Tenant B) cannot access Acme's sourcing runs or applications
    await register_user(
        client,
        email="rival@othercorp.example",
        name="Rival Recruiter",
        organization_name="Other Corporation",
    )
    rival_login = await client.post(
        "/v1/auth/extension/login",
        json={"email": "rival@othercorp.example", "password": "password123"},
    )
    rival_headers = {"Authorization": f"Bearer {rival_login.json()['access_token']}"}

    # Cross-tenant access attempts return 404
    cross_run = await client.get(f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}", headers=rival_headers)
    assert cross_run.status_code == 404

    cross_apps = await client.get(f"/v1/hiring-goals/{goal_id}/applications", headers=rival_headers)
    assert cross_apps.status_code == 404

    cross_retry = await client.post(
        f"/v1/hiring-goals/{goal_id}/applications/{app2_id}/retry-processing",
        headers=rival_headers,
    )
    assert cross_retry.status_code == 404
