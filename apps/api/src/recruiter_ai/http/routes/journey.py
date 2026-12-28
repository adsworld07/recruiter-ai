"""The candidate journey after shortlisting (D26): candidate messages,
interviews, interview feedback and notes.

Every route is authenticated and scoped to the caller's organization, except
the candidate's interview link (`/v1/i/{token}`), which works only for an
invitation a recruiter approved and that was released to the provider.

Nothing here contacts a candidate on its own. A message goes out only after
`POST /v1/messages/approve` names its exact recipient and content hash; the
send task re-checks both (communication/message_tasks.py).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy import text as sql_text

from recruiter_ai.calendar import service as calendar_service
from recruiter_ai.calendar.availability import busy_overlaps
from recruiter_ai.calendar.providers import CalendarAuthError, CalendarError
from recruiter_ai.calendar.sync import provider_label
from recruiter_ai.communication.message_tasks import SEND_TASK, message_job_id
from recruiter_ai.communication.layout import preview_line
from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain import interview_closing as closing
from recruiter_ai.domain import interviews as iv
from recruiter_ai.domain.clients import client_words
from recruiter_ai.domain.duplicates import other_entries, why_not_tell
from recruiter_ai.domain.enums import AttentionStatus
from recruiter_ai.domain.interview_feedback import RECOMMENDATIONS, consolidate
from recruiter_ai.domain.interview_people import Person, interviewers, join_names, panels, people_on
from recruiter_ai.domain.interview_plan import MAX_STEPS, PlanStepIn, clean_steps, find_step, suggest
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import CandidateMessage, Interview, InterviewBrief, InterviewFeedback, InterviewNote, InterviewPanelist
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.models.user import Membership, User
from recruiter_ai.domain.next_step import UNDECIDED
from recruiter_ai.domain.recruiter_decisions import standing_action
from recruiter_ai.domain.repositories import DomainError, NotFoundError, TenantRepository
from recruiter_ai.domain.role_closing import CLOSED, role_closed_still_holds
from recruiter_ai.domain.role_editing import current_with_aliases, resume_states
from recruiter_ai.http.deps import ArqDep, DbDep, PrincipalDep, RepoDep, VerifiedPrincipalDep
from recruiter_ai.infra import ratelimit
from recruiter_ai.infra.settings import get_settings
from recruiter_ai.sourcing.invitations import came_to_us

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/v1", tags=["candidate-journey"])
public_router = APIRouter(prefix="/v1", tags=["candidate-journey-public"])

MAX_TRANSCRIPT_BYTES = 1_000_000
TRANSCRIPT_EXTENSIONS = (".txt", ".vtt", ".srt", ".md")


def _label(principal) -> str:
    return principal.name or principal.email


def _now() -> datetime:
    return datetime.now(UTC)


def _event(app: CandidateApplication, title: str, why: str, data: dict[str, Any], *, actor: str) -> TimelineEvent:
    now = _now()
    return TimelineEvent(
        organization_id=app.organization_id,
        application_id=app.id,
        twin_run_id=None,
        title=title,
        why=why,
        event_data=data,
        sort_key=int(now.timestamp()),
        actor=actor,
    )


async def _app(repo: TenantRepository, application_id: UUID) -> CandidateApplication:
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")
    return app


async def _context(db, app: CandidateApplication) -> tuple[Candidate, HiringGoal, Organization]:
    cand = await db.get(Candidate, app.candidate_id)
    goal = await db.get(HiringGoal, app.hiring_goal_id)
    org = await db.get(Organization, app.organization_id)
    return cand, goal, org


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    return (v if v.tzinfo else v.replace(tzinfo=UTC)).isoformat()


# ================================================================ messages


class MessageOut(BaseModel):
    id: str
    application_id: str
    hiring_goal_id: str
    interview_id: str | None
    kind: str
    status: str
    delivery_state: str
    candidate_name: str | None
    recipient_email: str | None
    reply_to: str | None
    from_label: str | None = None
    subject: str
    body: str
    fixed_block: str
    content_hash: str
    approved_by: str | None
    approved_at: str | None
    sent_at: str | None
    error_detail: str | None
    created_at: str | None
    can_edit: bool
    can_approve: bool
    can_cancel: bool
    can_retry: bool
    can_confirm_delivery: bool
    send_at: str | None = None


async def _user_label(db, user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    user = await db.get(User, user_id)
    return (user.name or user.email) if user else None


async def _message_out(db, msg: CandidateMessage, candidate_name: str | None = None) -> MessageOut:
    if candidate_name is None:
        app = await db.get(CandidateApplication, msg.application_id)
        cand = await db.get(Candidate, app.candidate_id) if app else None
        candidate_name = cand.name if cand else None
    state = cm.delivery_state(msg)
    return MessageOut(
        id=str(msg.id),
        application_id=str(msg.application_id),
        hiring_goal_id=str(msg.hiring_goal_id),
        interview_id=str(msg.interview_id) if msg.interview_id else None,
        kind=msg.kind,
        status=msg.status,
        delivery_state=state,
        candidate_name=candidate_name,
        recipient_email=msg.recipient_email,
        reply_to=msg.reply_to,
        from_label=await _from_label(db, msg.organization_id),
        subject=msg.subject,
        body=msg.body,
        fixed_block=msg.fixed_block,
        content_hash=cm.content_hash(msg.subject, msg.body, msg.fixed_block),
        approved_by=await _user_label(db, msg.approved_by_user_id),
        approved_at=_iso(msg.approved_at),
        sent_at=_iso(msg.sent_at),
        error_detail=msg.error_detail,
        created_at=_iso(msg.created_at),
        can_edit=msg.status in cm.EDITABLE,
        can_approve=msg.status in cm.APPROVABLE and bool(msg.recipient_email),
        can_cancel=msg.status in cm.CANCELLABLE,
        can_retry=state in ("approved_not_sent", "not_sent") and msg.approved_content_hash is not None
        and msg.approved_content_hash == cm.content_hash(msg.subject, msg.body, msg.fixed_block),
        can_confirm_delivery=state == "unconfirmed",
        send_at=_iso(msg.send_at),
    )


async def _from_label(db, organization_id: UUID) -> str:
    """What the candidate sees on the From line (D27)."""
    from recruiter_ai.communication.email import format_from, sender_name
    from recruiter_ai.infra.settings import get_settings

    org = await db.get(Organization, organization_id)
    return format_from(sender_name(org.name if org else None), get_settings().from_email).replace('"', "")


async def _locked_message(db, repo: TenantRepository, message_id: UUID) -> CandidateMessage:
    msg = (
        await db.execute(
            select(CandidateMessage)
            .where(CandidateMessage.id == message_id, CandidateMessage.organization_id == repo.organization_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if msg is None:
        raise NotFoundError("Message not found")
    return msg


def _new_message(
    app: CandidateApplication, *, kind: str, cand: Candidate, subject: str, body: str, principal,
    interview_id: UUID | None = None, fixed_block: str = "",
) -> CandidateMessage:
    mid = uuid4()
    return CandidateMessage(
        id=mid,
        organization_id=app.organization_id,
        application_id=app.id,
        hiring_goal_id=app.hiring_goal_id,
        interview_id=interview_id,
        kind=kind,
        status=cm.MessageStatus.DRAFT.value,
        recipient_email=(cand.email or "").strip() or None,
        subject=subject,
        body=body,
        fixed_block=fixed_block,
        reply_to=principal.email,
        idempotency_key=f"candidate-message:{mid}",
        created_by_user_id=principal.user_id,
    )


async def _current_decision(db, app: CandidateApplication) -> Decision | None:
    return await db.get(Decision, app.current_decision_id) if app.current_decision_id else None


async def _live_message(db: DbDep, app: CandidateApplication, kind: cm.MessageKind) -> CandidateMessage | None:
    found: CandidateMessage | None = (await db.execute(select(CandidateMessage).where(
        CandidateMessage.application_id == app.id, CandidateMessage.organization_id == app.organization_id,
        CandidateMessage.kind == kind.value, CandidateMessage.status != cm.MessageStatus.CANCELLED.value))).scalar_one_or_none()
    return found


async def _draft_role_closed(db: DbDep, app: CandidateApplication, goal: HiringGoal, principal: PrincipalDep) -> tuple[CandidateMessage | None, str | None]:
    """A draft saying the role has closed, for someone nobody decided on, or why there can't be one."""
    if reason := await role_closed_still_holds(db, app.id):
        return None, reason
    if (existing := await _live_message(db, app, cm.MessageKind.ROLE_CLOSED)) is not None:
        return existing, None
    cand, _, org = await _context(db, app)
    if cand is None or cand.pii_cleared_at is not None:
        return None, "This candidate's data was erased."
    if not (cand.email or "").strip():
        return None, "There is no email address for this candidate."
    subject, body = cm.role_closed_draft(candidate_name=cand.name, role_title=goal.title, organization=org.name, company=client_words(goal),
                                         sender=_label(principal), filled=goal.close_outcome == "filled", applied=came_to_us(app))
    msg = _new_message(app, kind=cm.MessageKind.ROLE_CLOSED.value, cand=cand, subject=subject, body=body, principal=principal)
    db.add(msg)
    db.add(_event(app, "Role Closed Email Drafted", f"Drafted by {_label(principal)}. Not sent; it needs your approval.",
                  {"message_id": str(msg.id)}, actor="recruiter"))
    await db.flush()
    return msg, None


async def _draft_rejection(db, repo, app: CandidateApplication, principal) -> tuple[CandidateMessage | None, str | None]:
    """A rejection draft for one application, or the reason there can't be one."""
    decision = await _current_decision(db, app)
    if decision is None or decision.next_action != "recruiter_reject":
        return None, "Mark the candidate as not progressing first."
    existing = await _live_message(db, app, cm.MessageKind.REJECTION)
    if existing is not None:
        return existing, None
    if (closed := await _live_message(db, app, cm.MessageKind.ROLE_CLOSED)) is not None:
        if cm.may_reach_candidate(closed):
            return None, "They have already been told that the role has closed."
        closed.status, closed.cancelled_by_user_id, closed.cancelled_at, closed.updated_at = (
            cm.MessageStatus.CANCELLED.value, principal.user_id, _now(), _now())
    cand, goal, org = await _context(db, app)
    if cand is None or cand.pii_cleared_at is not None:
        return None, "This candidate's data was erased."
    if not (cand.email or "").strip():
        return None, "There is no email address for this candidate."
    if (reason := await why_not_tell(db, app)) is not None:
        return None, reason
    subject, body = cm.rejection_draft(
        candidate_name=cand.name, role_title=goal.title, organization=org.name, company=client_words(goal), sender=_label(principal),
        applied=came_to_us(app),
    )
    msg = _new_message(app, kind=cm.MessageKind.REJECTION.value, cand=cand, subject=subject, body=body, principal=principal)
    db.add(msg)
    db.add(_event(app, "Rejection Email Drafted", f"Drafted by {_label(principal)}. Not sent; it needs your approval.",
                  {"message_id": str(msg.id)}, actor="recruiter"))
    await db.flush()
    return msg, None


async def prepare_rejections_after_close(db, repo, goal: HiringGoal, principal) -> None:
    """B-15, when agreed: drafts for people the recruiter turned down and hasn't
    told. Drafts only; sending still needs an approval of each."""
    from recruiter_ai.domain.next_step import load_standings, loose_ends
    from recruiter_ai.domain.working_agreements import agreed

    if not agreed(await db.get(Organization, goal.organization_id), "rejection_drafts_on_close"):
        return
    apps = (await db.execute(select(CandidateApplication).where(
        CandidateApplication.hiring_goal_id == goal.id, CandidateApplication.organization_id == repo.organization_id))).scalars().all()
    standings = await load_standings(repo, list(apps))
    for app in apps:
        if "not_told" not in loose_ends(standings[app.id].facts):
            continue
        before = _now()
        msg, _ = await _draft_rejection(db, repo, app, principal)
        if msg is not None and msg.created_at >= before:
            db.add(_event(app, "Rejection Email Prepared", "Prepared a rejection email when the role closed. It needs your approval.",
                          {"message_id": str(msg.id), "automatic": True}, actor="twin"))
    await db.flush()


async def draft_role_closed_emails(db: DbDep, repo: RepoDep, goal: HiringGoal, principal: PrincipalDep) -> None:
    """Asked for in the closing window: a draft for everyone nobody decided on.
    Nobody is decided on and nothing is sent; each email needs an approval."""
    for app in (await db.execute(select(CandidateApplication).where(
            CandidateApplication.hiring_goal_id == goal.id, CandidateApplication.organization_id == repo.organization_id))).scalars().all():
        await _draft_role_closed(db, app, goal, principal)


@router.get("/applications/{application_id}/messages")
async def list_messages(application_id: UUID, db: DbDep, repo: RepoDep) -> list[MessageOut]:
    app = await _app(repo, application_id)
    rows = (
        await db.execute(
            select(CandidateMessage)
            .where(CandidateMessage.application_id == app.id, CandidateMessage.organization_id == repo.organization_id)
            .order_by(CandidateMessage.created_at.desc())
        )
    ).scalars().all()
    cand = await db.get(Candidate, app.candidate_id)
    return [await _message_out(db, m, cand.name if cand else None) for m in rows]


class DraftTextIn(BaseModel):
    subject: str | None = Field(default=None, max_length=cm.MAX_SUBJECT)
    body: str | None = Field(default=None, max_length=cm.MAX_BODY)


@router.get("/applications/{application_id}/messages/preview")
async def preview_message(
    application_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep,
    kind: Literal["rejection", "general"] = "rejection",
) -> dict[str, Any]:
    """The draft text Recruiter AI would start from. Creates nothing and sends nothing."""
    app = await _app(repo, application_id)
    cand, goal, org = await _context(db, app)
    erased = cand is None or cand.pii_cleared_at is not None
    make = cm.rejection_draft if kind == "rejection" else cm.general_draft
    subject, body = make(candidate_name=None if erased else cand.name, role_title=goal.title,
                         organization=org.name, company=client_words(goal), sender=_label(principal), applied=came_to_us(app))
    told = None
    if kind == "rejection":
        for sort in (cm.MessageKind.REJECTION, cm.MessageKind.ROLE_CLOSED):
            earlier = await _live_message(db, app, sort)
            if earlier is not None and cm.may_reach_candidate(earlier):
                told = told or earlier.sent_at or earlier.sending_started_at
    return {
        "kind": kind,
        # They were told before (then the decision was undone): the same email is not offered twice.
        "already_told_at": _iso(told),
        "subject": subject,
        "body": body,
        "recipient_email": None if erased else ((cand.email or "").strip() or None),
        "reply_to": principal.email,
        "from_label": await _from_label(db, app.organization_id),
    }


@router.post("/applications/{application_id}/messages/rejection", status_code=201)
async def create_rejection_draft(
    application_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep, payload: DraftTextIn | None = None,
) -> MessageOut:
    """Draft (or return the live) rejection. Optional subject/body replace the
    template text; a changed draft loses any earlier approval."""
    app = await _app(repo, application_id)
    msg, reason = await _draft_rejection(db, repo, app, principal)
    if msg is None:
        raise HTTPException(status_code=409, detail=reason)
    subject = ((payload.subject if payload else None) or "").strip()
    body = ((payload.body if payload else None) or "").strip()
    if subject or body:
        if msg.status not in cm.EDITABLE:
            raise HTTPException(status_code=409, detail=f"A rejection email for this candidate is already {cm.delivery_state(msg).replace('_', ' ')}.")
        new_subject, new_body = subject or msg.subject, body or msg.body
        if (new_subject, new_body) != (msg.subject, msg.body):
            msg.subject, msg.body = new_subject, new_body
            msg.status = cm.MessageStatus.DRAFT.value
            msg.approved_by_user_id = msg.approved_at = msg.approved_recipient_email = msg.approved_content_hash = None
            msg.updated_at = _now()
    await db.commit()
    return await _message_out(db, msg)


class GeneralDraftIn(BaseModel):
    subject: str | None = Field(default=None, max_length=cm.MAX_SUBJECT)
    body: str | None = Field(default=None, max_length=cm.MAX_BODY)


@router.post("/applications/{application_id}/messages", status_code=201)
async def create_general_draft(application_id: UUID, payload: GeneralDraftIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> MessageOut:
    """A message the recruiter writes. Saved as a draft; it goes out only when approved."""
    app = await _app(repo, application_id)
    cand, goal, org = await _context(db, app)
    if cand is None or cand.pii_cleared_at is not None:
        raise HTTPException(status_code=409, detail="This candidate's data was erased.")
    if not (cand.email or "").strip():
        raise HTTPException(status_code=409, detail="There is no email address for this candidate.")
    subject, body = cm.general_draft(candidate_name=cand.name, role_title=goal.title, organization=org.name, company=client_words(goal),
                                     sender=_label(principal), applied=came_to_us(app))
    subject = (payload.subject or "").strip() or subject
    body = (payload.body or "").strip() or body
    msg = _new_message(app, kind=cm.MessageKind.GENERAL.value, cand=cand, subject=subject, body=body, principal=principal)
    db.add(msg)
    db.add(_event(app, "Message Drafted", f"Drafted by {_label(principal)}. Not sent; it needs your approval.", {"message_id": str(msg.id)}, actor="recruiter"))
    await db.commit()
    return await _message_out(db, msg)


# ------------------------------------------------- invitations to apply (D32)


class InvitationIn(BaseModel):
    email: str | None = Field(default=None, max_length=254)
    subject: str | None = Field(default=None, max_length=cm.MAX_SUBJECT)
    body: str | None = Field(default=None, max_length=cm.MAX_BODY)


class BatchDraftIn(BaseModel):
    application_ids: list[UUID] = Field(min_length=1, max_length=200)


@router.get("/applications/{application_id}/invitation")
async def get_invitation(application_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    """Where an invitation to apply stands for someone held as "Not yet applied"
    (added without a resume, or from "People you know"): the live message if
    there is one, otherwise the text Recruiter AI would start from. Creates nothing and
    sends nothing."""
    from recruiter_ai.sourcing.invitations import invitation_text, is_rediscovered, live_invitation, why_not_invitable

    app = await _app(repo, application_id)
    cand, goal, org = await _context(db, app)
    erased = cand is None or cand.pii_cleared_at is not None
    msg = await live_invitation(db, app)
    reason = await why_not_invitable(db, app)
    if msg is None and not erased:
        subject, body, fixed = invitation_text(
            app, candidate_name=cand.name, role_title=goal.title, organization=org.name, company=client_words(goal), sender=_label(principal),
        )
        preview = {"subject": subject, "body": body, "fixed_block": fixed}
    else:
        preview = None
    return {
        "held": app.stage == "sourced",
        # Where they were found, so the page can say why they haven't applied.
        "found_via": "earlier_application" if is_rediscovered(app) else "profile_page",
        "can_invite": reason is None and not erased,
        "reason": "This candidate's data was erased." if erased else reason,
        "recipient_email": None if erased else ((cand.email or "").strip() or None),
        "from_label": await _from_label(db, app.organization_id),
        "reply_to": principal.email,
        "message": (await _message_out(db, msg)).model_dump() if msg else None,
        "preview": preview,
    }


NO_EMAIL = "Add their email address first. Profiles rarely show one; ask them or check their contact info."


async def _draft_invitation(
    db, repo: TenantRepository, app: CandidateApplication, principal, *,
    email: str | None = None, subject: str | None = None, body: str | None = None,
) -> tuple[CandidateMessage | None, int, str | None]:
    """Draft (or update the draft of) one invitation to apply. Never sends.
    Returns (message, 0, None) or (None, http_status, reason)."""
    from recruiter_ai.sourcing.invitations import (
        event,
        invitation_text,
        live_invitation,
        set_candidate_email,
        why_not_invitable,
    )

    cand, goal, org = await _context(db, app)
    if cand is None or cand.pii_cleared_at is not None:
        return None, 409, "This candidate's data was erased."
    reason = await why_not_invitable(db, app)
    if reason:
        return None, 409, reason
    msg = await live_invitation(db, app)
    if msg is not None and msg.status not in cm.EDITABLE:
        return None, 409, f"An invitation to this person is already {cm.delivery_state(msg).replace('_', ' ')}."
    if email and email.strip():
        problem = await set_candidate_email(db, repo, cand, email)
        if problem:
            return None, 422, problem
    if not (cand.email or "").strip():
        return None, 409, NO_EMAIL

    d_subject, d_body, fixed = invitation_text(
        app, candidate_name=cand.name, role_title=goal.title, organization=org.name, company=client_words(goal), sender=_label(principal),
    )
    subject = (subject or "").strip() or d_subject
    body = (body or "").strip() or d_body
    if msg is None:
        msg = _new_message(app, kind=cm.MessageKind.APPLY_INVITATION.value, cand=cand, subject=subject, body=body,
                           principal=principal, fixed_block=fixed)
        db.add(msg)
        db.add(event(app, "Invitation Drafted", f"Drafted by {_label(principal)}. Not sent; it needs your approval.",
                     {"message_id": str(msg.id)}, actor="recruiter"))
    else:
        changed = (subject, body, (cand.email or "").strip()) != (msg.subject, msg.body, msg.recipient_email or "")
        if changed:
            msg.subject, msg.body = subject, body
            msg.recipient_email = (cand.email or "").strip()
            msg.status = cm.MessageStatus.DRAFT.value
            msg.approved_by_user_id = msg.approved_at = msg.approved_recipient_email = msg.approved_content_hash = None
            msg.updated_at = _now()
    return msg, 0, None


@router.post("/applications/{application_id}/invitation", status_code=201)
async def draft_invitation(
    application_id: UUID, payload: InvitationIn, db: DbDep, repo: RepoDep, principal: PrincipalDep,
) -> MessageOut:
    """Draft (or update the draft of) the invitation to apply. It is NOT sent:
    it goes out only through POST /v1/messages/approve with this exact text and
    recipient. An email typed here is recorded on the candidate."""
    app = await _app(repo, application_id)
    msg, code, reason = await _draft_invitation(
        db, repo, app, principal, email=payload.email, subject=payload.subject, body=payload.body,
    )
    if msg is None:
        raise HTTPException(status_code=code, detail=reason)
    await db.commit()
    return await _message_out(db, msg)


@router.post("/hiring-goals/{hiring_goal_id}/invitations/drafts", status_code=201)
async def create_invitation_drafts(
    hiring_goal_id: UUID, payload: BatchDraftIn, db: DbDep, repo: RepoDep, principal: PrincipalDep
) -> dict[str, Any]:
    """Draft invitations to apply for several held people at once (D35: everyone
    just added from "People you know"). Nothing is sent: the recruiter approves
    the returned drafts through POST /v1/messages/approve, all or nothing, with
    every recipient listed. Someone who can't be invited is skipped with the
    reason, in words the recruiter can act on."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    drafts, skipped = [], []
    for app_id in dict.fromkeys(payload.application_ids):
        app = await repo.get_application(app_id)
        if app is None or app.hiring_goal_id != goal.id:
            skipped.append({"application_id": str(app_id), "reason": "Not on this search.", "needs_email": False})
            continue
        msg, _code, reason = await _draft_invitation(db, repo, app, principal)
        if msg is None:
            skipped.append({"application_id": str(app_id), "reason": reason, "needs_email": reason == NO_EMAIL})
        else:
            drafts.append(msg)
    await db.commit()
    return {"drafts": [(await _message_out(db, m)).model_dump() for m in drafts], "skipped": skipped}


@router.get("/hiring-goals/{hiring_goal_id}/rejections")
async def rejection_overview(hiring_goal_id: UUID, db: DbDep, repo: RepoDep) -> dict[str, Any]:
    """Everyone marked not progressing on this search and, once it has closed, everyone
    nobody decided on, with the email that tells them, if any."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    rows = (
        await db.execute(
            select(CandidateApplication, Candidate, Decision)
            .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
            .outerjoin(Decision, Decision.id == CandidateApplication.current_decision_id)
            .where(
                CandidateApplication.hiring_goal_id == goal.id,
                CandidateApplication.organization_id == repo.organization_id,
            )
            .order_by(Decision.created_at.desc().nulls_last(), CandidateApplication.created_at)
        )
    ).all()
    closed = goal.status in CLOSED
    rows = [r for r in rows if (action := standing_action(r[2])) == "reject"
            or (closed and action in UNDECIDED and r[0].stage != "sourced" and r[1].pii_cleared_at is None)]
    app_ids = [a.id for a, _, _ in rows]
    messages: dict[UUID, CandidateMessage] = {}
    if app_ids:
        for m in (
            await db.execute(
                select(CandidateMessage).where(
                    CandidateMessage.application_id.in_(app_ids),
                    CandidateMessage.organization_id == repo.organization_id,
                    CandidateMessage.kind.in_((cm.MessageKind.REJECTION.value, cm.MessageKind.ROLE_CLOSED.value)),
                    CandidateMessage.status != cm.MessageStatus.CANCELLED.value,
                ).order_by(CandidateMessage.created_at)
            )
        ).scalars():
            messages[m.application_id] = m
    people = []
    twins = await other_entries(db, repo.organization_id, [a for a, _, _ in rows])
    for app, cand, decision in rows:
        msg = messages.get(app.id)
        # The spare entry of someone who goes on, or who is told through their first one.
        if msg is None and any(e.going_on or e.first for e in twins.get(app.id, [])):
            continue
        rejected = standing_action(decision) == "reject"
        people.append({
            "application_id": str(app.id),
            "candidate_name": cand.name,
            "email": cand.email,
            "decided_at": _iso(decision.created_at) if rejected else None,
            "reason": decision.reason if rejected else "",
            "role_closed": not rejected,
            "message": (await _message_out(db, msg, cand.name)).model_dump() if msg else None,
        })
    return {"hiring_goal_id": str(goal.id), "people": people}


@router.post("/hiring-goals/{hiring_goal_id}/rejections/drafts", status_code=201)
async def create_rejection_drafts(
    hiring_goal_id: UUID, payload: BatchDraftIn, db: DbDep, repo: RepoDep, principal: PrincipalDep
) -> dict[str, Any]:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    drafts, skipped = [], []
    asked = {a.id: a for i in dict.fromkeys(payload.application_ids) if (a := await repo.get_application(i)) is not None}
    twins = await other_entries(db, repo.organization_id, list(asked.values()))
    for app_id in dict.fromkeys(payload.application_ids):
        app = asked.get(app_id)
        if app is None or app.hiring_goal_id != goal.id:
            skipped.append({"application_id": str(app_id), "reason": "Not on this search."})
            continue
        if any(e.first and e.application_id in asked for e in twins.get(app.id, [])):
            skipped.append({"application_id": str(app_id), "reason": "They are told through their other entry."})
            continue
        undecided = standing_action(await _current_decision(db, app)) in UNDECIDED
        msg, reason = (await _draft_role_closed(db, app, goal, principal) if goal.status in CLOSED and undecided
                       else await _draft_rejection(db, repo, app, principal))
        if msg is None:
            skipped.append({"application_id": str(app_id), "reason": reason})
        else:
            drafts.append(msg)
    await db.commit()
    return {"drafts": [(await _message_out(db, m)).model_dump() for m in drafts], "skipped": skipped}


class MessageEditIn(BaseModel):
    subject: str = Field(min_length=1, max_length=cm.MAX_SUBJECT)
    body: str = Field(min_length=1, max_length=cm.MAX_BODY)


@router.patch("/messages/{message_id}")
async def edit_message(message_id: UUID, payload: MessageEditIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> MessageOut:
    msg = await _locked_message(db, repo, message_id)
    if msg.status not in cm.EDITABLE:
        raise HTTPException(status_code=409, detail=f"This message can no longer be edited ({cm.delivery_state(msg)}).")
    subject, body = payload.subject.strip(), payload.body.strip()
    if not subject or not body:
        raise HTTPException(status_code=422, detail="Subject and message cannot be empty.")
    changed = (subject, body) != (msg.subject, msg.body)
    was_approved = msg.status == cm.MessageStatus.APPROVED.value or msg.approved_content_hash is not None
    msg.subject, msg.body = subject, body
    if changed:
        # Editing invalidates any approval: it covered the previous text.
        msg.status = cm.MessageStatus.DRAFT.value
        msg.approved_by_user_id = msg.approved_at = msg.approved_recipient_email = msg.approved_content_hash = None
        msg.queued_at, msg.queue_failed, msg.error_detail = None, False, None
        msg.updated_at = _now()
        app = await db.get(CandidateApplication, msg.application_id)
        db.add(_event(app, "Message Edited", f"{_label(principal)} edited the {cm.KIND_WORDS.get(msg.kind, 'email')}."
                      + (" The earlier approval no longer applies." if was_approved else ""),
                      {"message_id": str(msg.id)}, actor="recruiter"))
    await db.commit()
    return await _message_out(db, msg)


class ApprovalItem(BaseModel):
    message_id: UUID
    recipient_email: str = Field(min_length=3, max_length=320)
    content_hash: str = Field(min_length=64, max_length=64)


class ApproveIn(BaseModel):
    items: list[ApprovalItem] = Field(min_length=1, max_length=200)


async def _enqueue(arq_pool, message_id: UUID, job_id: str) -> bool:
    try:
        await arq_pool.enqueue_job(SEND_TASK, message_id, _job_id=job_id)
        return True
    except Exception:
        logger.exception("candidate_message_enqueue_failed", message_id=str(message_id))
        return False


async def _record_queue(db, message_ids: list[UUID], ok: dict[UUID, bool]) -> None:
    for mid in message_ids:
        msg = await db.get(CandidateMessage, mid, with_for_update=True)
        if msg is not None and msg.status == cm.MessageStatus.APPROVED.value:
            msg.queued_at = _now()
            msg.queue_failed = not ok[mid]
    await db.commit()


class RenderIn(BaseModel):
    kind: cm.MessageKind = cm.MessageKind.GENERAL
    subject: str = Field(max_length=cm.MAX_SUBJECT)
    body: str = Field(max_length=cm.MAX_BODY)
    # As the draft showed it. Ignored for a saved message, which has its own.
    fixed_block: str = Field(default="", max_length=5000)
    message_id: UUID | None = None


@router.post("/messages/render")
async def render_message(payload: RenderIn, db: DbDep, repo: RepoDep) -> dict[str, str]:
    """The whole email these words would become, header and footer included, for the
    approval screen. The sender uses the same renderer. Saves and sends nothing."""
    from recruiter_ai.communication.message_tasks import preview_email

    msg = None
    if payload.message_id is not None:
        msg = (await db.execute(select(CandidateMessage).where(
            CandidateMessage.id == payload.message_id, CandidateMessage.organization_id == repo.organization_id))).scalar_one_or_none()
        if msg is None:
            raise NotFoundError("Message not found")
    kind, fixed = (msg.kind, msg.fixed_block) if msg else (payload.kind.value, payload.fixed_block)
    email = await preview_email(db, organization_id=repo.organization_id, kind=kind, subject=payload.subject, body=payload.body,
                                fixed_block=fixed, msg=msg)
    return {"subject": email.subject, "preview_line": preview_line(cm.preview_words(payload.body, fixed)), "html": email.html, "text": email.text}


@router.post("/messages/approve")
async def approve_messages(payload: ApproveIn, db: DbDep, repo: RepoDep, principal: VerifiedPrincipalDep, arq_pool: ArqDep) -> dict[str, Any]:
    """Approve one or many messages. All or nothing: each item must name the
    exact recipient and content hash the recruiter was shown."""
    ids = [i.message_id for i in payload.items]
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=422, detail="The same message is listed twice.")
    now = _now()
    batch_id = uuid4() if len(ids) > 1 else None
    approved: list[CandidateMessage] = []
    problems: list[dict[str, str]] = []
    for item in sorted(payload.items, key=lambda i: str(i.message_id)):  # fixed lock order
        try:
            msg = await _locked_message(db, repo, item.message_id)
        except NotFoundError:
            problems.append({"message_id": str(item.message_id), "reason": "Not found."})
            continue
        app = await db.get(CandidateApplication, msg.application_id)
        cand = await db.get(Candidate, app.candidate_id)
        current_hash = cm.content_hash(msg.subject, msg.body, msg.fixed_block)
        reason = None
        if msg.status not in cm.APPROVABLE:
            reason = f"It is {cm.delivery_state(msg).replace('_', ' ')}, not a draft."
        elif not cm.emails_match(item.recipient_email, msg.recipient_email) or not cm.emails_match(cand.email, msg.recipient_email):
            reason = "The recipient changed since you viewed it."
        elif item.content_hash != current_hash:
            reason = "The message changed since you viewed it."
        elif cand.pii_cleared_at is not None:
            reason = "This candidate's data was erased."
        elif msg.kind == cm.MessageKind.GENERAL.value:
            pass
        elif msg.kind == cm.MessageKind.APPLY_INVITATION.value:
            from recruiter_ai.sourcing.invitations import why_not_invitable

            reason = await why_not_invitable(db, app)
        elif msg.kind == cm.MessageKind.REJECTION.value:
            decision = await _current_decision(db, app)
            if decision is None or decision.next_action != "recruiter_reject":
                reason = "The candidate is no longer marked as not progressing."
        elif msg.kind == cm.MessageKind.ROLE_CLOSED.value:
            reason = await role_closed_still_holds(db, msg.application_id)
        else:
            interview = await db.get(Interview, msg.interview_id, with_for_update=True)
            if interview is None:
                reason = "The interview no longer exists."
            elif msg.kind == cm.MessageKind.INTERVIEW_INVITATION.value and interview.status not in ("draft", "proposed"):
                reason = f"The interview is {interview.status}."
            elif msg.kind == cm.MessageKind.INTERVIEW_CANCELLATION.value and interview.status != "cancelled":
                reason = "The interview is not cancelled."
            elif msg.kind in cm.FOLLOWUPS and interview.status not in ("draft", "proposed", "confirmed"):
                reason = f"The interview is {interview.status}."
            elif msg.kind in cm.FOLLOWUPS and interview.confirmed_start is not None and interview.confirmed_start <= now:
                reason = "The interview has already started."
            elif msg.kind == cm.MessageKind.INTERVIEW_INVITATION.value and iv.slot_starts(interview)[0] <= now:
                reason = "The first offered time has already passed. Reschedule with new times."
            elif msg.kind == cm.MessageKind.INTERVIEW_INVITATION.value:
                reason = await closing.why_not_replaceable(db, interview)
        if reason:
            problems.append({"message_id": str(msg.id), "candidate_name": cand.name or "", "reason": reason})
            continue
        approved.append(msg)
    if problems:
        await db.rollback()
        listed = "; ".join(f"{p.get('candidate_name') or 'A candidate'}: {p['reason']}" for p in problems)
        raise HTTPException(status_code=409, detail=f"Nothing was approved. {listed}")

    for msg in approved:
        msg.status = cm.MessageStatus.APPROVED.value
        msg.approved_by_user_id = principal.user_id
        msg.approved_at = now
        msg.approved_recipient_email = msg.recipient_email
        msg.approved_content_hash = cm.content_hash(msg.subject, msg.body, msg.fixed_block)
        msg.batch_id = batch_id
        msg.updated_at = now
        app = await db.get(CandidateApplication, msg.application_id)
        if msg.kind == cm.MessageKind.INTERVIEW_INVITATION.value:
            interview = await db.get(Interview, msg.interview_id)
            if interview.status == "draft":
                iv.check_transition(interview.status, "proposed")
                interview.status, interview.updated_at = "proposed", now
        db.add(_event(
            app, "Message Approved",
            f"{_label(principal)} approved the {cm.KIND_WORDS.get(msg.kind, 'email')} to {msg.recipient_email}"
            + (f" (one of {len(approved)} approved together)." if batch_id else "."),
            {"message_id": str(msg.id), "approved_by_user_id": str(principal.user_id), "content_hash": msg.approved_content_hash,
             "batch_id": str(batch_id) if batch_id else None},
            actor="recruiter",
        ))
    go_now = [m for m in approved if m.kind not in cm.FOLLOWUPS]
    # B-06: a confirmation or reminder waits until a time is chosen. If it already was, it is due now.
    for iid in {m.interview_id for m in approved if m.kind in cm.FOLLOWUPS}:
        interview = await db.get(Interview, iid)
        if interview.status == "confirmed":
            go_now += await _release_followups(db, interview)
    await db.commit()  # durable before anything is queued

    ok = {m.id: await _enqueue(arq_pool, m.id, message_job_id(m.id)) for m in go_now}
    await _record_queue(db, [m.id for m in go_now], ok)
    return {
        "approved": len(approved),
        "queued": sum(ok.values()),
        "batch_id": str(batch_id) if batch_id else None,
        "messages": [(await _message_out(db, m)).model_dump() for m in approved],
    }


async def _release_followups(db, interview: Interview) -> list[CandidateMessage]:
    """A time is confirmed: the approved confirmation is due now (returned, to be
    queued after the commit) and the approved reminder a day before the interview."""
    due = []
    for m in (await db.execute(
        select(CandidateMessage).where(
            CandidateMessage.interview_id == interview.id, CandidateMessage.kind.in_(cm.FOLLOWUPS),
            CandidateMessage.status == cm.MessageStatus.APPROVED.value, CandidateMessage.queued_at.is_(None))
        .with_for_update())).scalars():
        if m.kind == cm.MessageKind.INTERVIEW_CONFIRMATION.value:
            due.append(m)
            continue
        send_at = interview.confirmed_start - cm.REMIND_BEFORE
        if send_at <= _now() + cm.REMINDER_GRACE:
            m.status, m.updated_at = cm.MessageStatus.CANCELLED.value, _now()
            m.error_detail = "The interview is too soon for a reminder to help, so none is sent."
        else:
            m.send_at = send_at
    return due


@router.post("/messages/{message_id}/send")
async def retry_message(message_id: UUID, db: DbDep, repo: RepoDep, principal: VerifiedPrincipalDep, arq_pool: ArqDep) -> MessageOut:
    """Re-queue an approved message that was not sent. Never approves anything."""
    msg = await _locked_message(db, repo, message_id)
    if cm.delivery_state(msg) == "bounced":
        raise HTTPException(status_code=409, detail=(
            f"This email bounced at {msg.recipient_email or 'their address'}, so sending it again would bounce too. "
            "Check the address first."))
    if msg.status not in cm.RETRYABLE:
        raise HTTPException(status_code=409, detail=f"This message cannot be sent now ({cm.delivery_state(msg)}).")
    if not (msg.approved_by_user_id and msg.approved_content_hash) or msg.approved_content_hash != cm.content_hash(
        msg.subject, msg.body, msg.fixed_block
    ):
        raise HTTPException(status_code=409, detail="This message has no current approval. Review and approve it.")
    if msg.status == cm.MessageStatus.APPROVED.value and cm.delivery_state(msg) == "queued":
        raise HTTPException(status_code=409, detail="It is already queued.")
    if cm.delivery_state(msg) == "scheduled":
        raise HTTPException(status_code=409, detail="It is approved and goes out at its own time.")
    msg.status = cm.MessageStatus.APPROVED.value
    msg.error_detail = None
    app = await db.get(CandidateApplication, msg.application_id)
    db.add(_event(app, "Message Retry Requested", f"Retry requested by {_label(principal)}.", {"message_id": str(msg.id)}, actor="recruiter"))
    await db.commit()
    ok = await _enqueue(arq_pool, msg.id, f"{message_job_id(msg.id)}:retry:{uuid4().hex}")
    await _record_queue(db, [msg.id], {msg.id: ok})
    return await _message_out(db, msg)


_WHATSAPP_KINDS = (cm.MessageKind.GENERAL.value, cm.MessageKind.INTERVIEW_INVITATION.value, *cm.FOLLOWUPS)


def whatsapp_number(phone: str | None) -> str | None:
    """Digits with a country code, or None. A bare 10-digit mobile is Indian (D5)."""
    raw = (phone or "").strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+") or raw.startswith("00"):
        digits = digits.removeprefix("00") if raw.startswith("00") else digits
        return digits if 8 <= len(digits) <= 15 else None
    digits = digits.removeprefix("0")
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    return f"91{digits}" if re.fullmatch(r"[6-9]\d{9}", digits) else None


@router.post("/messages/{message_id}/whatsapp")
async def open_in_whatsapp(message_id: UUID, db: DbDep, repo: RepoDep, principal: VerifiedPrincipalDep) -> dict[str, str]:
    """A link that opens WhatsApp with this approved text (B-19). Only a person
    can press send there, so it is recorded as opened, never as sent."""
    from urllib.parse import quote

    from recruiter_ai.communication.message_tasks import words_sent

    msg = await _locked_message(db, repo, message_id)
    if msg.kind not in _WHATSAPP_KINDS:
        raise DomainError("email_only", "This message goes by email only.", 409)
    sent = msg.status == cm.MessageStatus.SENT.value
    approved = msg.status == cm.MessageStatus.APPROVED.value and msg.kind == cm.MessageKind.GENERAL.value
    if not (sent or approved) or cm.content_hash(msg.subject, msg.body, msg.fixed_block) != msg.approved_content_hash:
        raise DomainError("not_ready", "Approve and send the email first. Then you can share the same words in WhatsApp.", 409)
    app = await db.get(CandidateApplication, msg.application_id)
    cand = await db.get(Candidate, app.candidate_id)
    number = whatsapp_number((cand.normalized_profile or {}).get("phone"))
    if cand.pii_cleared_at is not None or number is None:
        raise DomainError("no_number", "There is no phone number with a country code for this person.", 422)
    db.add(_event(app, "Opened in WhatsApp", f"{_label(principal)} opened this message in WhatsApp. Recruiter AI can't see whether it was sent.",
                  {"message_id": str(msg.id), "kind": msg.kind}, actor="recruiter"))
    text = await words_sent(db, msg)
    await db.commit()
    return {"url": f"https://wa.me/{number}?text={quote(text)}"}


@router.post("/messages/{message_id}/cancel")
async def cancel_message(message_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> MessageOut:
    msg = await _locked_message(db, repo, message_id)
    if msg.status not in cm.CANCELLABLE:
        raise HTTPException(
            status_code=409,
            detail="This message may already have been sent, so it cannot be cancelled."
            if cm.may_reach_candidate(msg) else "This message is already cancelled.",
        )
    msg.status = cm.MessageStatus.CANCELLED.value
    msg.cancelled_by_user_id, msg.cancelled_at, msg.updated_at = principal.user_id, _now(), _now()
    app = await db.get(CandidateApplication, msg.application_id)
    db.add(_event(app, "Message Cancelled", f"{_label(principal)} cancelled the {cm.KIND_WORDS.get(msg.kind, 'email')}. Nothing was sent.",
                  {"message_id": str(msg.id)}, actor="recruiter"))
    await db.commit()
    return await _message_out(db, msg)


class DeliveryIn(BaseModel):
    outcome: Literal["sent", "not_sent"]


@router.post("/messages/{message_id}/delivery-confirmation")
async def confirm_delivery(message_id: UUID, payload: DeliveryIn, db: DbDep, repo: RepoDep, principal: PrincipalDep,
                           arq_pool: ArqDep) -> MessageOut:
    msg = await _locked_message(db, repo, message_id)
    if cm.delivery_state(msg) != "unconfirmed":
        raise HTTPException(status_code=409, detail="Delivery can only be confirmed when it is unconfirmed.")
    if payload.outcome == "sent":
        msg.status, msg.sent_at = cm.MessageStatus.SENT.value, msg.sent_at or _now()
        msg.error_detail = "You confirmed the email was delivered."
    else:
        msg.status, msg.error_detail = cm.MessageStatus.FAILED.value, "You confirmed the email was not delivered."
    msg.delivery_uncertain, msg.updated_at = False, _now()
    app = await db.get(CandidateApplication, msg.application_id)
    db.add(_event(app, "Delivery Confirmed", f"{_label(principal)} confirmed: {payload.outcome.replace('_', ' ')}.",
                  {"message_id": str(msg.id), "outcome": payload.outcome}, actor="recruiter"))
    replaced = None
    if payload.outcome == "sent" and msg.kind == cm.MessageKind.INTERVIEW_INVITATION.value:
        if (sent := await db.get(Interview, msg.interview_id)) is not None:
            replaced = await closing.release_replaced(db, sent, principal.user_id)
    await db.commit()
    if replaced is not None:
        await _after_end(arq_pool, replaced)
    return await _message_out(db, msg)


# ================================================================ interviews


class PanelistIn(BaseModel):
    user_id: UUID | None = None
    name: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=320)


class InterviewIn(BaseModel):
    interview_type: str = Field(min_length=2, max_length=80)
    interviewer_user_id: UUID | None = None
    interviewer_name: str | None = Field(default=None, max_length=120)
    interviewer_email: str | None = Field(default=None, max_length=320)
    duration_minutes: int = 45
    timezone: str = Field(min_length=1, max_length=64)
    slots: list[str] = Field(min_length=1, max_length=iv.MAX_SLOTS)
    location: str | None = Field(default=None, max_length=300)
    meeting_url: str | None = Field(default=None, max_length=500)
    # B-04. Not sent: on for a new interview, unchanged when rescheduling.
    auto_feedback_request: bool | None = None
    # B-17: others interviewing in the same conversation.
    panel: list[PanelistIn] = Field(default_factory=list, max_length=4)
    # B-07: the round of the role's interview plan this is.
    plan_step: str | None = Field(default=None, max_length=36)


def _interview_out(i: Interview, messages: list[CandidateMessage], panel: list[InterviewPanelist]) -> dict[str, Any]:
    starts = iv.slot_starts(i)
    invite = next((m for m in messages if m.kind == cm.MessageKind.INTERVIEW_INVITATION.value), None)
    cancel = next((m for m in messages if m.kind == cm.MessageKind.INTERVIEW_CANCELLATION.value), None)
    later = {m.kind: cm.delivery_state(m) for m in reversed(messages) if m.kind in cm.FOLLOWUPS}
    open_ = i.status in iv.OPEN
    upcoming_at = i.confirmed_start or (starts[-1] if starts else None)
    return {
        "id": str(i.id),
        "application_id": str(i.application_id),
        "previous_interview_id": str(i.previous_interview_id) if i.previous_interview_id else None,
        "status": i.status,
        "interview_type": i.interview_type,
        "interviewer_name": i.interviewer_name,
        "interviewer_email": i.interviewer_email,
        "interviewer_user_id": str(i.interviewer_user_id) if i.interviewer_user_id else None,
        "panel": [{"user_id": str(p.user_id) if p.user_id else None, "name": p.name, "email": p.email} for p in panel],
        "with_whom": join_names([p.name for p in people_on(i, panel)]),
        "plan_step": i.plan_step,
        "confirmation_state": later.get(cm.MessageKind.INTERVIEW_CONFIRMATION.value),
        "reminder_state": later.get(cm.MessageKind.INTERVIEW_REMINDER.value),
        "duration_minutes": i.duration_minutes,
        "timezone": i.timezone,
        "location": i.location,
        "meeting_url": i.meeting_url,
        "slots": [{"start": _iso(s), "label": iv.format_slot(s, i.timezone, i.duration_minutes)} for s in starts],
        "confirmed_start": _iso(i.confirmed_start),
        "confirmed_label": iv.format_slot(i.confirmed_start, i.timezone, i.duration_minutes) if i.confirmed_start else None,
        "confirmed_via": i.confirmed_via,
        "candidate_note": i.candidate_note,
        "status_reason": i.status_reason,
        "is_upcoming": bool(open_ and upcoming_at and upcoming_at > _now()),
        "invitation_message_id": str(invite.id) if invite else None,
        "invitation_state": cm.delivery_state(invite) if invite else None,
        "cancellation_message_id": str(cancel.id) if cancel else None,
        "cancellation_state": cm.delivery_state(cancel) if cancel else None,
        "can_confirm": i.status in ("draft", "proposed"),
        "can_complete": i.status == "confirmed" and bool(i.confirmed_start and i.confirmed_start <= _now()),
        "can_cancel": i.status in iv.OPEN,
        "can_reschedule": i.status in ("proposed", "confirmed"),
        # Nothing has been approved, so it can be changed in place of cancelling it.
        "can_correct": i.status == "draft" and (invite is None or invite.status == cm.MessageStatus.DRAFT.value),
        "calendar_state": i.calendar_sync_state,
        "calendar_provider_label": provider_label(i.calendar_provider),
        "calendar_detail": i.calendar_sync_detail,
        "auto_feedback_request": i.auto_feedback_request,
        "created_at": _iso(i.created_at),
    }


async def _messages_for(db, interview_ids: list[UUID]) -> dict[UUID, list[CandidateMessage]]:
    out: dict[UUID, list[CandidateMessage]] = {}
    if not interview_ids:
        return out
    for m in (
        await db.execute(
            select(CandidateMessage)
            .where(CandidateMessage.interview_id.in_(interview_ids), CandidateMessage.status != cm.MessageStatus.CANCELLED.value)
            .order_by(CandidateMessage.created_at.desc())
        )
    ).scalars():
        out.setdefault(m.interview_id, []).append(m)
    return out


CALENDAR_TASK = "sync_interview_calendar"


def _calendar_after_confirm(interview: Interview) -> None:
    """D28: a confirmed interview is owed a calendar event (added by the worker)."""
    interview.calendar_sync_state = "pending"
    interview.calendar_sync_attempts = 0


async def _enqueue_calendar(arq_pool, interview: Interview) -> None:
    if interview.calendar_sync_state not in ("pending", "remove_pending"):
        return
    try:
        await arq_pool.enqueue_job(CALENDAR_TASK, interview.id)
    except Exception:
        # The sweep retries every few minutes.
        logger.warning("calendar_sync_enqueue_failed", interview_id=str(interview.id))


async def _after_end(arq_pool: ArqDep, interview: Interview) -> None:
    """An interview was cancelled or replaced: its calendar event goes, and the
    interviewers hear about it if they had been given a time."""
    await _enqueue_calendar(arq_pool, interview)
    if interview.confirmed_start is None:
        return
    try:
        await arq_pool.enqueue_job("notify_interview_ended", interview.id, _job_id=f"interview-ended:{interview.id}")
    except Exception:
        logger.exception("interview_end_notice_enqueue_failed", interview_id=str(interview.id))


async def _calendar_warnings(db, organization_id: UUID, user_id: UUID | None, name: str | None, slots: list[datetime],
                             minutes: int) -> list[str]:
    """Offered times that clash with the interviewer's connected calendar."""
    if user_id is None or not slots:
        return []
    conn = await calendar_service.connection_for(db, organization_id, user_id)
    if conn is None:
        return []
    whose = f"{name}'s" if name else "The interviewer's"
    try:
        busy = await calendar_service.busy_for(
            db, conn, get_settings(), min(slots), max(slots) + timedelta(minutes=minutes)
        )
    except (CalendarAuthError, CalendarError) as exc:
        return [f"{whose} calendar {calendar_service.describe_error(exc)}, so these times were not checked."]
    return [
        f"{iv.format_slot(s, conn.timezone)} is busy on {whose[:1].lower() + whose[1:] if not name else whose} calendar."
        for s in slots
        if busy_overlaps(busy, s, minutes)
    ]


async def _locked_interview(db, repo: TenantRepository, interview_id: UUID) -> Interview:
    interview = (
        await db.execute(
            select(Interview)
            .where(Interview.id == interview_id, Interview.organization_id == repo.organization_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if interview is None:
        raise NotFoundError("Interview not found")
    return interview


async def _resolve_panel(db, repo: TenantRepository, payload: InterviewIn, lead: Person) -> list[Person]:
    people = [lead]
    for p in payload.panel:
        uid, name, email = await _resolve_interviewer(db, repo, InterviewIn.model_construct(
            interviewer_user_id=p.user_id, interviewer_name=p.name, interviewer_email=p.email))
        person = Person(name, email, uid)
        if any(person.same_as(q) for q in people):
            raise DomainError("duplicate_interviewer", f"{name} is already on this interview.", 422)
        people.append(person)
    return people[1:]


async def _resolve_interviewer(db, repo: TenantRepository, payload: InterviewIn) -> tuple[UUID | None, str, str | None]:
    if payload.interviewer_user_id is not None:
        member = (
            await db.execute(
                select(User).join(Membership, Membership.user_id == User.id).where(
                    User.id == payload.interviewer_user_id, Membership.organization_id == repo.organization_id
                )
            )
        ).scalar_one_or_none()
        if member is None:
            raise DomainError("unknown_interviewer", "That interviewer is not a member of this workspace.", 422)
        return member.id, member.name or member.email, member.email
    name = (payload.interviewer_name or "").strip()
    if not name:
        raise DomainError("interviewer_required", "Name the interviewer.", 422)
    return None, name, (payload.interviewer_email or "").strip() or None


async def _conflicts(db, repo, *, slots: list[datetime], minutes: int, people: list[Person],
                     exclude: tuple[UUID | None, ...] = ()) -> list[str]:
    """Confirmed interviews in Recruiter AI for any of the same interviewers that overlap an offered time.
    Recruiter AI cannot see anyone's calendar; this only checks interviews it holds."""
    warnings = []
    for other, who in await _confirmed_with(db, repo.organization_id, people, exclude=exclude):
        for s in slots:
            if iv.overlaps(s, minutes, other.confirmed_start, other.duration_minutes):
                warnings.append(f"{iv.format_slot(s, other.timezone)} overlaps another confirmed interview with {who}.")
    return warnings


async def _confirmed_with(db: DbDep, organization_id: UUID, people: list[Person], *,
                          exclude: tuple[UUID | None, ...] = ()) -> list[tuple[Interview, str]]:
    """Confirmed interviews any of these people are in, across every role in the
    workspace, with the name of whoever is in both."""
    rows = [
        o for o in (await db.execute(
            select(Interview).where(
                Interview.organization_id == organization_id, Interview.status == "confirmed",
                Interview.confirmed_start.is_not(None)))).scalars()
        if o.id not in exclude
    ]
    boards = await panels(db, [o.id for o in rows])
    out = []
    for o in rows:
        shared = [q.name for q in people_on(o, boards[o.id]) if any(q.same_as(p) for p in people)]
        if shared:
            out.append((o, join_names(shared)))
    return out


async def _open_slots(db, interview: Interview) -> list[datetime]:
    """Offered times still to come that the interviewer has not since been booked for (F-03)."""
    booked = [o for o, _ in await _confirmed_with(
        db, interview.organization_id, await interviewers(db, interview), exclude=(interview.id, interview.previous_interview_id))]
    now = _now()
    return [
        s for s in iv.slot_starts(interview)
        if s > now and not any(
            iv.overlaps(s, interview.duration_minutes, o.confirmed_start, o.duration_minutes) for o in booked)
    ]


async def _lock_confirmations(db, organization_id: UUID) -> None:
    """One confirmation at a time per workspace, so two people cannot take the same
    time at once. Held until the transaction ends."""
    await db.execute(sql_text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"interview-confirm:{organization_id}"})


async def _flag_interviews_left_without_times(db, confirmed: Interview) -> None:
    """A confirmation may take the last time another candidate could choose. The
    recruiter is told at once, rather than when that candidate gives up."""
    proposed = (
        await db.execute(
            select(Interview).where(
                Interview.organization_id == confirmed.organization_id, Interview.status == "proposed",
                Interview.id != confirmed.id, Interview.candidate_note.is_(None))
        )
    ).scalars().all()
    boards = await panels(db, [confirmed.id, *(o.id for o in proposed)])
    here = people_on(confirmed, boards[confirmed.id])
    for other in proposed:
        shared = [p.name for p in people_on(other, boards[other.id]) if any(p.same_as(q) for q in here)]
        if not shared:
            continue
        overlapped = any(iv.overlaps(s, other.duration_minutes, confirmed.confirmed_start, confirmed.duration_minutes)
                         for s in iv.slot_starts(other))
        if not overlapped or await _open_slots(db, other):
            continue
        db.add(AttentionItem(
            organization_id=other.organization_id, hiring_goal_id=other.hiring_goal_id, application_id=other.application_id,
            priority="attention", reason="interview_times_taken", status=AttentionStatus.OPEN.value,
            context={"kind": "interview_times", "title": "Offer other interview times",
                     "description": f"{join_names(shared)} {'is' if len(shared) == 1 else 'are'} now booked at every time you offered. Reschedule with new times.",
                     "interview_id": str(other.id)},
        ))


async def _create_interview(db, repo, app: CandidateApplication, payload: InterviewIn, principal,
                            previous: Interview | None = None) -> tuple[Interview, list[CandidateMessage], list[str], list[InterviewPanelist]]:
    tz = iv.validate_timezone(payload.timezone)
    slots = iv.validate_slots(payload.slots, tz)
    minutes = iv.validate_duration(payload.duration_minutes)
    user_id, name, email = await _resolve_interviewer(db, repo, payload)
    lead = Person(name, email, user_id)
    others = await _resolve_panel(db, repo, payload, lead)
    everyone = [lead, *others]
    cand, goal, org = await _context(db, app)
    if payload.plan_step and find_step(goal.interview_plan, payload.plan_step) is None:
        raise DomainError("unknown_round", "That round is no longer in the interview plan. Reload and try again.", 422)
    if cand is None or cand.pii_cleared_at is not None:
        raise DomainError("erased", "This candidate's data was erased.", 409)
    interview = Interview(
        id=uuid4(),
        organization_id=app.organization_id,
        application_id=app.id,
        hiring_goal_id=app.hiring_goal_id,
        previous_interview_id=previous.id if previous else None,
        status="draft",
        interview_type=payload.interview_type.strip(),
        interviewer_user_id=user_id,
        interviewer_name=name,
        interviewer_email=email,
        duration_minutes=minutes,
        timezone=tz.key,
        location=(payload.location or "").strip() or None,
        meeting_url=(payload.meeting_url or "").strip() or None,
        proposed_slots=[{"start": s.isoformat()} for s in slots],
        auto_feedback_request=payload.auto_feedback_request if payload.auto_feedback_request is not None
        else (previous.auto_feedback_request if previous else True),
        plan_step=payload.plan_step or (previous.plan_step if previous else None),
        created_by_user_id=principal.user_id,
    )
    db.add(interview)
    await db.flush()
    board = [InterviewPanelist(id=uuid4(), organization_id=app.organization_id, interview_id=interview.id, user_id=p.user_id,
                               name=p.name, email=p.email, created_at=_now() + timedelta(microseconds=n))
             for n, p in enumerate(others)]
    db.add_all(board)
    with_whom = join_names([p.name for p in everyone])
    msgs: list[CandidateMessage] = []
    if (cand.email or "").strip():
        # An earlier interview of the same kind was cancelled after its invitation went out.
        invited_before = (await db.execute(select(CandidateMessage.id).join(Interview, Interview.id == CandidateMessage.interview_id).where(
            CandidateMessage.application_id == app.id, CandidateMessage.kind == cm.MessageKind.INTERVIEW_INVITATION.value,
            CandidateMessage.status.not_in(("draft", "cancelled")), Interview.interview_type == interview.interview_type).limit(1))).first() is not None
        subject, body = cm.invitation_draft(
            candidate_name=cand.name, role_title=goal.title, organization=org.name, company=client_words(goal), sender=_label(principal),
            interview_type=interview.interview_type, rescheduled=previous is not None, applied=came_to_us(app),
            asked=previous is not None and bool(previous.candidate_note) and previous.confirmed_start is None,
            instead_of=iv.day_of(previous.confirmed_start, previous.timezone) if previous and previous.confirmed_start else None,
            invited_before=invited_before,
        )
        msgs.append(_new_message(
            app, kind=cm.MessageKind.INTERVIEW_INVITATION.value, cand=cand, subject=subject, body=body,
            principal=principal, interview_id=interview.id, fixed_block=iv.invitation_block(interview, with_whom=with_whom, replaces=previous),
        ))
        # B-06: shown beside the invitation, and sent later only if approved too.
        for kind, (subject, body) in cm.followup_drafts(
            candidate_name=cand.name, role_title=goal.title, organization=org.name, company=client_words(goal), sender=_label(principal),
            interview_type=interview.interview_type).items():
            msgs.append(_new_message(
                app, kind=kind, cand=cand, subject=subject, body=body, principal=principal, interview_id=interview.id,
                fixed_block=iv.details_block(interview, with_whom)))
        db.add_all(msgs)
    warnings = await _conflicts(db, repo, slots=slots, minutes=minutes, people=everyone,
                                exclude=(previous.id,) if previous else ())
    for p in everyone:
        warnings += await _calendar_warnings(db, app.organization_id, p.user_id, p.name if others else None, slots, minutes)
    db.add(_event(
        app, "New Interview Times Drafted" if previous else "Interview Drafted",
        f"{_label(principal)} offered {len(slots)} time{'s' if len(slots) != 1 else ''} for {iv.a_spoken(interview.interview_type)} "
        f"with {with_whom}. Nothing is sent until you approve the invitation"
        + (", and the current interview stands until then." if previous else "."),
        {"interview_id": str(interview.id), "previous_interview_id": str(previous.id) if previous else None},
        actor="recruiter",
    ))
    await db.flush()
    return interview, msgs, warnings, board


async def _created_out(db, interview: Interview, msgs: list[CandidateMessage], warnings: list[str], board) -> dict[str, Any]:
    shown = [(await _message_out(db, m)).model_dump() for m in msgs]
    return {
        "interview": _interview_out(interview, msgs, board),
        "invitation": shown[0] if shown else None,
        "followups": shown[1:],
        "warnings": warnings,
    }


async def _one_interview(db, interview: Interview) -> dict[str, Any]:
    msgs = await _messages_for(db, [interview.id])
    board = await panels(db, [interview.id])
    return _interview_out(interview, msgs.get(interview.id, []), board[interview.id])


@router.get("/applications/{application_id}/interviews")
async def list_interviews(application_id: UUID, db: DbDep, repo: RepoDep) -> list[dict[str, Any]]:
    app = await _app(repo, application_id)
    rows = (
        await db.execute(
            select(Interview)
            .where(Interview.application_id == app.id, Interview.organization_id == repo.organization_id)
            .order_by(Interview.created_at.desc())
        )
    ).scalars().all()
    msgs = await _messages_for(db, [i.id for i in rows])
    boards = await panels(db, [i.id for i in rows])
    return [_interview_out(i, msgs.get(i.id, []), boards[i.id]) for i in rows]


@router.post("/applications/{application_id}/interviews", status_code=201)
async def create_interview(application_id: UUID, payload: InterviewIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    app = await _app(repo, application_id)
    interview, msgs, warnings, board = await _create_interview(db, repo, app, payload, principal)
    await db.commit()
    return await _created_out(
        db, interview, msgs, warnings + ([] if msgs else ["There is no email address for this candidate, so no invitation can be sent. "
                                                      "Agree a time another way and record it."]), board)


class ConfirmIn(BaseModel):
    slot_start: str


def _match_slot(interview: Interview, value: str) -> datetime:
    try:
        wanted = datetime.fromisoformat(value)
    except ValueError as exc:
        raise DomainError("invalid_slot", "Not a date and time.", 422) from exc
    if wanted.tzinfo is None:
        raise DomainError("invalid_slot", "The time must include its offset.", 422)
    for s in iv.slot_starts(interview):
        if s == wanted:
            return s
    raise DomainError("unknown_slot", "That time was not offered.", 422)


async def _after_confirm(db, arq_pool, interview: Interview, due: list[CandidateMessage]) -> None:
    """Calendar, the approved confirmation, and the workspace's own notices."""
    await _enqueue_calendar(arq_pool, interview)
    ok = {m.id: await _enqueue(arq_pool, m.id, message_job_id(m.id)) for m in due}
    await _record_queue(db, list(ok), ok)
    try:
        await arq_pool.enqueue_job("notify_interview_confirmed", interview.id,
                                   _job_id=f"interview-confirmed:{interview.id}:{interview.confirmed_start.isoformat()}")
    except Exception:
        logger.exception("interview_confirm_notice_enqueue_failed", interview_id=str(interview.id))


@router.post("/interviews/{interview_id}/confirm")
async def recruiter_confirm(interview_id: UUID, payload: ConfirmIn, db: DbDep, repo: RepoDep, principal: PrincipalDep,
                            arq_pool: ArqDep) -> dict[str, Any]:
    """The recruiter records a time agreed with the candidate (offered times only)."""
    interview = await _locked_interview(db, repo, interview_id)
    iv.check_transition(interview.status, "confirmed")
    start = _match_slot(interview, payload.slot_start)
    await _lock_confirmations(db, interview.organization_id)
    clash = await _conflicts(db, repo, slots=[start], minutes=interview.duration_minutes,
                             people=await interviewers(db, interview),
                             exclude=(interview.id, interview.previous_interview_id))
    if clash:
        raise HTTPException(status_code=409, detail=f"{clash[0]} Offer another time, or reschedule the other interview first.")
    if interview.status == "draft":
        # Agreed outside Recruiter AI: the unsent invitation is no longer needed.
        await closing.cancel_unsent(db, interview.id, cm.MessageKind.INTERVIEW_INVITATION.value, principal.user_id)
    interview.status, interview.confirmed_start = "confirmed", start
    interview.confirmed_via, interview.confirmed_at, interview.updated_at = "recruiter", _now(), _now()
    _calendar_after_confirm(interview)
    replaced = await closing.release_replaced(db, interview, principal.user_id)
    await db.flush()
    await closing.settle_times_request(db, interview, principal.user_id, "time agreed")
    await _flag_interviews_left_without_times(db, interview)
    app = await db.get(CandidateApplication, interview.application_id)
    db.add(_event(app, "Interview Confirmed",
                  f"{_label(principal)} recorded the time: {iv.format_slot(start, interview.timezone, interview.duration_minutes)}.",
                  {"interview_id": str(interview.id), "via": "recruiter"}, actor="recruiter"))
    due = await _release_followups(db, interview)
    await db.commit()
    if replaced is not None:
        await _after_end(arq_pool, replaced)
    await _after_confirm(db, arq_pool, interview, due)
    return await _one_interview(db, interview)


@router.post("/interviews/{interview_id}/complete")
async def complete_interview(interview_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    interview = await _locked_interview(db, repo, interview_id)
    iv.check_transition(interview.status, "completed")
    if interview.confirmed_start is None or interview.confirmed_start > _now():
        raise HTTPException(status_code=409, detail="An interview can be marked done only after it has started.")
    interview.status, interview.updated_at = "completed", _now()
    app = await db.get(CandidateApplication, interview.application_id)
    db.add(_event(app, "Interview Completed", f"{_label(principal)} marked the {iv.spoken(interview.interview_type)} as done.",
                  {"interview_id": str(interview.id)}, actor="recruiter"))
    await db.commit()
    return await _one_interview(db, interview)


class AutoFeedbackIn(BaseModel):
    enabled: bool


@router.put("/interviews/{interview_id}/auto-feedback")
async def set_auto_feedback(interview_id: UUID, payload: AutoFeedbackIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    """Whether Recruiter AI asks this interviewer for feedback when the interview ends (B-04)."""
    interview = await _locked_interview(db, repo, interview_id)
    interview.auto_feedback_request, interview.updated_at = payload.enabled, _now()
    await db.commit()
    return await _one_interview(db, interview)


class CancelIn(BaseModel):
    reason: str = Field(default="", max_length=500)


async def _cancel_and_draft_note(db: DbDep, interview: Interview, principal: PrincipalDep) -> CandidateMessage | None:
    """Cancel an interview. If an invitation may have reached the candidate, a
    cancellation note is DRAFTED (never sent)."""
    reached = await closing.may_have_reached(db, interview)
    await closing.close_interview(db, interview, "cancelled", principal.user_id)
    if not reached:
        return None
    app = await db.get(CandidateApplication, interview.application_id)
    if app is None:
        return None
    cand, goal, org = await _context(db, app)
    if cand is None or not (cand.email or "").strip() or cand.pii_cleared_at is not None:
        return None
    when = iv.format_slot(interview.confirmed_start, interview.timezone) if interview.confirmed_start else None
    decision = await _current_decision(db, app)
    subject, body = cm.cancellation_draft(candidate_name=cand.name, role_title=goal.title, organization=org.name, company=client_words(goal),
                                          sender=_label(principal), when=when, standing=standing_action(decision),
                                          interview_type=interview.interview_type)
    msg = _new_message(app, kind=cm.MessageKind.INTERVIEW_CANCELLATION.value, cand=cand, subject=subject, body=body,
                       principal=principal, interview_id=interview.id)
    db.add(msg)
    return msg


async def _refuse_if_delivery_unknown(db: DbDep, new: Interview) -> None:
    if await closing.may_have_reached(db, new):
        raise HTTPException(status_code=409, detail="New times were emailed, and it isn't known whether they arrived. "
                                                    "Say whether that email was delivered first.")


async def _withdraw_replacement(db: DbDep, old: Interview, principal: PrincipalDep) -> None:
    """New times drafted for this interview, and not sent, are withdrawn."""
    while (new := await closing.open_replacement(db, old)) is not None:
        await _refuse_if_delivery_unknown(db, new)
        await closing.close_interview(db, new, "cancelled", principal.user_id)
        await db.flush()


@router.post("/interviews/{interview_id}/cancel")
async def cancel_interview(interview_id: UUID, payload: CancelIn, db: DbDep, repo: RepoDep, principal: PrincipalDep,
                           arq_pool: ArqDep) -> dict[str, Any]:
    interview = await _locked_interview(db, repo, interview_id)
    iv.check_transition(interview.status, "cancelled")
    await _withdraw_replacement(db, interview, principal)
    stands = await closing.standing_original(db, interview)
    if stands is not None:
        await _refuse_if_delivery_unknown(db, interview)
    interview.status_reason = payload.reason.strip() or None
    note = await _cancel_and_draft_note(db, interview, principal)
    app = await db.get(CandidateApplication, interview.application_id)
    db.add(_event(app, "Interview Cancelled",
                  (f"{_label(principal)} withdrew the new times. The interview they would have replaced still stands." if stands
                   else f"{_label(principal)} cancelled the {iv.spoken(interview.interview_type)}.")
                  + (" The candidate had the invitation; a cancellation email is drafted for your approval." if note else ""),
                  {"interview_id": str(interview.id)}, actor="recruiter"))
    await db.commit()
    await _after_end(arq_pool, interview)
    return {
        "interview": await _one_interview(db, interview),
        "cancellation_draft": (await _message_out(db, note)).model_dump() if note else None,
    }


@router.post("/interviews/{interview_id}/reschedule", status_code=201)
async def reschedule_interview(interview_id: UUID, payload: InterviewIn, db: DbDep, repo: RepoDep,
                               principal: PrincipalDep) -> dict[str, Any]:
    """Draft new times. The interview stands until they are approved and sent."""
    old = await _locked_interview(db, repo, interview_id)
    iv.check_transition(old.status, "rescheduled")
    app = await db.get(CandidateApplication, old.application_id)
    # These times never reached the candidate, so what they have is the one before.
    original = await closing.standing_original(db, old, lock=True)
    if original is not None:
        await _refuse_if_delivery_unknown(db, old)
        await closing.close_interview(db, old, "cancelled", principal.user_id)
        old = original
    await _withdraw_replacement(db, old, principal)
    new, msgs, warnings, board = await _create_interview(db, repo, app, payload, principal, previous=old)
    await db.commit()
    return await _created_out(db, new, msgs, warnings, board)


@router.post("/interviews/{interview_id}/correct", status_code=201)
async def correct_interview_draft(interview_id: UUID, payload: InterviewIn, db: DbDep, repo: RepoDep,
                                  principal: PrincipalDep) -> dict[str, Any]:
    """Change a draft nobody has been sent. Its emails are written again from the new details."""
    draft = await _locked_interview(db, repo, interview_id)
    if draft.status != "draft" or any(m.status != cm.MessageStatus.DRAFT.value for m in await closing.invitations(db, draft.id)):
        raise HTTPException(status_code=409, detail="This invitation has already been approved. Reschedule or cancel the interview instead.")
    app = await repo.get_application(draft.application_id)
    if app is None:
        raise NotFoundError("Application not found")
    original = await closing.standing_original(db, draft, lock=True)
    await closing.close_interview(db, draft, "cancelled", principal.user_id)
    draft.status_reason = "Corrected before it was sent."
    await db.flush()
    new, msgs, warnings, board = await _create_interview(db, repo, app, payload, principal, previous=original)
    await db.commit()
    return await _created_out(db, new, msgs, warnings, board)


class PlanIn(BaseModel):
    steps: list[PlanStepIn] = Field(max_length=MAX_STEPS)


async def _plan_out(repo: TenantRepository, goal: HiringGoal) -> dict[str, Any]:
    reqs = await repo.current_requirements(goal)
    names = {str(r.stable_id): r.name for r in reqs}

    def out(step: dict[str, Any]) -> dict[str, Any]:
        covers = [c for c in step["covers"] if c in names]  # a requirement since removed drops out
        return {**step, "covers": covers, "covers_names": [names[c] for c in covers]}

    return {
        "steps": [out(s) for s in goal.interview_plan or []], "suggested": [out(s) for s in suggest(list(reqs))],
        "requirements": [{"stable_id": str(r.stable_id), "name": r.name, "importance": r.importance} for r in reqs],
    }


@router.get("/hiring-goals/{hiring_goal_id}/interview-plan")
async def get_interview_plan(hiring_goal_id: UUID, repo: RepoDep) -> dict[str, Any]:
    """The role's rounds (B-07), and a starting point made from its criteria."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    return await _plan_out(repo, goal)


@router.put("/hiring-goals/{hiring_goal_id}/interview-plan")
async def save_interview_plan(hiring_goal_id: UUID, payload: PlanIn, db: DbDep, repo: RepoDep) -> dict[str, Any]:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    for step in payload.steps:
        if step.interviewer_user_id is not None:
            _, step.interviewer_name, step.interviewer_email = await _resolve_interviewer(
                db, repo, InterviewIn.model_construct(interviewer_user_id=step.interviewer_user_id))
    goal.interview_plan = clean_steps(payload.steps, {r.stable_id for r in await repo.current_requirements(goal)})
    goal.updated_at = _now()
    await db.commit()
    return await _plan_out(repo, goal)


def _ics_for(interview: Interview, role_title: str, organization: str, with_whom: str) -> str:
    return iv.to_ics(iv.IcsEvent(
        uid=f"{interview.id}@recruiter-ai",
        start=interview.confirmed_start,
        minutes=interview.duration_minutes,
        summary=f"{iv.spoken(interview.interview_type, lower=False)}: {role_title} ({organization})",
        location=interview.meeting_url or interview.location,
        description=f"With {with_whom}.",
    ))


@router.get("/interviews/{interview_id}/calendar.ics")
async def interview_ics(interview_id: UUID, db: DbDep, repo: RepoDep) -> Response:
    interview = (
        await db.execute(select(Interview).where(Interview.id == interview_id, Interview.organization_id == repo.organization_id))
    ).scalar_one_or_none()
    if interview is None or interview.status != "confirmed" or interview.confirmed_start is None:
        raise NotFoundError("No confirmed interview")
    goal = await db.get(HiringGoal, interview.hiring_goal_id)
    org = await db.get(Organization, interview.organization_id)
    return Response(_ics_for(interview, goal.title, client_words(goal) or org.name, join_names([p.name for p in await interviewers(db, interview)])), media_type="text/calendar",
                    headers={"Content-Disposition": 'attachment; filename="interview.ics"'})


# ---------------------------------------------------- candidate interview link


async def _by_token(db, token: str) -> tuple[CandidateMessage, Interview]:
    msg = (
        await db.execute(select(CandidateMessage).where(CandidateMessage.link_token_hash == cm.hash_link_token(token)))
    ).scalar_one_or_none()
    # A link works only for an invitation a recruiter approved and that was released.
    if msg is None or msg.kind != cm.MessageKind.INTERVIEW_INVITATION.value or not cm.may_reach_candidate(msg):
        raise HTTPException(status_code=404, detail="Invitation not found")
    interview = await db.get(Interview, msg.interview_id)
    if interview is None:
        raise HTTPException(status_code=404, detail="Invitation not found")
    # A booked interview stays reachable until it happens, however far off it is.
    upcoming = interview.status == "confirmed" and interview.confirmed_start is not None and interview.confirmed_start > _now()
    if iv.link_expired(msg.sent_at or msg.sending_started_at) and not upcoming:
        raise HTTPException(status_code=410, detail="This link has expired. Please contact the hiring team.")
    return msg, interview


async def _public_view(db, interview: Interview, cand: Candidate | None, goal: HiringGoal, org: Organization) -> dict[str, Any]:
    available = await _open_slots(db, interview)
    status_text = {
        "proposed": "Choose a time below.",
        "confirmed": "Your interview is confirmed.",
        "completed": "This interview has taken place.",
        "cancelled": "This interview was cancelled. The hiring team will be in touch.",
        "rescheduled": "These times were replaced. Please use the newest email from the hiring team.",
    }.get(interview.status, "This invitation is not active.")
    if interview.status == "proposed" and interview.candidate_note:
        status_text = "Waiting for new times."
    elif interview.status == "proposed" and not available:
        status_text = "The times we offered are no longer available. Tell us when you are free and the hiring team will send new ones."
    return {
        "candidate_name": cm.first_name(cand.name) if cand and (cand.name or "").strip() else None,
        "role_title": goal.title,
        "organization_name": org.name,
        "company_name": client_words(goal) or org.name,
        "interview_type": interview.interview_type,
        "interviewer_name": join_names([p.name for p in await interviewers(db, interview)]),
        "duration_minutes": interview.duration_minutes,
        "timezone": interview.timezone,
        "status": interview.status,
        "status_text": status_text,
        "slots": [{"start": _iso(s), "label": iv.format_slot(s, interview.timezone, interview.duration_minutes)} for s in available],
        "confirmed_start": _iso(interview.confirmed_start),
        "confirmed_label": iv.format_slot(interview.confirmed_start, interview.timezone, interview.duration_minutes)
        if interview.confirmed_start else None,
        "location": interview.location,
        "meeting_url": interview.meeting_url if interview.status == "confirmed" else None,
        "can_respond": interview.status == "proposed" and not interview.candidate_note,
        "said_none_work": bool(interview.candidate_note) and interview.status == "proposed",
    }


@public_router.get("/i/{token}")
async def public_interview(token: str, db: DbDep) -> dict[str, Any]:
    _, interview = await _by_token(db, token)
    app = await db.get(CandidateApplication, interview.application_id)
    cand, goal, org = await _context(db, app)
    return await _public_view(db, interview, cand, goal, org)


class PublicResponseIn(BaseModel):
    slot_start: str | None = None
    none_work: bool = False
    note: str = Field(default="", max_length=1000)


@public_router.post("/i/{token}")
async def public_interview_respond(token: str, payload: PublicResponseIn, request: Request, db: DbDep, arq_pool: ArqDep) -> dict[str, Any]:
    await ratelimit.enforce(request, ratelimit.INTERVIEW_PER_TOKEN, token)
    await ratelimit.enforce(request, ratelimit.APPLY_PER_IP, ratelimit.client_ip(request))
    msg, interview = await _by_token(db, token)
    interview = await db.get(Interview, interview.id, with_for_update=True, populate_existing=True)
    replaced = None
    app = await db.get(CandidateApplication, interview.application_id)
    if interview.status == "confirmed" and payload.slot_start:
        try:
            if _match_slot(interview, payload.slot_start) == interview.confirmed_start:
                cand, goal, org = await _context(db, app)
                return await _public_view(db, interview, cand, goal, org)  # same answer twice: idempotent
        except DomainError:
            pass
    if interview.status != "proposed":
        raise HTTPException(status_code=409, detail="This invitation is no longer open. Please contact the hiring team.")
    if payload.none_work:
        interview.candidate_note = payload.note.strip() or "None of the offered times work."
        interview.updated_at = _now()
        db.add(_event(app, "Candidate Asked for Other Times", "None of the offered times work for the candidate.",
                      {"interview_id": str(interview.id)}, actor="candidate"))
        db.add(AttentionItem(
            organization_id=app.organization_id, hiring_goal_id=app.hiring_goal_id, application_id=app.id,
            priority="attention", reason="interview_times_declined", status=AttentionStatus.OPEN.value,
            context={"kind": "interview_times", "title": "Offer other interview times",
                     "description": "None of the offered times work for the candidate. Reschedule with new times.",
                     "interview_id": str(interview.id)},
        ))
    else:
        if not payload.slot_start:
            raise HTTPException(status_code=422, detail="Choose a time.")
        start = _match_slot(interview, payload.slot_start)
        if start <= _now():
            raise HTTPException(status_code=409, detail="That time has passed. Choose another.")
        await _lock_confirmations(db, interview.organization_id)
        if start not in await _open_slots(db, interview):
            raise HTTPException(status_code=409, detail="That time is no longer available. Please choose another.")
        iv.check_transition(interview.status, "confirmed")
        interview.status, interview.confirmed_start = "confirmed", start
        interview.confirmed_via, interview.confirmed_at, interview.updated_at = "candidate", _now(), _now()
        _calendar_after_confirm(interview)
        # They answered the new times, so those arrived, whatever the email provider said.
        replaced = await closing.release_replaced(db, interview, None)
        await db.flush()
        await _flag_interviews_left_without_times(db, interview)
        db.add(_event(app, "Interview Confirmed",
                      f"The candidate chose {iv.format_slot(start, interview.timezone, interview.duration_minutes)}.",
                      {"interview_id": str(interview.id), "via": "candidate"}, actor="candidate"))
    due = await _release_followups(db, interview) if interview.status == "confirmed" else []
    await db.commit()
    if replaced is not None:
        await _after_end(arq_pool, replaced)
    if interview.status == "confirmed":
        await _after_confirm(db, arq_pool, interview, due)
    cand, goal, org = await _context(db, app)
    return await _public_view(db, interview, cand, goal, org)


@public_router.get("/i/{token}/calendar.ics")
async def public_interview_ics(token: str, db: DbDep) -> Response:
    _, interview = await _by_token(db, token)
    if interview.status != "confirmed" or interview.confirmed_start is None:
        raise HTTPException(status_code=404, detail="No confirmed interview")
    goal = await db.get(HiringGoal, interview.hiring_goal_id)
    org = await db.get(Organization, interview.organization_id)
    return Response(_ics_for(interview, goal.title, client_words(goal) or org.name, join_names([p.name for p in await interviewers(db, interview)])), media_type="text/calendar",
                    headers={"Content-Disposition": 'attachment; filename="interview.ics"'})


# ================================================================ feedback


class RatingIn(BaseModel):
    requirement_id: UUID | None = None
    name: str = Field(min_length=1, max_length=200)
    rating: int | None = Field(default=None, ge=1, le=4)
    note: str = Field(default="", max_length=1000)


class FeedbackIn(BaseModel):
    interview_id: UUID | None = None
    interviewer_name: str | None = Field(default=None, max_length=120)
    interview_type: str = Field(min_length=2, max_length=80)
    interview_date: str | None = None
    ratings: list[RatingIn] = Field(default_factory=list, max_length=40)
    strengths: str = Field(default="", max_length=5000)
    concerns: str = Field(default="", max_length=5000)
    observations: str = Field(default="", max_length=10000)
    recommendation: Literal["strongly_recommend", "recommend", "neutral", "do_not_recommend"] | None = None
    comments: str = Field(default="", max_length=5000)
    submit: bool = False


def _feedback_out(f: InterviewFeedback, viewer_id: UUID, author_label: str | None) -> dict[str, Any]:
    return {
        "id": str(f.id),
        "application_id": str(f.application_id),
        "interview_id": str(f.interview_id) if f.interview_id else None,
        "status": f.status,
        "interviewer_name": f.interviewer_name,
        "interview_type": f.interview_type,
        "interview_date": f.interview_date,
        "ratings": f.ratings,
        "strengths": f.strengths,
        "concerns": f.concerns,
        "observations": f.observations,
        "recommendation": f.recommendation,
        "comments": f.comments,
        # D31: feedback an outside interviewer wrote through a link is theirs, not the requester's.
        "source": "external_link" if f.source == "external_link" else "interviewer_entered",
        "reviewer_email": f.reviewer_email if f.source == "external_link" else None,
        "entered_by": f"{f.interviewer_name} (through a feedback link)" if f.source == "external_link" else author_label,
        "entered_on_behalf": f.source != "external_link"
        and bool(f.interviewer_user_id is None or f.interviewer_user_id != f.author_user_id),
        "is_mine": f.author_user_id == viewer_id,
        "submitted_at": _iso(f.submitted_at),
        "updated_at": _iso(f.updated_at),
    }


async def _apply_feedback(db, repo, f: InterviewFeedback, payload: FeedbackIn, principal, app: CandidateApplication) -> None:
    if payload.interview_id is not None:
        interview = (
            await db.execute(select(Interview).where(Interview.id == payload.interview_id,
                                                     Interview.organization_id == repo.organization_id))
        ).scalar_one_or_none()
        if interview is None or interview.application_id != app.id:
            raise DomainError("wrong_interview", "That interview belongs to another candidate.", 422)
        f.interview_id = interview.id
        f.interviewer_name = (payload.interviewer_name or "").strip() or interview.interviewer_name
        f.interviewer_user_id = interview.interviewer_user_id
    else:
        f.interview_id = None
        name = (payload.interviewer_name or "").strip()
        f.interviewer_name = name or _label(principal)
        f.interviewer_user_id = principal.user_id if not name or name == _label(principal) else None
    f.interview_type = payload.interview_type.strip()
    f.interview_date = iv.valid_iso_date(payload.interview_date)
    goal = await db.get(HiringGoal, app.hiring_goal_id)
    req_ids = {str(r.id) for r in await repo.current_requirements(goal)}
    ratings = []
    for r in payload.ratings:
        if r.requirement_id is not None and str(r.requirement_id) not in req_ids:
            raise DomainError("unknown_requirement", f"{r.name} is not a current requirement of this search.", 422)
        ratings.append({"requirement_id": str(r.requirement_id) if r.requirement_id else None, "name": r.name.strip(),
                        "rating": r.rating, "note": r.note.strip()})
    f.ratings = ratings
    f.strengths, f.concerns = payload.strengths.strip(), payload.concerns.strip()
    f.observations, f.comments = payload.observations.strip(), payload.comments.strip()
    f.recommendation = payload.recommendation
    f.updated_at = _now()


def _submit(f: InterviewFeedback, app: CandidateApplication, db, principal) -> None:
    if f.recommendation not in RECOMMENDATIONS:
        raise DomainError("recommendation_required", "Choose an overall recommendation before submitting.", 422)
    if not (f.strengths or f.concerns or f.observations or any(r.get("rating") for r in f.ratings)):
        raise DomainError("feedback_empty", "Add at least one rating, strength, concern or observation.", 422)
    f.status, f.submitted_at = "submitted", _now()
    db.add(_event(app, "Interview Feedback Submitted",
                  f"{f.interviewer_name}'s {f.interview_type} feedback was submitted by {_label(principal)}.",
                  {"feedback_id": str(f.id), "recommendation": f.recommendation}, actor="recruiter"))


async def _labels(db, ids) -> dict[UUID, str]:
    out = {}
    for uid in set(ids):
        out[uid] = await _user_label(db, uid) or "A teammate"
    return out


@router.get("/applications/{application_id}/feedback")
async def list_feedback(application_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> list[dict[str, Any]]:
    app = await _app(repo, application_id)
    rows = (
        await db.execute(
            select(InterviewFeedback)
            .where(InterviewFeedback.application_id == app.id, InterviewFeedback.organization_id == repo.organization_id)
            .order_by(InterviewFeedback.created_at.desc())
        )
    ).scalars().all()
    # A draft is the author's alone until submitted.
    visible = [f for f in rows if f.status == "submitted" or f.author_user_id == principal.user_id]
    labels = await _labels(db, [f.author_user_id for f in visible])
    return [_feedback_out(f, principal.user_id, labels.get(f.author_user_id)) for f in visible]


@router.post("/applications/{application_id}/feedback", status_code=201)
async def create_feedback(application_id: UUID, payload: FeedbackIn, db: DbDep, repo: RepoDep, principal: PrincipalDep,
                          arq_pool: ArqDep) -> dict[str, Any]:
    app = await _app(repo, application_id)
    f = InterviewFeedback(
        id=uuid4(), organization_id=app.organization_id, application_id=app.id, hiring_goal_id=app.hiring_goal_id,
        status="draft", author_user_id=principal.user_id, interviewer_name="", interview_type="",
    )
    await _apply_feedback(db, repo, f, payload, principal, app)
    db.add(f)
    await db.flush()
    if payload.submit:
        _submit(f, app, db, principal)
    await db.commit()
    if payload.submit:
        await _rejudge_after(arq_pool, f)
    return _feedback_out(f, principal.user_id, _label(principal))


async def _rejudge_after(arq_pool, f: InterviewFeedback) -> None:
    """G1 (D76): submitted feedback is a trigger to read the candidate again.
    The Twin's read may change; nothing is sent and nobody is moved."""
    from recruiter_ai.twin.interview_rejudge import queue_rejudgment

    await queue_rejudgment(arq_pool, f.application_id, "interview_feedback", f.id)


async def _own_draft(db, repo, feedback_id: UUID, principal) -> InterviewFeedback:
    f = (
        await db.execute(
            select(InterviewFeedback)
            .where(InterviewFeedback.id == feedback_id, InterviewFeedback.organization_id == repo.organization_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if f is None or (f.status == "draft" and f.author_user_id != principal.user_id):
        raise NotFoundError("Feedback not found")
    if f.author_user_id != principal.user_id:
        raise HTTPException(status_code=403, detail="Only the person who wrote this feedback can change it.")
    if f.status != "draft":
        raise HTTPException(status_code=409, detail="Submitted feedback cannot be changed. Add a note instead.")
    return f


@router.put("/feedback/{feedback_id}")
async def update_feedback(feedback_id: UUID, payload: FeedbackIn, db: DbDep, repo: RepoDep, principal: PrincipalDep,
                          arq_pool: ArqDep) -> dict[str, Any]:
    f = await _own_draft(db, repo, feedback_id, principal)
    app = await db.get(CandidateApplication, f.application_id)
    await _apply_feedback(db, repo, f, payload, principal, app)
    if payload.submit:
        _submit(f, app, db, principal)
    await db.commit()
    if payload.submit:
        await _rejudge_after(arq_pool, f)
    return _feedback_out(f, principal.user_id, _label(principal))


@router.delete("/feedback/{feedback_id}", status_code=204)
async def discard_feedback(feedback_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> Response:
    f = await _own_draft(db, repo, feedback_id, principal)
    await db.delete(f)
    await db.commit()
    return Response(status_code=204)


async def assessment_for(db, repo: TenantRepository, app: CandidateApplication) -> dict[str, Any]:
    goal = await db.get(HiringGoal, app.hiring_goal_id)
    reqs, same_as = await current_with_aliases(repo, goal)
    latest = await repo.get_latest_evaluation(app.id)
    judgments = await repo.get_judgments(app.id, evaluation_id=latest.id if latest else None)
    feedback = (
        await db.execute(
            select(InterviewFeedback).where(
                InterviewFeedback.application_id == app.id, InterviewFeedback.organization_id == repo.organization_id,
                InterviewFeedback.status == "submitted",
            ).order_by(InterviewFeedback.submitted_at)
        )
    ).scalars().all()
    decision = await _current_decision(db, app)
    out = consolidate(list(feedback), reqs, resume_states(judgments, same_as), same_as).as_dict()
    out["recruiter_decision"] = None
    if decision is not None and decision.created_by.startswith("recruiter"):
        out["recruiter_decision"] = {
            "action": decision.next_action.removeprefix("recruiter_"),
            "reason": decision.reason,
            "at": _iso(decision.created_at),
            "source_label": "Your decision. I don't change it.",
        }
    return out


@router.get("/applications/{application_id}/interview-assessment")
async def interview_assessment(application_id: UUID, db: DbDep, repo: RepoDep) -> dict[str, Any]:
    app = await _app(repo, application_id)
    return await assessment_for(db, repo, app)


# ================================================================ notes


class NoteIn(BaseModel):
    interview_id: UUID | None = None
    kind: Literal["note", "transcript"] = "note"
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=200_000)


class NoteEditIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=200_000)


async def _note_out(db, n: InterviewNote) -> dict[str, Any]:
    transcript: dict[str, Any] = {}
    if n.kind == "transcript":
        from recruiter_ai.intelligence import interview_brief
        from recruiter_ai.intelligence.transcript import parse, speakers

        cand = await db.get(Candidate, (await db.get(CandidateApplication, n.application_id)).candidate_id)
        people = speakers(parse(n.body))
        b = (await db.execute(select(InterviewBrief).where(InterviewBrief.note_id == n.id))).scalar_one_or_none()
        transcript = {
            "speakers": people,
            # Offered only when the name in the file is exactly theirs; the recruiter decides (never guessed).
            "likely_candidate": next((p["name"] for p in people if p["name"].lower() == (cand.name or "").strip().lower()), None),
            "candidate_speaker": n.candidate_speaker, "consent_confirmed": n.consent_confirmed_at is not None,
            "brief": {
                "id": str(b.id), "status": b.status, "error": b.error, "content": b.content or None, "updated_at": _iso(b.updated_at),
                "outdated": bool(b.content) and b.content.get("text_hash") != interview_brief.text_hash(n.body),
            } if b else None,
        }
    return {
        **transcript,
        "id": str(n.id),
        "application_id": str(n.application_id),
        "interview_id": str(n.interview_id) if n.interview_id else None,
        "kind": n.kind,
        "source": n.source,
        "source_label": "Uploaded file" if n.source == "uploaded" else "Written by a teammate",
        "title": n.title,
        "body": n.body,
        "file_name": n.file_name,
        "created_by": await _user_label(db, n.created_by_user_id),
        "updated_by": await _user_label(db, n.updated_by_user_id),
        "created_at": _iso(n.created_at),
        "updated_at": _iso(n.updated_at),
    }


async def _check_interview(db, repo, app: CandidateApplication, interview_id: UUID | None) -> None:
    if interview_id is None:
        return
    interview = (
        await db.execute(select(Interview).where(Interview.id == interview_id, Interview.organization_id == repo.organization_id))
    ).scalar_one_or_none()
    if interview is None or interview.application_id != app.id:
        raise DomainError("wrong_interview", "That interview belongs to another candidate.", 422)


@router.get("/applications/{application_id}/notes")
async def list_notes(application_id: UUID, db: DbDep, repo: RepoDep) -> list[dict[str, Any]]:
    app = await _app(repo, application_id)
    rows = (
        await db.execute(
            select(InterviewNote)
            .where(InterviewNote.application_id == app.id, InterviewNote.organization_id == repo.organization_id)
            .order_by(InterviewNote.created_at.desc())
        )
    ).scalars().all()
    return [await _note_out(db, n) for n in rows]


@router.post("/applications/{application_id}/notes", status_code=201)
async def create_note(application_id: UUID, payload: NoteIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    app = await _app(repo, application_id)
    await _check_interview(db, repo, app, payload.interview_id)
    n = InterviewNote(
        id=uuid4(), organization_id=app.organization_id, application_id=app.id, interview_id=payload.interview_id,
        kind=payload.kind, source="interviewer_entered", title=payload.title.strip(), body=payload.body.strip(),
        created_by_user_id=principal.user_id,
    )
    db.add(n)
    db.add(_event(app, "Interview Note Added", f"{_label(principal)} added a {payload.kind}: {n.title}.", {"note_id": str(n.id)}, actor="recruiter"))
    await db.commit()
    return await _note_out(db, n)


@router.post("/applications/{application_id}/notes/upload", status_code=201)
async def upload_transcript(
    application_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep,
    file: UploadFile = File(...), title: str = Form(default=""), interview_id: str = Form(default=""),
    consent_confirmed: bool = Form(default=False),
) -> dict[str, Any]:
    app = await _app(repo, application_id)
    iid = None
    if interview_id.strip():
        try:
            iid = UUID(interview_id.strip())
        except ValueError as exc:
            raise DomainError("wrong_interview", "Unknown interview.", 422) from exc
    await _check_interview(db, repo, app, iid)
    name = (file.filename or "transcript.txt").strip()
    if not name.lower().endswith(TRANSCRIPT_EXTENSIONS):
        raise HTTPException(status_code=415, detail="Upload a text transcript (.txt, .vtt, .srt or .md).")
    raw = await file.read(MAX_TRANSCRIPT_BYTES + 1)
    if len(raw) > MAX_TRANSCRIPT_BYTES:
        raise HTTPException(status_code=413, detail="The transcript is larger than 1 MB.")
    if b"\x00" in raw:
        raise HTTPException(status_code=415, detail="That file is not plain text.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=415, detail="The transcript must be UTF-8 text.") from exc
    if not text.strip():
        raise HTTPException(status_code=422, detail="The file is empty.")
    n = InterviewNote(
        id=uuid4(), organization_id=app.organization_id, application_id=app.id, interview_id=iid, kind="transcript",
        source="uploaded", title=title.strip()[:200] or name[:200], body=text, file_name=name[:255],
        created_by_user_id=principal.user_id, consent_confirmed_by=principal.user_id if consent_confirmed else None,
        consent_confirmed_at=_now() if consent_confirmed else None,
    )
    db.add(n)
    db.add(_event(app, "Interview Transcript Uploaded", f"{_label(principal)} uploaded {name}.", {"note_id": str(n.id)}, actor="recruiter"))
    await db.commit()
    return await _note_out(db, n)


class BriefIn(BaseModel):
    candidate_speaker: str = Field(min_length=1, max_length=120)
    consent_confirmed: bool = False


@router.post("/notes/{note_id}/brief", status_code=202)
async def ask_for_brief(note_id: UUID, payload: BriefIn, db: DbDep, repo: RepoDep, principal: PrincipalDep, arq_pool: ArqDep) -> dict[str, Any]:
    """Read a transcript for what it shows (B-10). The recruiter says which
    speaker is the candidate and that everyone agreed to the recording."""
    from recruiter_ai.intelligence.interview_brief import BRIEF_TASK, brief_job_id
    from recruiter_ai.intelligence.transcript import parse, speakers

    n = (await db.execute(select(InterviewNote).where(
        InterviewNote.id == note_id, InterviewNote.organization_id == repo.organization_id).with_for_update())).scalar_one_or_none()
    if n is None or n.kind != "transcript":
        raise NotFoundError("Transcript not found")
    names = [p["name"] for p in speakers(parse(n.body))]
    if not names:
        raise DomainError("no_speakers", "This transcript doesn't say who is speaking. Add names, like “Asha: …”, and try again.", 422)
    if payload.candidate_speaker not in names:
        raise DomainError("unknown_speaker", "Choose the candidate from the speakers in the transcript.", 422)
    if n.consent_confirmed_at is None:
        if not payload.consent_confirmed:
            raise DomainError("consent_needed", "Confirm that everyone agreed to the recording first.", 422)
        n.consent_confirmed_by, n.consent_confirmed_at = principal.user_id, _now()
    n.candidate_speaker = payload.candidate_speaker
    app = await db.get(CandidateApplication, n.application_id)
    b = (await db.execute(select(InterviewBrief).where(InterviewBrief.note_id == n.id).with_for_update())).scalar_one_or_none()
    if b is None:
        b = InterviewBrief(id=uuid4(), organization_id=n.organization_id, application_id=n.application_id,
                           hiring_goal_id=app.hiring_goal_id, note_id=n.id, requested_by_user_id=principal.user_id, content={})
        db.add(b)
    b.status, b.attempts, b.error, b.interview_id, b.updated_at = "queued", 0, None, n.interview_id, _now()
    await db.flush()
    job_id = brief_job_id(b)
    await db.commit()
    try:
        await arq_pool.enqueue_job(BRIEF_TASK, b.id, _job_id=job_id)
    except Exception:
        logger.exception("interview_brief_enqueue_failed", brief_id=str(b.id))  # `requeue_stuck_briefs` finds it
    return await _note_out(db, n)


@router.patch("/notes/{note_id}")
async def edit_note(note_id: UUID, payload: NoteEditIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    n = (
        await db.execute(
            select(InterviewNote).where(InterviewNote.id == note_id, InterviewNote.organization_id == repo.organization_id).with_for_update()
        )
    ).scalar_one_or_none()
    if n is None:
        raise NotFoundError("Note not found")
    n.title, n.body = payload.title.strip(), payload.body.strip()
    n.updated_by_user_id, n.updated_at = principal.user_id, _now()
    app = await db.get(CandidateApplication, n.application_id)
    db.add(_event(app, "Interview Note Edited", f"{_label(principal)} edited {n.title}.", {"note_id": str(n.id)}, actor="recruiter"))
    await db.commit()
    return await _note_out(db, n)
