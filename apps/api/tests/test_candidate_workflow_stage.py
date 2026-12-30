import pytest
from uuid import uuid4
from recruiter_ai.domain.enums import (
    InvestigationStatus,
    ProcessingJobStage,
    ProcessingJobStatus,
    ScreeningSessionStatus,
    WaitingFor,
)
from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.investigation import Investigation, ScreeningSession
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.workflow_stage import determine_application_workflow_stage


def make_app(
    waiting_for=WaitingFor.NONE.value,
    current_lane=None,
    eligibility_status="pending",
    current_decision_id=None,
):
    return CandidateApplication(
        id=uuid4(),
        organization_id=uuid4(),
        candidate_id=uuid4(),
        hiring_goal_id=uuid4(),
        source="manual",
        stage="applied",
        eligibility_status=eligibility_status,
        current_decision_id=current_decision_id,
        current_lane=current_lane,
        waiting_for=waiting_for,
    )


def test_1_newly_added_candidate_displays_awaiting_investigation():
    app = make_app(waiting_for=WaitingFor.NONE.value)
    job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        resume_artifact_id=uuid4(),
        status=ProcessingJobStatus.QUEUED.value,
        current_stage=ProcessingJobStage.RECEIVED.value,
    )
    info = determine_application_workflow_stage(app=app, latest_job=job)
    assert info.stage == "awaiting_investigation"
    assert info.stage_label == "Awaiting Investigation"
    assert info.shortlisting_status == "not_evaluated"


def test_2_candidate_undergoing_investigation_displays_investigating():
    app = make_app(waiting_for=WaitingFor.NONE.value, current_lane="2")
    job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        resume_artifact_id=uuid4(),
        status=ProcessingJobStatus.RUNNING.value,
        current_stage=ProcessingJobStage.INVESTIGATION_PLANNING.value,
    )
    info = determine_application_workflow_stage(app=app, latest_job=job)
    assert info.stage == "investigating"
    assert info.stage_label == "Investigating"
    assert info.shortlisting_status == "not_evaluated"


def test_3_candidate_awaiting_screening_response_is_not_shortlisted():
    app = make_app(waiting_for=WaitingFor.SCREENING_RESPONSE.value, current_lane="2")
    inv = Investigation(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        status=InvestigationStatus.WAITING.value,
    )
    screening = ScreeningSession(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        status=ScreeningSessionStatus.WAITING.value,
    )
    info = determine_application_workflow_stage(
        app=app,
        latest_inv=inv,
        latest_screening=screening,
    )
    assert info.stage == "awaiting_candidate"
    assert info.stage_label == "Awaiting Candidate"
    assert info.shortlisting_status == "not_evaluated"
    assert info.shortlisting_status != "shortlisted"


def test_4_completed_investigation_with_pending_shortlisting_displays_ready_or_evaluating():
    app = make_app(waiting_for=WaitingFor.NONE.value, current_lane="2")
    inv = Investigation(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        status=InvestigationStatus.COMPLETED.value,
    )
    # Case 4a: Queued for judging
    job_queued = CandidateProcessingJob(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        resume_artifact_id=uuid4(),
        status=ProcessingJobStatus.QUEUED.value,
        current_stage=ProcessingJobStage.JUDGING.value,
    )
    info_ready = determine_application_workflow_stage(
        app=app, latest_job=job_queued, latest_inv=inv
    )
    assert info_ready.stage == "ready_for_shortlisting"
    assert info_ready.stage_label == "Ready for Shortlisting"
    assert info_ready.shortlisting_status == "not_evaluated"
    assert info_ready.investigation_status == "completed"

    # Case 4b: Actively running shortlisting evaluation
    job_running = CandidateProcessingJob(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        resume_artifact_id=uuid4(),
        status=ProcessingJobStatus.RUNNING.value,
        current_stage=ProcessingJobStage.JUDGING.value,
    )
    info_eval = determine_application_workflow_stage(
        app=app, latest_job=job_running, latest_inv=inv
    )
    assert info_eval.stage == "evaluating"
    assert info_eval.stage_label == "Evaluating Candidate"
    assert info_eval.shortlisting_status == "evaluating"


def test_5_and_6_successful_shortlisting_decision_updates_to_shortlisted():
    decision_id = uuid4()
    app = make_app(
        waiting_for=WaitingFor.NONE.value,
        current_lane="1",
        eligibility_status="eligible",
        current_decision_id=decision_id,
    )
    decision = Decision(
        id=decision_id,
        organization_id=app.organization_id,
        application_id=app.id,
        hiring_goal_id=app.hiring_goal_id,
        decision_type="promising",
        lane="1",
        eligibility_status="eligible",
    )
    job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        resume_artifact_id=uuid4(),
        status=ProcessingJobStatus.COMPLETED.value,
        current_stage=ProcessingJobStage.COMPLETED.value,
    )
    inv = Investigation(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        status=InvestigationStatus.COMPLETED.value,
    )
    info = determine_application_workflow_stage(
        app=app,
        latest_job=job,
        latest_inv=inv,
        latest_decision=decision,
    )
    assert info.stage == "shortlisted"
    assert info.stage_label == "Ready for you"
    assert info.shortlisting_status == "shortlisted"
    assert info.shortlisting_label == "Recommended by the assistant"
    assert info.investigation_status == "completed"


def test_7_candidate_not_shortlisted_never_receives_shortlisted_tag():
    # Lane 3: Ineligible / Not a match
    app_lane3 = make_app(
        waiting_for=WaitingFor.NONE.value,
        current_lane="3",
        eligibility_status="ineligible",
        current_decision_id=uuid4(),
    )
    job_done = CandidateProcessingJob(
        id=uuid4(),
        organization_id=app_lane3.organization_id,
        hiring_goal_id=app_lane3.hiring_goal_id,
        application_id=app_lane3.id,
        resume_artifact_id=uuid4(),
        status=ProcessingJobStatus.COMPLETED.value,
        current_stage=ProcessingJobStage.COMPLETED.value,
    )
    info3 = determine_application_workflow_stage(app=app_lane3, latest_job=job_done)
    assert info3.stage == "not_shortlisted"
    assert info3.stage_label == "Not Shortlisted"
    assert info3.shortlisting_status == "not_shortlisted"
    assert info3.shortlisting_status != "shortlisted"

    # Lane 5: Concluded screening with ambiguity / Hold
    app_lane5 = make_app(
        waiting_for=WaitingFor.NONE.value,
        current_lane="5",
        eligibility_status="pending",
        current_decision_id=uuid4(),
    )
    info5 = determine_application_workflow_stage(app=app_lane5, latest_job=job_done)
    assert info5.stage == "not_shortlisted"
    assert info5.stage_label == "Not Shortlisted"
    assert info5.shortlisting_status == "not_shortlisted"
    assert info5.shortlisting_status != "shortlisted"


def test_8_candidate_requiring_recruiter_attention_displays_needs_review():
    # Via open attention
    app = make_app(waiting_for=WaitingFor.NONE.value, current_lane="1")
    info_att = determine_application_workflow_stage(app=app, has_open_attention=True)
    assert info_att.stage == "needs_review"
    assert info_att.stage_label == "Needs Review"
    assert info_att.shortlisting_status == "needs_review"

    # Via waiting_for == recruiter
    app_rec = make_app(waiting_for=WaitingFor.RECRUITER.value, current_lane="2")
    info_rec = determine_application_workflow_stage(app=app_rec, has_open_attention=False)
    assert info_rec.stage == "needs_review"
    assert info_rec.stage_label == "Needs Review"

    # Via Lane 4 completed decision
    app_lane4 = make_app(
        waiting_for=WaitingFor.NONE.value,
        current_lane="4",
        current_decision_id=uuid4(),
    )
    job_done = CandidateProcessingJob(
        id=uuid4(),
        organization_id=app_lane4.organization_id,
        hiring_goal_id=app_lane4.hiring_goal_id,
        application_id=app_lane4.id,
        resume_artifact_id=uuid4(),
        status=ProcessingJobStatus.COMPLETED.value,
        current_stage=ProcessingJobStage.COMPLETED.value,
    )
    info_lane4 = determine_application_workflow_stage(app=app_lane4, latest_job=job_done)
    assert info_lane4.stage == "needs_review"
    assert info_lane4.stage_label == "Needs Review"
    assert info_lane4.shortlisting_status == "needs_review"


def test_9_failed_job_displays_processing_issue_and_does_not_appear_complete():
    app = make_app(waiting_for=WaitingFor.NONE.value, current_lane="1")
    job_failed = CandidateProcessingJob(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        resume_artifact_id=uuid4(),
        status=ProcessingJobStatus.FAILED.value,
        current_stage=ProcessingJobStage.JUDGING.value,
    )
    info_failed = determine_application_workflow_stage(app=app, latest_job=job_failed)
    assert info_failed.stage == "processing_issue"
    assert info_failed.stage_label == "Processing Issue"
    assert info_failed.shortlisting_status == "processing_issue"
    assert info_failed.stage != "shortlisted"


def test_processing_evidence_when_response_under_evaluation():
    app = make_app(waiting_for=WaitingFor.NONE.value, current_lane="2")
    screening_active = ScreeningSession(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        status=ScreeningSessionStatus.ACTIVE.value,
    )
    job_eval = CandidateProcessingJob(
        id=uuid4(),
        organization_id=app.organization_id,
        hiring_goal_id=app.hiring_goal_id,
        application_id=app.id,
        resume_artifact_id=uuid4(),
        status=ProcessingJobStatus.RUNNING.value,
        current_stage=ProcessingJobStage.EVALUATING_RESPONSE.value,
    )
    info = determine_application_workflow_stage(
        app=app, latest_job=job_eval, latest_screening=screening_active
    )
    assert info.stage == "processing_evidence"
    assert info.stage_label == "Processing Evidence"
    assert info.shortlisting_status == "evaluating"
