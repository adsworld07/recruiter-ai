"""Screening email delivery (T4, G-04).

This task is the final authorization gate. It sends only a communication whose
database state is APPROVED, with a recorded approver, for exactly the approved
question and recipient. Every other state returns without contacting the
provider. Queue-level job de-duplication is supplementary; the row lock and
status transitions below are the source of truth.

Delivery guarantee:
- Status is set to SENDING and committed *before* the provider call.
- Provider accepted          -> SENT (never sent again).
- Provider definitely did not -> FAILED (a recruiter may retry).
- Outcome unknown (timeout after the request was sent, 5xx, 409, worker crash)
  -> stays SENDING and is shown as "delivery unconfirmed". It is never retried
  automatically; a recruiter must confirm sent / not sent.
So there is at most one send per approval while provider responses are
definite; an ambiguous outcome stops and waits for a human.
"""

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.communication.screening_links import derive_screening_token, hash_screening_token
from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider
from recruiter_ai.domain.enums import CommunicationStatus
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.investigation import (
    Investigation,
    InvestigationCommunication,
    ScreeningQuestion,
    ScreeningSession,
)
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.infra.settings import get_settings

logger = logging.getLogger(__name__)


SENDING_STARTED_PREFIX = "Sending started at "
UNCONFIRMED_PREFIX = "Delivery unconfirmed"


def screening_email_job_id(communication_id: UUID | str) -> str:
    """Stable queue job id (supplementary duplicate suppression)."""
    return f"screening-email:{communication_id}"


def recipients_match(current: str | None, approved: str | None) -> bool:
    return bool(current and approved) and current.strip().lower() == approved.strip().lower()


async def send_screening_email(ctx: dict[str, Any], communication_id: UUID) -> None:
    session_factory = ctx["session_factory"]
    settings = get_settings()
    email_provider = ResendEmailProvider(settings)

    # Phase 1: authorize and claim (row lock), then commit SENDING.
    async with session_factory() as session:
        comm = (
            await session.execute(
                select(InvestigationCommunication)
                .where(InvestigationCommunication.id == communication_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if comm is None:
            logger.error("send_refused communication=%s reason=not_found", communication_id)
            return

        if comm.status != CommunicationStatus.APPROVED.value:
            # SENT/SENDING/FAILED/DECLINED/PENDING_APPROVAL/legacy PREPARED:
            # never contact the provider from here.
            logger.warning(
                "send_refused communication=%s reason=status_%s", communication_id, comm.status
            )
            return

        if not (comm.approved_by_user_id and comm.approved_at and comm.approved_question_id and comm.approved_recipient_email):
            logger.error("send_refused communication=%s reason=no_recorded_approval", communication_id)
            return

        inv = await session.get(Investigation, comm.investigation_id)
        app = await session.get(CandidateApplication, inv.application_id) if inv else None
        cand = await session.get(Candidate, app.candidate_id) if app else None
        question = await session.get(ScreeningQuestion, comm.approved_question_id)
        q_session = (
            await session.get(ScreeningSession, question.screening_session_id) if question else None
        )

        refusal: str | None = None
        if inv is None or app is None or cand is None:
            refusal = "The investigation or candidate no longer exists."
        elif question is None or q_session is None or q_session.investigation_id != inv.id:
            refusal = "The approved question no longer matches this screening."
        elif not recipients_match(cand.email, comm.approved_recipient_email):
            refusal = (
                "The candidate's email changed after approval, so this approval no longer applies. "
                "This message cannot be sent; decline it."
            )
        if refusal:
            comm.status = CommunicationStatus.FAILED.value
            comm.error_detail = refusal
            await session.commit()
            logger.warning("send_refused communication=%s reason=binding_mismatch", communication_id)
            return

        from recruiter_ai.domain.models.hiring import HiringGoal

        goal = await session.get(HiringGoal, inv.hiring_goal_id)
        # G-30: the link is derived here and only its hash is stored. Rows
        # created before hashing held a random token that was never sent;
        # re-binding the hash now is safe because nothing has gone out yet.
        token = derive_screening_token(comm.id)
        comm.secure_token_hash = hash_screening_token(token)
        from recruiter_ai.communication.email import sender_name
        from recruiter_ai.domain.clients import client_words
        from recruiter_ai.domain.models.organization import Organization
        from recruiter_ai.domain.models.user import User
        from recruiter_ai.sourcing.invitations import came_to_us

        org = await session.get(Organization, inv.organization_id)
        approver = await session.get(User, comm.approved_by_user_id)
        send_args = {
            # D27: the company's name on the From line; replies reach the approver.
            "from_name": sender_name(org.name if org else None),
            "reply_to": approver.email if approver else None,
            "organization": org.name if org else None,
            "company": client_words(goal),
            "applied": came_to_us(await session.get(CandidateApplication, inv.application_id)),
            "to_email": comm.approved_recipient_email,
            "candidate_name": cand.name,
            "role_title": (goal.title if goal else None) or "open",
            "token": token,
            "idempotency_key": comm.idempotency_key,
        }
        timeline_ref = (inv.organization_id, inv.application_id, inv.twin_run_id)
        comm.status = CommunicationStatus.SENDING.value
        # Marks the in-flight window; a recruiter can only confirm the outcome
        # once this attempt has ended or clearly stalled.
        comm.error_detail = f"{SENDING_STARTED_PREFIX}{datetime.now(UTC).isoformat()}"
        await session.commit()

    # Phase 2: one provider call, outside the row lock.
    outcome_status: str
    detail: str | None = None
    sent_id: str | None = None
    try:
        sent_id = await email_provider.send_screening_email(**send_args)
        outcome_status = CommunicationStatus.SENT.value
    except EmailNotSent as exc:
        outcome_status = CommunicationStatus.FAILED.value
        detail = str(exc)
    except EmailDeliveryUncertain as exc:
        outcome_status = CommunicationStatus.SENDING.value
        detail = f"{UNCONFIRMED_PREFIX}: {exc}. Confirm with the candidate before resending."
    except Exception as exc:  # unknown failure mode: treat as uncertain
        logger.exception("send_unexpected_error communication=%s", communication_id)
        outcome_status = CommunicationStatus.SENDING.value
        detail = f"{UNCONFIRMED_PREFIX}: unexpected error ({type(exc).__name__})."

    # Phase 3: record the outcome. If this never runs (worker crash), the row
    # stays SENDING, which is the "delivery unconfirmed" state.
    async with session_factory() as session:
        comm = (
            await session.execute(
                select(InvestigationCommunication)
                .where(InvestigationCommunication.id == communication_id)
                .with_for_update()
            )
        ).scalar_one()
        if outcome_status == CommunicationStatus.SENDING.value and comm.status != CommunicationStatus.SENDING.value:
            # A recruiter already resolved this attempt; an uncertain result adds nothing.
            logger.warning("send_outcome_uncertain_after_manual_resolution communication=%s", communication_id)
            await session.commit()
            return
        if comm.status not in (CommunicationStatus.SENDING.value, outcome_status):
            # A definite provider result overrides an earlier manual confirmation.
            logger.warning(
                "send_outcome_overrides_manual_resolution communication=%s manual=%s provider=%s",
                communication_id, comm.status, outcome_status,
            )
        comm.status = outcome_status
        comm.error_detail = detail
        org_id, app_id, run_id = timeline_ref
        if outcome_status == CommunicationStatus.SENT.value:
            comm.sent_at = datetime.now(UTC)
            comm.provider_message_id = sent_id if isinstance(sent_id, str) else None
            sent_app = await session.get(CandidateApplication, app_id)
            if sent_app is not None:
                sent_app.waiting_for = "screening_response"
            session.add(TimelineEvent(
                organization_id=org_id,
                application_id=app_id,
                twin_run_id=run_id,
                title="Screening Question Sent",
                why="The approved screening email was accepted by the email provider.",
                sort_key=150,
                actor="system",
            ))
        elif outcome_status == CommunicationStatus.FAILED.value:
            session.add(TimelineEvent(
                organization_id=org_id,
                application_id=app_id,
                twin_run_id=run_id,
                title="Screening Email Not Sent",
                why="The email provider did not send the approved email. A recruiter can retry.",
                sort_key=150,
                actor="system",
            ))
        else:
            session.add(TimelineEvent(
                organization_id=org_id,
                application_id=app_id,
                twin_run_id=run_id,
                title="Screening Email Delivery Unconfirmed",
                why="It is not known whether the email was sent. A recruiter must confirm before any resend.",
                sort_key=150,
                actor="system",
            ))
        await session.commit()
    logger.info("send_finished communication=%s status=%s", communication_id, outcome_status)
