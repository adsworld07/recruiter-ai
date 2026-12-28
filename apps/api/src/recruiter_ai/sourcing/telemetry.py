"""Operational observability and structured telemetry for external sourcing.

Emits structured events for sourcing runs, candidate imports, deduplication,
evaluation job lifecycles, and failure recovery.

Guarantees:
- Never logs access tokens, refresh tokens, passwords, or Authorization headers.
- Never logs raw resume text, candidate emails, or candidate phone numbers.
- Emits tenant-scoped correlation identifiers for operator tracing.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import structlog

logger = structlog.get_logger("recruiter_ai.sourcing.telemetry")


def _str_id(val: UUID | str | None) -> str | None:
    return str(val) if val is not None else None


def log_sourcing_run_created(
    *,
    run_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    user_id: UUID | str,
    sources: list[str],
    target_count: int,
) -> None:
    logger.info(
        "sourcing_run.created",
        sourcing_run_id=_str_id(run_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        created_by=_str_id(user_id),
        sources=sources,
        target_count=target_count,
    )


def log_sourcing_run_status(
    *,
    run_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    old_status: str,
    new_status: str,
    reason: str | None = None,
) -> None:
    logger.info(
        "sourcing_run.status_changed",
        sourcing_run_id=_str_id(run_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        old_status=old_status,
        new_status=new_status,
        reason=reason,
    )


def log_import_attempt(
    *,
    run_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    source_platform: str,
    has_resume: bool,
    has_idempotency_key: bool,
) -> None:
    logger.info(
        "candidate_import.attempted",
        sourcing_run_id=_str_id(run_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        source_platform=source_platform,
        has_resume=has_resume,
        has_idempotency_key=has_idempotency_key,
    )


def log_import_success(
    *,
    run_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    candidate_id: UUID | str,
    application_id: UUID | str,
    import_id: UUID | str,
    status: str,
    job_id: UUID | str | None = None,
    is_existing_candidate: bool = False,
    is_duplicate_resume: bool = False,
) -> None:
    logger.info(
        "candidate_import.succeeded",
        sourcing_run_id=_str_id(run_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        candidate_id=_str_id(candidate_id),
        application_id=_str_id(application_id),
        import_id=_str_id(import_id),
        status=status,
        job_id=_str_id(job_id),
        is_existing_candidate=is_existing_candidate,
        is_duplicate_resume=is_duplicate_resume,
    )


def log_import_duplicate(
    *,
    run_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    candidate_id: UUID | str,
    application_id: UUID | str,
    is_existing_candidate: bool,
    is_duplicate_resume: bool,
    reason: str,
) -> None:
    logger.info(
        "candidate_import.duplicate",
        sourcing_run_id=_str_id(run_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        candidate_id=_str_id(candidate_id),
        application_id=_str_id(application_id),
        is_existing_candidate=is_existing_candidate,
        is_duplicate_resume=is_duplicate_resume,
        reason=reason,
    )


def log_import_idempotent_replay(
    *,
    run_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    application_id: UUID | str,
    idempotency_key: str,
) -> None:
    logger.info(
        "candidate_import.idempotent_replay",
        sourcing_run_id=_str_id(run_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        application_id=_str_id(application_id),
        idempotency_key=idempotency_key,
    )


def log_import_failed(
    *,
    run_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    source_platform: str,
    status_code: int,
    error_code: str,
    reason: str,
) -> None:
    logger.warning(
        "candidate_import.failed",
        sourcing_run_id=_str_id(run_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        source_platform=source_platform,
        status_code=status_code,
        error_code=error_code,
        reason=reason,
    )


def log_job_enqueued(
    *,
    job_id: UUID | str,
    application_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    queue_name: str = "process_candidate",
) -> None:
    logger.info(
        "candidate_job.enqueued",
        job_id=_str_id(job_id),
        application_id=_str_id(application_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        queue_name=queue_name,
    )


def log_job_started(
    *,
    job_id: UUID | str,
    application_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    queue_delay_ms: float,
    attempt: int,
) -> None:
    logger.info(
        "candidate_job.started",
        job_id=_str_id(job_id),
        application_id=_str_id(application_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        queue_delay_ms=round(queue_delay_ms, 2),
        attempt=attempt,
    )


def log_job_stage(
    *,
    job_id: UUID | str,
    application_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    stage_from: str,
    stage_to: str,
    stage_duration_ms: float,
) -> None:
    logger.info(
        "candidate_job.stage_transition",
        job_id=_str_id(job_id),
        application_id=_str_id(application_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        stage_from=stage_from,
        stage_to=stage_to,
        stage_duration_ms=round(stage_duration_ms, 2),
    )


def log_job_completed(
    *,
    job_id: UUID | str,
    application_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    total_duration_ms: float,
    evidence_count: int,
    decision_type: str | None = None,
) -> None:
    logger.info(
        "candidate_job.completed",
        job_id=_str_id(job_id),
        application_id=_str_id(application_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        total_duration_ms=round(total_duration_ms, 2),
        evidence_count=evidence_count,
        decision_type=decision_type,
    )


def log_job_failed(
    *,
    job_id: UUID | str,
    application_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
    error_code: str,
    stage: str,
    duration_ms: float,
    retryable: bool,
) -> None:
    logger.error(
        "candidate_job.failed",
        job_id=_str_id(job_id),
        application_id=_str_id(application_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
        error_code=error_code,
        stage=stage,
        duration_ms=round(duration_ms, 2),
        retryable=retryable,
    )


def log_stalled_job_recovered(
    *,
    job_id: UUID | str,
    application_id: UUID | str,
    org_id: UUID | str,
    stage: str,
    lease_expires_at: str | None,
) -> None:
    logger.warning(
        "candidate_job.stalled_recovered",
        job_id=_str_id(job_id),
        application_id=_str_id(application_id),
        organization_id=_str_id(org_id),
        stage=stage,
        lease_expires_at=lease_expires_at,
    )


def log_job_retried(
    *,
    new_job_id: UUID | str,
    previous_job_id: UUID | str | None,
    application_id: UUID | str,
    goal_id: UUID | str,
    org_id: UUID | str,
) -> None:
    logger.info(
        "candidate_job.retried",
        job_id=_str_id(new_job_id),
        previous_job_id=_str_id(previous_job_id),
        application_id=_str_id(application_id),
        hiring_goal_id=_str_id(goal_id),
        organization_id=_str_id(org_id),
    )
