from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from recruiter_ai.domain.job_policy import MAX_JOB_ATTEMPTS
from recruiter_ai.domain.enums import (
    InvestigationStatus,
    ProcessingJobStage,
    ProcessingJobStatus,
    ScreeningSessionStatus,
    WaitingFor,
)

if TYPE_CHECKING:
    from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
    from recruiter_ai.domain.models.evidence import Decision
    from recruiter_ai.domain.models.investigation import Investigation, ScreeningSession


@dataclass(frozen=True)
class WorkflowStageInfo:
    stage: str
    stage_label: str
    shortlisting_status: str
    shortlisting_label: str
    investigation_status: str | None


def determine_application_workflow_stage(
    app: CandidateApplication,
    has_open_attention: bool = False,
    latest_job: CandidateProcessingJob | None = None,
    latest_inv: Investigation | None = None,
    latest_screening: ScreeningSession | None = None,
    latest_decision: Decision | None = None,
) -> WorkflowStageInfo:
    """Authoritative mapping of persisted application state to workflow stage and shortlisting status.

    Precedence order:
    1. Processing Issue: Failed job or retries exceeded.
    2. Needs Review: Open attention items or waiting for recruiter action.
    3. Processing Evidence: Candidate screening answer submitted and under evaluation.
    4. Awaiting Candidate: Screening question active and waiting for candidate answer.
    5. Ready for Shortlisting: Investigation completed, shortlisting synthesis queued.
    6. Evaluating Candidate: Shortlisting synthesis actively running.
    7. Investigating: Autonomous investigation planning or question preparation in progress.
    8. Awaiting Investigation: Candidate newly added or queued for initial parsing/verification.
    9. Shortlisting Decision Completed: Persisted decision with completed evaluation.
    """
    # 0. D32: added by the recruiter and not yet applied. Nothing has been
    # read or judged, so there is no lane, no judgment and nothing "processing".
    if app.stage == "sourced":
        return WorkflowStageInfo(
            stage="sourced",
            stage_label="Not yet applied",
            shortlisting_status="not_applied",
            shortlisting_label="Not yet applied",
            investigation_status=None,
        )

    # 1. Candidate processing failed and needs recovery
    if latest_job and (
        latest_job.status == ProcessingJobStatus.FAILED.value
        or (latest_job.status == ProcessingJobStatus.RETRY_WAIT.value and latest_job.attempts >= MAX_JOB_ATTEMPTS)
    ):
        inv_status = latest_inv.status if latest_inv else None
        return WorkflowStageInfo(
            stage="processing_issue",
            stage_label="Processing Issue",
            shortlisting_status="processing_issue",
            shortlisting_label="Processing Issue",
            investigation_status=inv_status or "failed",
        )

    # 1b. G-05: the recruiter has the final say. A current recruiter decision
    # outranks every Twin process state below it, including open items (a
    # pending screening approval stays in the attention list until approved
    # or declined).
    from recruiter_ai.domain.recruiter_decisions import standing_action

    action = standing_action(latest_decision)
    if action is not None:
        inv_status = latest_inv.status if latest_inv else None
        stage, label, status, status_label = {
            "advance": ("shortlisted", "Shortlisted by You", "shortlisted", "Shortlisted"),
            "hold": ("on_hold", "On Hold", "on_hold", "On Hold"),
            "reject": ("not_progressing", "Not Progressing", "not_shortlisted", "Not Progressing"),
            "offer_made": ("offer_made", "Offer made", "shortlisted", "Offer made"),
            "offer_accepted": ("offer_accepted", "Offer accepted", "shortlisted", "Offer accepted"),
            "offer_declined": ("offer_declined", "Offer declined", "not_shortlisted", "Offer declined"),
            "withdrew": ("withdrew", "Withdrew", "not_shortlisted", "Withdrew"),
            "hired": ("hired", "Hired", "shortlisted", "Hired"),
        }.get(action, ("shortlisted", "Decided", "shortlisted", "Decided"))
        return WorkflowStageInfo(
            stage=stage,
            stage_label=label,
            shortlisting_status=status,
            shortlisting_label=status_label,
            investigation_status=inv_status,
        )

    # 2. Candidate requires recruiter attention
    if has_open_attention or app.waiting_for == WaitingFor.RECRUITER.value:
        inv_status = latest_inv.status if latest_inv else None
        return WorkflowStageInfo(
            stage="needs_review",
            stage_label="Needs Review",
            shortlisting_status="needs_review",
            shortlisting_label="Needs Review",
            investigation_status=inv_status,
        )

    # 3. Candidate has submitted an answer and processing is underway
    if (latest_screening and latest_screening.status == ScreeningSessionStatus.ACTIVE.value) or (
        latest_job
        and latest_job.current_stage == ProcessingJobStage.EVALUATING_RESPONSE.value
        and latest_job.status in (ProcessingJobStatus.RUNNING.value, ProcessingJobStatus.QUEUED.value)
    ):
        return WorkflowStageInfo(
            stage="processing_evidence",
            stage_label="Processing Evidence",
            shortlisting_status="evaluating",
            shortlisting_label="Evaluating",
            investigation_status="executing",
        )

    # 4. Candidate screening is awaiting a response
    if (
        app.waiting_for == WaitingFor.SCREENING_RESPONSE.value
        or (latest_screening and latest_screening.status == ScreeningSessionStatus.WAITING.value)
        or (latest_inv and latest_inv.status == InvestigationStatus.WAITING.value)
        or (
            latest_job
            and latest_job.status == ProcessingJobStatus.WAITING.value
            and latest_job.current_stage == ProcessingJobStage.INVESTIGATION_PLANNING.value
        )
    ):
        return WorkflowStageInfo(
            stage="awaiting_candidate",
            stage_label="Awaiting Candidate",
            shortlisting_status="not_evaluated",
            shortlisting_label="Not Yet Evaluated",
            investigation_status="waiting",
        )

    # 5. Investigation completed, shortlisting evaluation pending
    if (
        latest_inv
        and latest_inv.status == InvestigationStatus.COMPLETED.value
        and latest_job
        and latest_job.current_stage == ProcessingJobStage.JUDGING.value
        and latest_job.status == ProcessingJobStatus.QUEUED.value
    ):
        return WorkflowStageInfo(
            stage="ready_for_shortlisting",
            stage_label="Ready for Shortlisting",
            shortlisting_status="not_evaluated",
            shortlisting_label="Not Yet Evaluated",
            investigation_status="completed",
        )

    # 6. Shortlisting evaluation is running
    if (
        latest_job
        and latest_job.status == ProcessingJobStatus.RUNNING.value
        and latest_job.current_stage == ProcessingJobStage.JUDGING.value
    ):
        inv_status = latest_inv.status if latest_inv else "not_started"
        return WorkflowStageInfo(
            stage="evaluating",
            stage_label="Evaluating Candidate",
            shortlisting_status="evaluating",
            shortlisting_label="Evaluating",
            investigation_status=inv_status,
        )

    # 7. Investigation is running
    if (
        latest_job
        and latest_job.status == ProcessingJobStatus.RUNNING.value
        and latest_job.current_stage
        in (
            ProcessingJobStage.INVESTIGATION_PLANNING.value,
            ProcessingJobStage.SCREENING_PLANNING.value,
        )
    ) or (latest_inv and latest_inv.status in (InvestigationStatus.EXECUTING.value, InvestigationStatus.PLANNED.value)):
        return WorkflowStageInfo(
            stage="investigating",
            stage_label="Investigating",
            shortlisting_status="not_evaluated",
            shortlisting_label="Not Yet Evaluated",
            investigation_status="executing",
        )

    # 8. Candidate added, investigation not started
    if latest_job and latest_job.status in (ProcessingJobStatus.QUEUED.value, ProcessingJobStatus.RUNNING.value) and latest_job.current_stage in (
        ProcessingJobStage.RECEIVED.value,
        ProcessingJobStage.PARSING.value,
        ProcessingJobStage.PARSED.value,
        ProcessingJobStage.UNDERSTANDING.value,
        ProcessingJobStage.UNDERSTOOD.value,
        ProcessingJobStage.VERIFYING.value,
        ProcessingJobStage.VERIFIED.value,
    ):
        return WorkflowStageInfo(
            stage="awaiting_investigation",
            stage_label="Awaiting Investigation",
            shortlisting_status="not_evaluated",
            shortlisting_label="Not Yet Evaluated",
            investigation_status="not_started",
        )

    # 9. Shortlisting decision completed
    decision_lane = (latest_decision.lane if latest_decision else None) or app.current_lane
    # Reading the resume is not asking a question: nobody was asked unless there is an investigation.
    inv_status = latest_inv.status if latest_inv else "not_started"

    is_job_complete = bool(latest_job and latest_job.status == ProcessingJobStatus.COMPLETED.value)
    has_decision = bool(latest_decision or app.current_decision_id)
    is_idle = app.waiting_for == WaitingFor.NONE.value and (not latest_job or latest_job.status != ProcessingJobStatus.RUNNING.value)

    if (is_job_complete or has_decision) and is_idle:
        if decision_lane == "1":
            # The Twin recommends; only the recruiter shortlists ("Shortlisted
            # by You"). The label must not read as a decision already made.
            return WorkflowStageInfo(
                stage="shortlisted",
                stage_label="Ready for you",
                shortlisting_status="shortlisted",
                shortlisting_label="Recommended by the assistant",
                investigation_status=inv_status,
            )
        elif decision_lane == "4":
            return WorkflowStageInfo(
                stage="needs_review",
                stage_label="Needs Review",
                shortlisting_status="needs_review",
                shortlisting_label="Needs Review",
                investigation_status=inv_status,
            )
        elif decision_lane in ("3", "5"):
            return WorkflowStageInfo(
                stage="not_shortlisted",
                stage_label="Not Shortlisted",
                shortlisting_status="not_shortlisted",
                shortlisting_label="Not Shortlisted",
                investigation_status=inv_status,
            )

    # 10. Fallback: un-laned or awaiting investigation
    if decision_lane == "2":
        return WorkflowStageInfo(
            stage="awaiting_investigation",
            stage_label="Awaiting Investigation",
            shortlisting_status="not_evaluated",
            shortlisting_label="Not Yet Evaluated",
            investigation_status=inv_status or "not_started",
        )

    return WorkflowStageInfo(
        stage="awaiting_investigation",
        stage_label="Awaiting Investigation",
        shortlisting_status="not_evaluated",
        shortlisting_label="Not Yet Evaluated",
        investigation_status=inv_status or "not_started",
    )
