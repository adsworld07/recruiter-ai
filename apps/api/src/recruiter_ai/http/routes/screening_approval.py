"""Recruiter control over screening communications (T4, G-04).

No screening question reaches a candidate without a recorded recruiter
approval that names the exact question and recipient. Every state change
below locks the communication row and checks its current status, so
concurrent requests cannot both succeed. The send task re-checks the
approval before contacting the provider (final gate).
"""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from recruiter_ai.communication.email import screening_email, screening_email_text
from recruiter_ai.communication.layout import PRIVATE_LINK
from recruiter_ai.communication.tasks import (
    SENDING_STARTED_PREFIX,
    UNCONFIRMED_PREFIX,
    screening_email_job_id,
)
from recruiter_ai.domain.clients import client_words
from recruiter_ai.sourcing.invitations import came_to_us
from recruiter_ai.domain.enums import (
    AttentionStatus,
    CommunicationStatus,
    InvestigationStatus,
    ScreeningSessionStatus,
)
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.investigation import (
    Investigation,
    InvestigationCommunication,
    ScreeningQuestion,
    ScreeningSession,
)
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.repositories import NotFoundError
from recruiter_ai.http.deps import ArqDep, DbDep, PrincipalDep, RepoDep, VerifiedPrincipalDep
from recruiter_ai.infra.settings import get_settings

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/v1", tags=["screening-approval"])

# A SENDING attempt younger than this may still be in flight (ARQ job timeout
# is 300 s); the recruiter can confirm its outcome only after it.
IN_FLIGHT_WINDOW = timedelta(minutes=10)

APPROVABLE = {CommunicationStatus.PENDING_APPROVAL.value}
RETRYABLE = {CommunicationStatus.APPROVED.value, CommunicationStatus.FAILED.value}
DECLINABLE = {
    CommunicationStatus.PENDING_APPROVAL.value,
    CommunicationStatus.APPROVED.value,
    CommunicationStatus.FAILED.value,
}


class ScreeningCommunicationOut(BaseModel):
    communication_id: str
    investigation_id: str
    status: str
    # awaiting_approval | queued | approved_not_sent | sending | unconfirmed | sent | not_sent | declined | legacy
    delivery_state: str
    candidate_name: str | None
    recipient_email: str | None
    role_title: str | None
    question_id: str | None
    question: str | None
    # The email itself, word for word. The question is on the page its link opens.
    email_subject: str | None = None
    email_body: str | None = None
    # And as it is drawn, with the company at the top and our footer.
    email_html: str | None = None
    requirement_name: str | None
    reason: str | None
    error_detail: str | None
    approved_by_user_id: str | None
    approved_at: str | None
    approved_recipient_email: str | None
    declined_by_user_id: str | None
    declined_at: str | None
    sent_at: str | None


class ApproveIn(BaseModel):
    # What the recruiter was shown. Approval fails (409) if either changed.
    recipient_email: str
    question_id: UUID


class DeliveryConfirmationIn(BaseModel):
    outcome: Literal["sent", "not_sent"]


class ActionOut(BaseModel):
    communication_id: str
    status: str
    queued: bool | None = None
    message: str


def _sending_started_at(comm: InvestigationCommunication) -> datetime | None:
    detail = comm.error_detail or ""
    if detail.startswith(SENDING_STARTED_PREFIX):
        try:
            return datetime.fromisoformat(detail[len(SENDING_STARTED_PREFIX):])
        except ValueError:
            return None
    return None


UNSENT_TITLE = "Approved but not sent"
QUEUE_EVENT_TITLES = ("Screening Question Approved", "Screening Email Retry Requested")


def _delivery_state(
    comm: InvestigationCommunication,
    *,
    queue_failed: bool = False,
    last_queued_at: datetime | None = None,
) -> str:
    status = comm.status
    if status == CommunicationStatus.PENDING_APPROVAL.value:
        return "awaiting_approval"
    if status == CommunicationStatus.APPROVED.value:
        # Queued recently and not known to have failed -> the worker should pick
        # it up; no retry is offered. A failed or stale queue offers Retry.
        if (
            not queue_failed
            and last_queued_at is not None
            and datetime.now(UTC) - last_queued_at <= IN_FLIGHT_WINDOW
        ):
            return "queued"
        return "approved_not_sent"
    if status == CommunicationStatus.SENDING.value:
        if (comm.error_detail or "").startswith(UNCONFIRMED_PREFIX):
            return "unconfirmed"
        started = _sending_started_at(comm)
        if started is None or datetime.now(UTC) - started > IN_FLIGHT_WINDOW:
            return "unconfirmed"
        return "sending"
    if status == CommunicationStatus.SENT.value:
        return "sent"
    if status == CommunicationStatus.FAILED.value:
        from recruiter_ai.communication.bounces import is_bounced

        return "bounced" if is_bounced(comm.error_detail) else "not_sent"
    if status == CommunicationStatus.DECLINED.value:
        return "declined"
    return "legacy"


async def _first_question(db, investigation_id: UUID) -> ScreeningQuestion | None:
    session_obj = (
        await db.execute(select(ScreeningSession).where(ScreeningSession.investigation_id == investigation_id))
    ).scalars().first()
    if session_obj is None:
        return None
    return (
        await db.execute(
            select(ScreeningQuestion)
            .where(ScreeningQuestion.screening_session_id == session_obj.id)
            .order_by(ScreeningQuestion.question_index.asc())
        )
    ).scalars().first()


async def _locked(db, repo, application_id: UUID, communication_id: UUID) -> tuple[InvestigationCommunication, Investigation]:
    """Lock the communication row, scoped to the caller's organization."""
    row = (
        await db.execute(
            select(InvestigationCommunication, Investigation)
            .join(Investigation, Investigation.id == InvestigationCommunication.investigation_id)
            .where(
                InvestigationCommunication.id == communication_id,
                Investigation.application_id == application_id,
                Investigation.organization_id == repo.organization_id,
            )
            .with_for_update(of=InvestigationCommunication)
        )
    ).first()
    if row is None:
        raise NotFoundError("Screening communication not found")
    return row[0], row[1]


async def _close_attention(db, inv: Investigation, communication_id: UUID) -> None:
    items = (
        await db.execute(
            select(AttentionItem).where(
                AttentionItem.organization_id == inv.organization_id,
                AttentionItem.application_id == inv.application_id,
                AttentionItem.status == AttentionStatus.OPEN.value,
            )
        )
    ).scalars().all()
    for item in items:
        if (item.context or {}).get("communication_id") == str(communication_id):
            item.status = AttentionStatus.RESOLVED.value


async def _items_for(db, inv: Investigation, communication_id: UUID) -> list[AttentionItem]:
    items = (
        await db.execute(
            select(AttentionItem)
            .where(
                AttentionItem.organization_id == inv.organization_id,
                AttentionItem.application_id == inv.application_id,
            )
            .order_by(AttentionItem.created_at.desc())
        )
    ).scalars().all()
    return [i for i in items if (i.context or {}).get("communication_id") == str(communication_id)]


async def _mark_attention_unsent(db, inv: Investigation, communication_id: UUID) -> None:
    """Keep (or reopen) the recruiter item so an unqueued approval stays visible."""
    items = await _items_for(db, inv, communication_id)
    targets = [i for i in items if i.status == AttentionStatus.OPEN.value] or items[:1]
    for item in targets:
        context = dict(item.context or {})
        context["title"] = UNSENT_TITLE
        context["description"] = "The approved screening email could not be queued. Retry sending."
        item.context = context
        item.status = AttentionStatus.OPEN.value


def _timeline(inv: Investigation, title: str, why: str, data: dict[str, Any], *, actor: str) -> TimelineEvent:
    return TimelineEvent(
        organization_id=inv.organization_id,
        application_id=inv.application_id,
        twin_run_id=inv.twin_run_id,
        title=title,
        why=why,
        event_data=data,
        sort_key=140,
        actor=actor,
    )


async def _enqueue(arq_pool, communication_id: UUID, job_id: str) -> bool:
    """Queue the send. False if the queue is unavailable; the row stays APPROVED."""
    try:
        await arq_pool.enqueue_job("send_screening_email", communication_id, _job_id=job_id)
        return True
    except Exception:
        logger.exception("screening_email_enqueue_failed", communication_id=str(communication_id))
        return False


async def _after_enqueue(db, repo, application_id: UUID, communication_id: UUID, queued: bool) -> None:
    comm, inv = await _locked(db, repo, application_id, communication_id)
    if queued:
        await _close_attention(db, inv, communication_id)
    else:
        await _mark_attention_unsent(db, inv, communication_id)
    await db.commit()


@router.get("/applications/{application_id}/screening-communications")
async def list_screening_communications(application_id: UUID, db: DbDep, repo: RepoDep) -> list[ScreeningCommunicationOut]:
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")
    rows = (
        await db.execute(
            select(InvestigationCommunication, Investigation)
            .join(Investigation, Investigation.id == InvestigationCommunication.investigation_id)
            .where(
                Investigation.application_id == application_id,
                Investigation.organization_id == repo.organization_id,
            )
            .order_by(InvestigationCommunication.created_at.desc())
        )
    ).all()
    cand = await db.get(Candidate, app.candidate_id)
    org = await db.get(Organization, repo.organization_id)
    out: list[ScreeningCommunicationOut] = []
    for comm, inv in rows:
        queue_failed = False
        last_queued_at = None
        if comm.status == CommunicationStatus.APPROVED.value:
            queue_failed = any(
                i.status == AttentionStatus.OPEN.value and (i.context or {}).get("title") == UNSENT_TITLE
                for i in await _items_for(db, inv, comm.id)
            )
            last_queued_at = (
                await db.execute(
                    select(TimelineEvent.created_at)
                    .where(
                        TimelineEvent.organization_id == inv.organization_id,
                        TimelineEvent.application_id == inv.application_id,
                        TimelineEvent.title.in_(QUEUE_EVENT_TITLES),
                        TimelineEvent.event_data["communication_id"].astext == str(comm.id),
                    )
                    .order_by(TimelineEvent.created_at.desc())
                )
            ).scalars().first()
        goal = await db.get(HiringGoal, inv.hiring_goal_id)
        question = await _first_question(db, inv.id)
        requirement = await db.get(Requirement, inv.target_requirement_id) if inv.target_requirement_id else None
        who = (cand.name if cand else None, (goal.title if goal else None) or "open", org.name if org else None)
        about = {"link": PRIVATE_LINK, "company": client_words(goal), "applied": came_to_us(app)}
        subject, body = screening_email_text(*who, **about)
        email = screening_email(*who, app_url=get_settings().app_url, **about)
        out.append(ScreeningCommunicationOut(
            communication_id=str(comm.id),
            investigation_id=str(inv.id),
            status=comm.status,
            delivery_state=_delivery_state(comm, queue_failed=queue_failed, last_queued_at=last_queued_at),
            candidate_name=cand.name if cand else None,
            recipient_email=cand.email if cand else None,
            role_title=goal.title if goal else None,
            question_id=str(question.id) if question else None,
            question=question.question_text if question else None,
            email_subject=subject,
            email_body=body,
            email_html=email.html,
            requirement_name=requirement.name if requirement else None,
            reason=(question.reason if question and question.reason else inv.reason),
            error_detail=None if (comm.error_detail or "").startswith(SENDING_STARTED_PREFIX) else comm.error_detail,
            approved_by_user_id=str(comm.approved_by_user_id) if comm.approved_by_user_id else None,
            approved_at=comm.approved_at.isoformat() if comm.approved_at else None,
            approved_recipient_email=comm.approved_recipient_email,
            declined_by_user_id=str(comm.declined_by_user_id) if comm.declined_by_user_id else None,
            declined_at=comm.declined_at.isoformat() if comm.declined_at else None,
            sent_at=comm.sent_at.isoformat() if comm.sent_at else None,
        ))
    return out


@router.post("/applications/{application_id}/screening-communications/{communication_id}/approve")
async def approve_screening_communication(
    application_id: UUID,
    communication_id: UUID,
    payload: ApproveIn,
    db: DbDep,
    repo: RepoDep,
    principal: VerifiedPrincipalDep,
    arq_pool: ArqDep,
) -> ActionOut:
    comm, inv = await _locked(db, repo, application_id, communication_id)
    if comm.status not in APPROVABLE:
        raise HTTPException(status_code=409, detail=f"This communication cannot be approved (status: {comm.status}).")

    app = await repo.get_application(application_id)
    cand = await db.get(Candidate, app.candidate_id) if app else None
    current_email = (cand.email or "").strip() if cand else ""
    if not current_email:
        raise HTTPException(status_code=422, detail="The candidate has no email address.")
    question = await _first_question(db, inv.id)
    if question is None:
        raise HTTPException(status_code=409, detail="No screening question exists for this communication.")
    if current_email.lower() != payload.recipient_email.strip().lower() or question.id != payload.question_id:
        raise HTTPException(
            status_code=409,
            detail="The recipient or question changed since you viewed it. Review it again before approving.",
        )

    now = datetime.now(UTC)
    comm.status = CommunicationStatus.APPROVED.value
    comm.approved_by_user_id = principal.user_id
    comm.approved_at = now
    comm.approved_recipient_email = current_email
    comm.approved_question_id = question.id
    db.add(_timeline(
        inv,
        "Screening Question Approved",
        f"Approved by {principal.name or principal.email} for {current_email}.",
        {"approved_by_user_id": str(principal.user_id), "communication_id": str(comm.id)},
        actor="recruiter",
    ))
    # The approval is durable before anything is queued.
    await db.commit()

    queued = await _enqueue(arq_pool, comm.id, screening_email_job_id(comm.id))
    await _after_enqueue(db, repo, application_id, communication_id, queued)
    return ActionOut(
        communication_id=str(communication_id),
        status=CommunicationStatus.APPROVED.value,
        queued=queued,
        message="Approved and queued for sending." if queued else "Approved, but it could not be queued. Retry sending.",
    )


@router.post("/applications/{application_id}/screening-communications/{communication_id}/send")
async def retry_screening_communication(
    application_id: UUID,
    communication_id: UUID,
    db: DbDep,
    repo: RepoDep,
    principal: VerifiedPrincipalDep,
    arq_pool: ArqDep,
) -> ActionOut:
    """Re-queue an already-approved communication. Never approves or changes it."""
    comm, inv = await _locked(db, repo, application_id, communication_id)
    if _delivery_state(comm) == "bounced":
        raise HTTPException(status_code=409, detail=(
            f"This email bounced at {comm.approved_recipient_email or 'their address'}, so sending it again would "
            "bounce too. Check the address first."))
    if comm.status not in RETRYABLE:
        raise HTTPException(status_code=409, detail=f"This communication cannot be sent now (status: {comm.status}).")
    if not (comm.approved_by_user_id and comm.approved_at and comm.approved_question_id and comm.approved_recipient_email):
        raise HTTPException(status_code=409, detail="This communication has no recorded approval.")
    comm.status = CommunicationStatus.APPROVED.value
    db.add(_timeline(
        inv,
        "Screening Email Retry Requested",
        f"Retry requested by {principal.name or principal.email}.",
        {"requested_by_user_id": str(principal.user_id), "communication_id": str(comm.id)},
        actor="recruiter",
    ))
    await db.commit()
    # A fresh job id per retry; the database status is what prevents duplicates.
    queued = await _enqueue(arq_pool, comm.id, f"{screening_email_job_id(comm.id)}:retry:{uuid4().hex}")
    await _after_enqueue(db, repo, application_id, communication_id, queued)
    return ActionOut(
        communication_id=str(communication_id),
        status=CommunicationStatus.APPROVED.value,
        queued=queued,
        message="Queued for sending." if queued else "Could not be queued. Try again.",
    )


@router.post("/applications/{application_id}/screening-communications/{communication_id}/decline")
async def decline_screening_communication(
    application_id: UUID,
    communication_id: UUID,
    db: DbDep,
    repo: RepoDep,
    principal: PrincipalDep,
) -> ActionOut:
    comm, inv = await _locked(db, repo, application_id, communication_id)
    if comm.status not in DECLINABLE:
        raise HTTPException(status_code=409, detail=f"This communication cannot be declined (status: {comm.status}).")

    now = datetime.now(UTC)
    comm.status = CommunicationStatus.DECLINED.value
    comm.declined_by_user_id = principal.user_id
    comm.declined_at = now
    inv.status = InvestigationStatus.CANCELLED.value
    sessions = (
        await db.execute(select(ScreeningSession).where(ScreeningSession.investigation_id == inv.id))
    ).scalars().all()
    for session_obj in sessions:
        session_obj.status = ScreeningSessionStatus.CANCELLED.value
        session_obj.stopping_reason = "Not sent: the recruiter chose not to send it"
    await _close_attention(db, inv, communication_id)
    # Only this application returns to the recruiter; its processing job and
    # every other application are untouched.
    app = await repo.get_application(application_id)
    if app is not None:
        app.waiting_for = "recruiter"
    db.add(_timeline(
        inv,
        "Screening Question Not Used",
        f"{principal.name or principal.email} chose not to send it. The candidate was not contacted.",
        {"declined_by_user_id": str(principal.user_id), "communication_id": str(comm.id)},
        actor="recruiter",
    ))
    await db.commit()
    return ActionOut(
        communication_id=str(communication_id),
        status=CommunicationStatus.DECLINED.value,
        message="Not sent. The candidate will not be contacted about this question.",
    )


@router.post("/applications/{application_id}/screening-communications/{communication_id}/delivery-confirmation")
async def confirm_screening_delivery(
    application_id: UUID,
    communication_id: UUID,
    payload: DeliveryConfirmationIn,
    db: DbDep,
    repo: RepoDep,
    principal: PrincipalDep,
) -> ActionOut:
    """Recruiter resolves an unconfirmed delivery (never automatic)."""
    comm, inv = await _locked(db, repo, application_id, communication_id)
    if comm.status != CommunicationStatus.SENDING.value or _delivery_state(comm) != "unconfirmed":
        raise HTTPException(status_code=409, detail="Delivery can only be confirmed when it is unconfirmed.")
    if payload.outcome == "sent":
        comm.status = CommunicationStatus.SENT.value
        comm.sent_at = comm.sent_at or datetime.now(UTC)
        comm.error_detail = "Recruiter confirmed the email was delivered."
        app = await repo.get_application(application_id)
        if app is not None:
            app.waiting_for = "screening_response"
    else:
        comm.status = CommunicationStatus.FAILED.value
        comm.error_detail = "Recruiter confirmed the email was not delivered."
    db.add(_timeline(
        inv,
        "Screening Email Delivery Confirmed",
        f"{principal.name or principal.email} confirmed: {'sent' if payload.outcome == 'sent' else 'not sent'}.",
        {"confirmed_by_user_id": str(principal.user_id), "outcome": payload.outcome, "communication_id": str(comm.id)},
        actor="recruiter",
    ))
    await db.commit()
    return ActionOut(
        communication_id=str(communication_id),
        status=comm.status,
        message="Recorded.",
    )
