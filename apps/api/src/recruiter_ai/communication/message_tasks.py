"""Delivery of recruiter-approved candidate messages (D26).

The final authorization gate, same shape as `tasks.send_screening_email`:

Phase 1 (row lock): refuse unless APPROVED with a recorded approver, the
  recipient is still the candidate's address, the content hash still equals the
  approved hash, and the reason for the message still holds (the candidate is
  still "not progressing"; the interview is still proposed / cancelled).
  Commit SENDING before contacting the provider.
Phase 2: one provider call, outside the lock.
Phase 3: SENT / FAILED, or SENDING + delivery_uncertain (never retried
  automatically; a recruiter confirms the outcome).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.calendar.sync import reconcile_interview
from recruiter_ai.communication import emails
from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider
from recruiter_ai.communication.layout import PRIVATE_LINK, Email
from recruiter_ai.domain import interview_closing as closing
from recruiter_ai.domain.candidate_messages import (
    FOLLOWUPS,
    LINK_LABELS,
    REMINDER_GRACE,
    MessageKind,
    MessageStatus,
    candidate_email,
    content_hash,
    derive_interview_token,
    emails_match,
    hash_link_token,
    render_text,
)
from recruiter_ai.domain.duplicates import why_not_tell
from recruiter_ai.domain.interview_people import interviewers, join_names
from recruiter_ai.domain.interviews import CHOSEN_TIME, format_slot, slot_starts, spoken
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.journey import CandidateMessage, Interview
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.recruiter_decisions import ENDED, standing_action
from recruiter_ai.domain.role_closing import role_closed_still_holds
from recruiter_ai.infra.settings import get_settings

logger = logging.getLogger(__name__)

SEND_TASK = "send_candidate_message"

_SENT_TITLES = {
    MessageKind.REJECTION.value: "Rejection Email Sent",
    MessageKind.INTERVIEW_INVITATION.value: "Interview Invitation Sent",
    MessageKind.INTERVIEW_CANCELLATION.value: "Interview Cancellation Sent",
    MessageKind.GENERAL.value: "Message Sent to Candidate",
    MessageKind.APPLY_INVITATION.value: "Invitation to Apply Sent",
    MessageKind.INTERVIEW_CONFIRMATION.value: "Interview Confirmation Sent",
    MessageKind.INTERVIEW_REMINDER.value: "Interview Reminder Sent",
    MessageKind.ACKNOWLEDGEMENT.value: "Application Acknowledged",
    MessageKind.ROLE_CLOSED.value: "Told The Role Has Closed",
}
_KIND_LABEL = {
    MessageKind.REJECTION.value: "rejection email",
    MessageKind.INTERVIEW_INVITATION.value: "interview invitation",
    MessageKind.INTERVIEW_CANCELLATION.value: "cancellation email",
    MessageKind.GENERAL.value: "message",
    MessageKind.APPLY_INVITATION.value: "invitation to apply",
    MessageKind.INTERVIEW_CONFIRMATION.value: "interview confirmation",
    MessageKind.INTERVIEW_REMINDER.value: "interview reminder",
    MessageKind.ACKNOWLEDGEMENT.value: "acknowledgement",
    MessageKind.ROLE_CLOSED.value: "email saying the role has closed",
}


def message_job_id(message_id: UUID | str) -> str:
    return f"candidate-message:{message_id}"


def interview_link(message_id: UUID) -> str:
    return f"{get_settings().app_url.rstrip('/')}/i/{derive_interview_token(message_id)}"


async def _reason_still_holds(session, msg: CandidateMessage) -> str | None:
    """None when the message may still go; otherwise why it may not."""
    if msg.kind == MessageKind.REJECTION.value:
        app = await session.get(CandidateApplication, msg.application_id)
        decision = await session.get(Decision, app.current_decision_id) if app and app.current_decision_id else None
        if decision is None or decision.next_action != "recruiter_reject":
            return "The candidate is no longer marked as not progressing, so this rejection was not sent."
        return await why_not_tell(session, app)
    if msg.kind == MessageKind.ROLE_CLOSED.value:
        return await role_closed_still_holds(session, msg.application_id)
    if msg.kind in (MessageKind.GENERAL.value, MessageKind.ACKNOWLEDGEMENT.value):
        return None  # the approval of its exact text and recipient is the whole authority
    if msg.kind == MessageKind.APPLY_INVITATION.value:
        from recruiter_ai.sourcing.invitations import why_not_invitable

        app = await session.get(CandidateApplication, msg.application_id)
        if app is None:
            return "The application no longer exists."
        reason = await why_not_invitable(session, app)
        return f"{reason} The invitation was not sent." if reason else None
    interview = await session.get(Interview, msg.interview_id) if msg.interview_id else None
    if interview is None:
        return "The interview no longer exists."
    if msg.kind in FOLLOWUPS:
        app = await session.get(CandidateApplication, msg.application_id)
        decision = await session.get(Decision, app.current_decision_id) if app and app.current_decision_id else None
        if interview.status != "confirmed" or interview.confirmed_start not in slot_starts(interview):
            return f"The interview is {interview.status}, so this was not sent."
        if interview.confirmed_start <= datetime.now(UTC):
            return "The interview has already started, so this was not sent."
        if standing_action(decision) in ENDED:
            return "The candidate is no longer in the process, so this was not sent."
        return None
    if msg.kind == MessageKind.INTERVIEW_INVITATION.value and interview.status != "proposed":
        return f"The interview is {interview.status}, so this invitation was not sent."
    if msg.kind == MessageKind.INTERVIEW_INVITATION.value and (why := await closing.why_not_replaceable(session, interview)):
        return f"{why} This invitation was not sent."
    if msg.kind == MessageKind.INTERVIEW_CANCELLATION.value and interview.status != "cancelled":
        return "The interview is no longer cancelled, so this cancellation was not sent."
    return None


async def send_candidate_message(ctx: dict[str, Any], message_id: UUID) -> None:
    session_factory = ctx["session_factory"]
    provider = ctx.get("email_provider") or ResendEmailProvider(get_settings())

    # Phase 1: authorize and claim.
    async with session_factory() as session:
        msg = (
            await session.execute(select(CandidateMessage).where(CandidateMessage.id == message_id).with_for_update())
        ).scalar_one_or_none()
        if msg is None:
            logger.error("message_send_refused message=%s reason=not_found", message_id)
            return
        if msg.status != MessageStatus.APPROVED.value:
            logger.warning("message_send_refused message=%s reason=status_%s", message_id, msg.status)
            return
        if not (msg.approved_by_user_id and msg.approved_at and msg.approved_recipient_email and msg.approved_content_hash):
            logger.error("message_send_refused message=%s reason=no_recorded_approval", message_id)
            return
        app = await session.get(CandidateApplication, msg.application_id)
        cand = await session.get(Candidate, app.candidate_id) if app else None
        refusal: str | None = None
        if cand is None or cand.pii_cleared_at is not None:
            refusal = "The candidate's data was erased; nothing was sent."
        elif not emails_match(cand.email, msg.approved_recipient_email) or not emails_match(
            msg.recipient_email, msg.approved_recipient_email
        ):
            refusal = "The candidate's email changed after approval, so the approval no longer applies."
        elif content_hash(msg.subject, msg.body, msg.fixed_block) != msg.approved_content_hash:
            refusal = "The message changed after approval, so the approval no longer applies."
        else:
            refusal = await _reason_still_holds(session, msg)
        if refusal:
            # A reminder nobody needs any more is dropped, not a problem to chase.
            msg.status = (MessageStatus.CANCELLED if msg.kind in FOLLOWUPS else MessageStatus.FAILED).value
            msg.error_detail = refusal
            msg.updated_at = datetime.now(UTC)
            session.add(_event(msg, f"{_KIND_LABEL[msg.kind].capitalize()} not sent", refusal, actor="system"))
            await session.commit()
            logger.warning("message_send_refused message=%s reason=binding_mismatch", message_id)
            return

        link = None
        fixed_block = msg.fixed_block
        if msg.kind in FOLLOWUPS:
            # The one thing the approval left open: which of the approved times it is.
            interview = await session.get(Interview, msg.interview_id)
            when = format_slot(interview.confirmed_start, interview.timezone, interview.duration_minutes)
            fixed_block = fixed_block.replace(CHOSEN_TIME, when)
            invite = await _invitation_of(session, msg)
            if invite is not None and invite.status == MessageStatus.SENT.value:
                link = interview_link(invite.id)
        if msg.kind == MessageKind.INTERVIEW_INVITATION.value:
            link = interview_link(msg.id)
            msg.link_token_hash = hash_link_token(derive_interview_token(msg.id))
        elif msg.kind == MessageKind.APPLY_INVITATION.value:
            from recruiter_ai.domain.candidate_messages import derive_apply_token
            from recruiter_ai.sourcing.invitations import apply_link, public_job_for, source_platform_of

            pj = await public_job_for(session, app)
            link = apply_link(pj.slug, msg.id, source_platform_of(app))
            msg.link_token_hash = hash_link_token(derive_apply_token(msg.id))
        from recruiter_ai.communication.email import sender_name

        org = await session.get(Organization, msg.organization_id)
        email = candidate_email(kind=msg.kind, subject=msg.subject, body=msg.body, fixed_block=fixed_block, link=link,
                                organization=org.name if org else None, app_url=get_settings().app_url)
        args = {
            **email._asdict(),
            "from_name": sender_name(org.name if org else None),
            "to_email": msg.approved_recipient_email,
            "idempotency_key": msg.idempotency_key,
            "reply_to": msg.reply_to,
        }
        msg.status = MessageStatus.SENDING.value
        msg.sending_started_at = datetime.now(UTC)
        msg.delivery_uncertain = False
        msg.error_detail = None
        await session.commit()

    # Phase 2: one provider call.
    outcome = MessageStatus.SENT.value
    uncertain = False
    detail: str | None = None
    sent_id: str | None = None
    try:
        sent_id = await provider.send_email(**args)
    except EmailNotSent as exc:
        outcome, detail = MessageStatus.FAILED.value, str(exc)
    except EmailDeliveryUncertain as exc:
        outcome, uncertain = MessageStatus.SENDING.value, True
        detail = f"Delivery unconfirmed: {exc}. Check with the candidate before sending again."
    except Exception as exc:  # unknown failure mode: treat as uncertain
        logger.exception("message_send_unexpected_error message=%s", message_id)
        outcome, uncertain = MessageStatus.SENDING.value, True
        detail = f"Delivery unconfirmed: unexpected error ({type(exc).__name__})."

    # Phase 3: record.
    async with session_factory() as session:
        msg = (
            await session.execute(select(CandidateMessage).where(CandidateMessage.id == message_id).with_for_update())
        ).scalar_one()
        if uncertain and msg.status != MessageStatus.SENDING.value:
            await session.commit()  # a recruiter already resolved this attempt
            return
        msg.status = outcome
        msg.delivery_uncertain = uncertain
        msg.error_detail = detail
        msg.updated_at = datetime.now(UTC)
        label = _KIND_LABEL[msg.kind]
        replaced = None
        if outcome == MessageStatus.SENT.value:
            msg.sent_at = datetime.now(UTC)
            msg.provider_message_id = sent_id if isinstance(sent_id, str) else None
            if msg.kind == MessageKind.INTERVIEW_INVITATION.value:
                # The candidate has the new times now, so the interview they replace ends here.
                interview = await session.get(Interview, msg.interview_id)
                replaced = await closing.release_replaced(session, interview, msg.approved_by_user_id)
            session.add(_event(msg, _SENT_TITLES[msg.kind], f"The approved {label} was accepted by the email provider.", actor="system"))
        elif outcome == MessageStatus.FAILED.value:
            session.add(_event(msg, f"{label.capitalize()} not sent", "The email provider did not send it. You can retry.", actor="system"))
        else:
            session.add(_event(
                msg, f"{label.capitalize()}: delivery unconfirmed",
                "It is not known whether the email was sent. Confirm before sending again.",
                actor="system",
            ))
        replaced_id = replaced.id if replaced is not None else None
        had_time = replaced is not None and replaced.confirmed_start is not None
        await session.commit()
    logger.info("message_send_finished message=%s status=%s", message_id, outcome)
    if replaced_id is not None:
        try:
            await reconcile_interview(session_factory, replaced_id)  # take the old event off the calendar
        except Exception:
            logger.warning("calendar_remove_failed interview=%s", replaced_id)  # the sweep retries
        if had_time and ctx.get("redis") is not None:
            try:
                await ctx["redis"].enqueue_job("notify_interview_ended", replaced_id, _job_id=f"interview-ended:{replaced_id}")
            except Exception:
                logger.warning("interview_end_notice_enqueue_failed interview=%s", replaced_id)


def _event(msg: CandidateMessage, title: str, why: str, *, actor: str) -> TimelineEvent:
    now = datetime.now(UTC)
    return TimelineEvent(
        organization_id=msg.organization_id,
        application_id=msg.application_id,
        twin_run_id=None,
        title=title,
        why=why,
        event_data={"message_id": str(msg.id), "kind": msg.kind, "interview_id": str(msg.interview_id) if msg.interview_id else None},
        sort_key=int(now.timestamp()),
        actor=actor,
    )


async def words_sent(session, msg: CandidateMessage) -> str:
    """The text of a message as the candidate got it, link included (B-19)."""
    link, fixed = None, msg.fixed_block
    if msg.kind == MessageKind.INTERVIEW_INVITATION.value:
        link = interview_link(msg.id)
    elif msg.kind in FOLLOWUPS:
        interview = await session.get(Interview, msg.interview_id)
        fixed = fixed.replace(CHOSEN_TIME, format_slot(interview.confirmed_start, interview.timezone, interview.duration_minutes))
    return render_text(msg.body, fixed, link, LINK_LABELS.get(msg.kind, ""))


async def _invitation_of(session, msg: CandidateMessage) -> CandidateMessage | None:
    """The live invitation a confirmation or reminder follows."""
    found: CandidateMessage | None = (await session.execute(select(CandidateMessage).where(
        CandidateMessage.interview_id == msg.interview_id, CandidateMessage.kind == MessageKind.INTERVIEW_INVITATION.value,
        CandidateMessage.status != MessageStatus.CANCELLED.value).order_by(CandidateMessage.created_at.desc()).limit(1))).scalar_one_or_none()
    return found


async def preview_email(
    session, *, organization_id: UUID, kind: str, subject: str, body: str, fixed_block: str = "", msg: CandidateMessage | None = None
) -> Email:
    """What the candidate would get if these words were approved now: the sender's own
    renderer, with a placeholder where their private link will be. Sends nothing."""
    link = PRIVATE_LINK if kind in LINK_LABELS else None
    if msg is not None and kind in FOLLOWUPS:
        interview, invite = await session.get(Interview, msg.interview_id), await _invitation_of(session, msg)
        settled = interview is not None and interview.confirmed_start is not None
        if settled:
            fixed_block = fixed_block.replace(CHOSEN_TIME, format_slot(interview.confirmed_start, interview.timezone, interview.duration_minutes))
        if invite is None or (settled and invite.status != MessageStatus.SENT.value):
            link = None  # they were never sent the page, so the email has no link to it
    org = await session.get(Organization, organization_id)
    return candidate_email(kind=kind, subject=subject, body=body, fixed_block=fixed_block, link=link,
                           organization=org.name if org else None, app_url=get_settings().app_url)


async def send_due_reminders(ctx: dict[str, Any], now: datetime | None = None) -> None:
    """Approved interview reminders whose time has come (B-06). Safe to run twice:
    each send claims its message under a lock."""
    now = now or datetime.now(UTC)
    async with ctx["session_factory"]() as session:
        # B-08: acknowledgements the queue lost. A day later they'd only confuse.
        lost = list((await session.execute(select(CandidateMessage.id).where(
            CandidateMessage.kind == MessageKind.ACKNOWLEDGEMENT.value, CandidateMessage.status == MessageStatus.APPROVED.value,
            CandidateMessage.created_at.between(now - timedelta(days=1), now - timedelta(minutes=10))).limit(200))).scalars())
        rows = (await session.execute(
            select(CandidateMessage.id, CandidateMessage.send_at).where(
                CandidateMessage.kind == MessageKind.INTERVIEW_REMINDER.value,
                CandidateMessage.status == MessageStatus.APPROVED.value, CandidateMessage.queued_at.is_(None),
                CandidateMessage.send_at <= now).order_by(CandidateMessage.send_at).limit(200))).all()
    for message_id in lost:
        await send_candidate_message(ctx, message_id)
    for message_id, send_at in rows:
        if now - send_at > REMINDER_GRACE + timedelta(hours=12):
            # The worker was down: too close to the interview, or after it.
            async with ctx["session_factory"]() as session:
                msg = await session.get(CandidateMessage, message_id, with_for_update=True)
                if msg is not None and msg.status == MessageStatus.APPROVED.value:
                    msg.status, msg.error_detail = MessageStatus.CANCELLED.value, "It was too late to be useful, so it was not sent."
                    session.add(_event(msg, "Interview reminder not sent", msg.error_detail, actor="system"))
                    await session.commit()
            continue
        await send_candidate_message(ctx, message_id)


async def notify_interview_confirmed(ctx: dict[str, Any], interview_id: UUID) -> None:
    """Tell the workspace's side (never the candidate) that a time was confirmed.

    Each interviewer gets their own link (B-11): what to ask now, the feedback
    form later. The recruiter who offered the times hears when the candidate has
    picked one. Best effort: the confirmation is already recorded in Recruiter AI."""
    from recruiter_ai.communication import feedback_tasks
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.user import User

    session_factory = ctx["session_factory"]
    provider = ctx.get("email_provider") or ResendEmailProvider(get_settings())
    async with session_factory() as session:
        interview = await session.get(Interview, interview_id)
        if interview is None or interview.status != "confirmed" or interview.confirmed_start is None:
            return
        goal = await session.get(HiringGoal, interview.hiring_goal_id)
        app = await session.get(CandidateApplication, interview.application_id)
        cand = await session.get(Candidate, app.candidate_id) if app else None
        creator = await session.get(User, interview.created_by_user_id)
        org = await session.get(Organization, interview.organization_id)
        people = await interviewers(session, interview)
        when = format_slot(interview.confirmed_start, interview.timezone, interview.duration_minutes)
        who = (cand.name if cand and cand.name else "The candidate")
        where = interview.meeting_url or interview.location
        link = f"{get_settings().app_url.rstrip('/')}/applications/{interview.application_id}"
        stamp = interview.confirmed_start.isoformat()
        upcoming = interview.confirmed_start > datetime.now(UTC)
        chosen_by_candidate = interview.confirmed_via == "candidate"
    prepared: set[str] = set()
    if upcoming and interview.auto_feedback_request:
        prepared = await feedback_tasks.prepare(session_factory, get_settings(), interview_id, provider=provider)
    recipients = {p.address for p in people if p.address} - prepared if upcoming else set()
    booker = creator.email.strip().lower() if creator else None
    if chosen_by_candidate and booker:
        recipients.add(booker)
        recipients -= prepared
    about = {"app_url": get_settings().app_url, "candidate": who, "kind": spoken(interview.interview_type),
             "role": goal.title if goal else "the role", "when": when, "with_whom": join_names([p.name for p in people]), "where": where}
    # Someone outside the workspace has no account to open Recruiter AI with.
    members = {p.address for p in people if p.user_id} | ({booker} if booker else set())
    for to in sorted(recipients):
        email = emails.interview_chosen(**about, link=link) if to == booker and chosen_by_candidate else emails.interview_booked(
            **about, company=org.name if org else "The hiring team", link=link if to in members else None,
            booked_by=(creator.name or creator.email) if creator and to != booker else None)
        try:
            await provider.send_email(
                **email._asdict(), to_email=to,
                idempotency_key=f"interview-confirmed:{interview_id}:{stamp}:{to}",
                from_name=org.name if org else None, reply_to=creator.email if creator else None,
            )
        except Exception:
            logger.warning("interview_confirm_notice_failed interview=%s", interview_id)


async def notify_interview_ended(ctx: dict[str, Any], interview_id: UUID) -> None:
    """Tell the interviewers (never the candidate) that a time they were given no
    longer holds: cancelled, or moved. Best effort, like the confirmation."""
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.user import User

    provider = ctx.get("email_provider") or ResendEmailProvider(get_settings())
    async with ctx["session_factory"]() as session:
        old = await session.get(Interview, interview_id)
        if (old is None or old.status not in ("cancelled", "rescheduled") or old.confirmed_start is None
                or old.confirmed_start <= datetime.now(UTC)):
            return
        goal = await session.get(HiringGoal, old.hiring_goal_id)
        app = await session.get(CandidateApplication, old.application_id)
        cand = await session.get(Candidate, app.candidate_id) if app else None
        creator = await session.get(User, old.created_by_user_id)
        people = await interviewers(session, old)
        new = None
        if old.status == "rescheduled":
            new = (await session.execute(
                select(Interview).where(Interview.previous_interview_id == old.id,
                                        Interview.status.in_(("proposed", "confirmed")))
                .order_by(Interview.created_at.desc()).limit(1))).scalar_one_or_none()
        now_with = await interviewers(session, new) if new is not None else []
        org = await session.get(Organization, old.organization_id)
    who = cand.name if cand and cand.name else "The candidate"
    when = format_slot(old.confirmed_start, old.timezone, old.duration_minutes)
    about = {"app_url": get_settings().app_url, "company": org.name if org else "The hiring team", "candidate": who,
             "kind": spoken(old.interview_type), "role": goal.title if goal else "the role", "when": when}
    for person in {p.address: p for p in people if p.address}.values():
        about["interviewer"] = person.name
        if new is None:
            email = emails.interview_changed(**about, cancelled=True)
        elif not any(person.same_as(p) for p in now_with):
            email = emails.interview_changed(**about, new_with=join_names([p.name for p in now_with]))
        elif new.status == "confirmed" and new.confirmed_start is not None:
            email = emails.interview_changed(
                **about, new_when=format_slot(new.confirmed_start, new.timezone, new.duration_minutes), new_where=new.meeting_url or new.location)
        else:
            email = emails.interview_changed(**about)
        try:
            await provider.send_email(
                **email._asdict(), to_email=person.address,
                idempotency_key=f"interview-ended:{interview_id}:{person.address}",
                from_name=org.name if org else None, reply_to=creator.email if creator else None)
        except Exception:
            logger.warning("interview_end_notice_failed interview=%s", interview_id)
