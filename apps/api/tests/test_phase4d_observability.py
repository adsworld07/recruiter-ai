"""Phase 4D Observability, Health & Readiness, and Pilot Telemetry Tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4
import pytest
from httpx import AsyncClient

from tests.conftest import register_user
from recruiter_ai.sourcing.telemetry import (
    log_sourcing_run_created,
    log_sourcing_run_status,
    log_import_attempt,
    log_import_success,
    log_import_duplicate,
    log_import_idempotent_replay,
    log_import_failed,
    log_job_enqueued,
    log_job_started,
    log_job_stage,
    log_job_completed,
    log_job_failed,
    log_stalled_job_recovered,
    log_job_retried,
)


@pytest.mark.asyncio
async def test_livez_and_readyz_healthy(client: AsyncClient):
    # 1. /livez always returns 200 and status ok
    live_res = await client.get("/livez")
    assert live_res.status_code == 200
    assert live_res.json()["status"] == "ok"

    # 2. /readyz returns 200 when local dependencies are healthy
    ready_res = await client.get("/readyz")
    assert ready_res.status_code == 200
    body = ready_res.json()
    assert body["status"] == "ready"
    assert "components" in body
    assert body["components"]["database"] == "up"
    assert body["components"]["storage"] == "up"

    # Verify credentials/passwords/tokens are NOT leaked in readyz output
    ready_text = ready_res.text.lower()
    assert "password" not in ready_text
    assert "secret" not in ready_text
    assert "bearer" not in ready_text


@pytest.mark.asyncio
async def test_readyz_reports_503_on_storage_failure(client: AsyncClient):
    with patch("recruiter_ai.http.routes.health.check_storage_health", return_value=False):
        res = await client.get("/readyz")
        assert res.status_code == 503
        data = res.json()
        assert data["status"] == "not_ready"
        assert data["components"]["storage"] == "down"


@pytest.mark.asyncio
async def test_readyz_reports_503_on_database_failure(client: AsyncClient):
    with patch("recruiter_ai.http.routes.health.check_db_health", new_callable=AsyncMock) as mock_db:
        mock_db.return_value = False
        res = await client.get("/readyz")
        assert res.status_code == 503
        data = res.json()
        assert data["status"] == "not_ready"
        assert data["components"]["database"] == "down"


@pytest.mark.asyncio
async def test_sourcing_pilot_metrics_calculation(client: AsyncClient):
    # 1. Setup tenant & hiring goal
    await register_user(client, email="pilot_metrics_recruiter@example.com", organization_name="Pilot Metrics Corp")

    goal_res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Staff Platform Engineer", "description_raw": "Platform reliability lead."},
    )
    assert goal_res.status_code == 201
    goal_id = goal_res.json()["id"]

    # 2. Query metrics before any sourcing runs
    empty_metrics = await client.get(f"/v1/hiring-goals/{goal_id}/sourcing/metrics")
    assert empty_metrics.status_code == 200
    m0 = empty_metrics.json()
    assert m0["total_runs"] == 0
    assert m0["active_runs"] == 0
    assert m0["total_candidates_imported"] == 0
    assert m0["duplicate_detection_rate"] == 0.0

    # 3. Create a sourcing run
    run_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs",
        json={"role_title": "Staff Platform Engineer", "sources": ["linkedin"], "target_count": 5},
    )
    assert run_res.status_code == 201
    run_id = run_res.json()["id"]

    # 4. Import a candidate
    dummy_pdf = b"%PDF-1.4\n1 0 obj\n<< /Title (Staff Platform Resume) >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF"
    files = {"resume_file": ("resume.pdf", dummy_pdf, "application/pdf")}
    data = {
        "candidate_name": "Arun Verma",
        "candidate_email": "arun.verma@example.com",
        "source_platform": "linkedin",
        "profile_url": "https://linkedin.com/in/arunverma-sample-000",
        "idempotency_key": "pilot-test-key-001",
    }
    import_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        data=data,
        files=files,
    )
    assert import_res.status_code == 201

    # 5. Replay import with same idempotency key (idempotent replay)
    files2 = {"resume_file": ("resume.pdf", dummy_pdf, "application/pdf")}
    replay_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/sourcing/runs/{run_id}/import",
        data=data,
        files=files2,
    )
    assert replay_res.status_code in (200, 201)
    assert replay_res.json()["status"] in ("duplicate_skipped", "processing")

    # 6. Query pilot metrics again
    metrics_res = await client.get(f"/v1/hiring-goals/{goal_id}/sourcing/metrics")
    assert metrics_res.status_code == 200
    m = metrics_res.json()

    assert m["total_runs"] == 1
    assert m["active_runs"] == 1
    assert m["completed_runs"] == 0
    assert m["total_candidates_imported"] == 1
    assert m["total_imports_attempted"] == 1
    assert m["jobs_enqueued"] >= 1
    assert "retry_success_rate" in m
    assert "avg_queue_delay_seconds" in m
    assert "avg_processing_time_seconds" in m
    assert "candidates_with_evidence_rate" in m


@pytest.mark.asyncio
async def test_operator_diagnostics_and_tenant_isolation(client: AsyncClient):
    # Setup Tenant A
    await register_user(client, email="tenant_a_ops@example.com", organization_name="Tenant A Org")
    goal_res_a = await client.post(
        "/v1/hiring-goals",
        json={"title": "Cloud Architect", "description_raw": "AWS GCP Architect."},
    )
    assert goal_res_a.status_code == 201
    goal_id_a = goal_res_a.json()["id"]

    run_res_a = await client.post(
        f"/v1/hiring-goals/{goal_id_a}/sourcing/runs",
        json={"role_title": "Cloud Architect", "sources": ["github"], "target_count": 10},
    )
    assert run_res_a.status_code == 201

    # Call diagnostics as Tenant A
    diag_res_a = await client.get("/v1/sourcing/operations/diagnostics")
    assert diag_res_a.status_code == 200
    diag_a = diag_res_a.json()
    assert "status" in diag_a
    assert "infrastructure" in diag_a
    assert diag_a["infrastructure"]["database"] == "connected"
    assert "pipeline_state" in diag_a
    assert "active_running_jobs_count" in diag_a["pipeline_state"]
    assert "stalled_candidates" in diag_a
    assert "recent_failed_candidates" in diag_a
    assert "operator_runbook" in diag_a

    # Verify no leaked credentials or tokens in operator diagnostics
    diag_text = diag_res_a.text.lower()
    assert "password" not in diag_text
    assert "secret_key" not in diag_text
    assert "authorization" not in diag_text

    # Setup Tenant B
    await register_user(client, email="tenant_b_ops@example.com", organization_name="Tenant B Org")
    diag_res_b = await client.get("/v1/sourcing/operations/diagnostics")
    assert diag_res_b.status_code == 200
    diag_b = diag_res_b.json()
    # Tenant B has no jobs in pipeline
    assert diag_b["pipeline_state"]["active_running_jobs_count"] == 0
    assert len(diag_b["stalled_candidates"]) == 0


def test_structured_telemetry_functions_execute_safely():
    # Verify all telemetry emission functions execute without raising exceptions
    run_id = uuid4()
    goal_id = uuid4()
    org_id = uuid4()
    user_id = uuid4()
    cand_id = uuid4()
    app_id = uuid4()
    job_id = uuid4()

    log_sourcing_run_created(
        run_id=run_id,
        goal_id=goal_id,
        org_id=org_id,
        user_id=user_id,
        sources=["linkedin", "github"],
        target_count=10,
    )

    log_sourcing_run_status(
        run_id=run_id,
        goal_id=goal_id,
        org_id=org_id,
        old_status="active",
        new_status="completed",
        reason="Target reached",
    )

    log_import_attempt(
        run_id=run_id,
        goal_id=goal_id,
        org_id=org_id,
        source_platform="linkedin",
        has_resume=True,
        has_idempotency_key=True,
    )

    log_import_success(
        run_id=run_id,
        goal_id=goal_id,
        org_id=org_id,
        candidate_id=cand_id,
        application_id=app_id,
        import_id=uuid4(),
        status="imported",
        job_id=job_id,
    )

    log_import_duplicate(
        run_id=run_id,
        goal_id=goal_id,
        org_id=org_id,
        candidate_id=cand_id,
        application_id=app_id,
        is_existing_candidate=True,
        is_duplicate_resume=False,
        reason="Existing profile URL",
    )

    log_import_idempotent_replay(
        run_id=run_id,
        goal_id=goal_id,
        org_id=org_id,
        application_id=app_id,
        idempotency_key="key-abc",
    )

    log_import_failed(
        run_id=run_id,
        goal_id=goal_id,
        org_id=org_id,
        source_platform="linkedin",
        status_code=422,
        error_code="INVALID_RESUME_FORMAT",
        reason="Corrupt magic bytes",
    )

    log_job_enqueued(
        job_id=job_id,
        application_id=app_id,
        goal_id=goal_id,
        org_id=org_id,
    )

    log_job_started(
        job_id=job_id,
        application_id=app_id,
        goal_id=goal_id,
        org_id=org_id,
        queue_delay_ms=142.5,
        attempt=1,
    )

    log_job_stage(
        job_id=job_id,
        application_id=app_id,
        goal_id=goal_id,
        org_id=org_id,
        stage_from="queued",
        stage_to="parsing",
        stage_duration_ms=45.2,
    )

    log_job_completed(
        job_id=job_id,
        application_id=app_id,
        goal_id=goal_id,
        org_id=org_id,
        total_duration_ms=1250.0,
        evidence_count=4,
        decision_type="advance",
    )

    log_job_failed(
        job_id=job_id,
        application_id=app_id,
        goal_id=goal_id,
        org_id=org_id,
        error_code="EXTRACTION_TIMEOUT",
        stage="parsing",
        duration_ms=30000.0,
        retryable=True,
    )

    log_stalled_job_recovered(
        job_id=job_id,
        application_id=app_id,
        org_id=org_id,
        stage="evaluating",
        lease_expires_at="2026-10-31T12:00:00Z",
    )

    log_job_retried(
        new_job_id=uuid4(),
        previous_job_id=job_id,
        application_id=app_id,
        goal_id=goal_id,
        org_id=org_id,
    )
