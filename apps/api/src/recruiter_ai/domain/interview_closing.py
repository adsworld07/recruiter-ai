"""Ending an interview, and replacing one with new times (D26).

Drafting new times changes nothing: the interview, its calendar event and the
candidate's link stand until the new times have reached the candidate, or one of
them is confirmed. Only then is the old interview closed as "rescheduled".
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain import interviews as iv
from recruiter_ai.domain.enums import AttentionStatus
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.journey import CandidateMessage, Interview, InterviewFeedbackRequest

INVITATION = cm.MessageKind.INTERVIEW_INVITATION.value
STANDING = ("proposed", "confirmed")


def _now() -> datetime:
    return datetime.now(UTC)


async def invitations(session: AsyncSession, interview_id: UUID) -> list[CandidateMessage]:
    return list((await session.execute(select(CandidateMessage).where(
        CandidateMessage.interview_id == interview_id, CandidateMessage.kind == INVITATION,
        CandidateMessage.status != cm.MessageStatus.CANCELLED.value))).scalars())


async def may_have_reached(session: AsyncSession, interview: Interview) -> bool:
    return any(cm.may_reach_candidate(m) for m in await invitations(session, interview.id))


async def cancel_unsent(session: AsyncSession, interview_id: UUID, kind: str, user_id: UUID | None) -> None:
    for m in (
        await session.execute(
            select(CandidateMessage)
            .where(CandidateMessage.interview_id == interview_id, CandidateMessage.kind == kind,
                   CandidateMessage.status.in_(tuple(cm.CANCELLABLE)))
            .with_for_update()
        )
    ).scalars():
        m.status, m.cancelled_by_user_id, m.cancelled_at, m.updated_at = (
            cm.MessageStatus.CANCELLED.value, user_id, _now(), _now()
        )


async def settle_times_request(session: AsyncSession, interview: Interview, user_id: UUID | None, how: str) -> None:
    """"Offer other interview times" is answered once the interview moves on."""
    for item in (
        await session.execute(
            select(AttentionItem).where(
                AttentionItem.application_id == interview.application_id, AttentionItem.status == AttentionStatus.OPEN.value)
        )
    ).scalars():
        context = item.context or {}
        if context.get("kind") == "interview_times" and context.get("interview_id") == str(interview.id):
            item.status = AttentionStatus.RESOLVED.value
            item.context = {**context, "resolved_by_user_id": str(user_id) if user_id else None,
                            "resolved_at": _now().isoformat(), "resolution": how}


async def close_interview(session: AsyncSession, interview: Interview, target: str, user_id: UUID | None) -> None:
    """Cancel or supersede: unsent emails are withdrawn, feedback requests closed,
    and its calendar event is owed a removal (D28; the worker does it)."""
    for kind in (INVITATION, *cm.FOLLOWUPS):
        await cancel_unsent(session, interview.id, kind, user_id)
    interview.status, interview.updated_at = target, _now()
    await settle_times_request(session, interview, user_id, f"interview {target}")
    if interview.calendar_event_id:
        interview.calendar_sync_state, interview.calendar_sync_attempts = "remove_pending", 0
    elif interview.calendar_sync_state in ("pending", "failed", "needs_reconnect", "not_connected"):
        interview.calendar_sync_state = "none"
    await session.execute(
        update(InterviewFeedbackRequest)
        .where(InterviewFeedbackRequest.interview_id == interview.id, InterviewFeedbackRequest.status == "open")
        .values(status="cancelled", cancelled_at=_now()))


# ------------------------------------------------------------- replacements


async def standing_original(session: AsyncSession, new: Interview, *, lock: bool = False) -> Interview | None:
    """The interview these new times would replace, while it still stands."""
    if new.previous_interview_id is None:
        return None
    old = await session.get(Interview, new.previous_interview_id, with_for_update=lock, populate_existing=lock)
    return old if old is not None and old.status in STANDING else None


async def open_replacement(session: AsyncSession, old: Interview) -> Interview | None:
    """New times for this interview that have not taken its place yet."""
    found: Interview | None = (await session.execute(
        select(Interview).where(Interview.previous_interview_id == old.id, Interview.status.in_(("draft", "proposed")))
        .order_by(Interview.created_at.desc()).limit(1).with_for_update())).scalar_one_or_none()
    return found


async def why_not_replaceable(session: AsyncSession, new: Interview) -> str | None:
    """None when these new times may still go out."""
    if new.previous_interview_id is None:
        return None
    old = await session.get(Interview, new.previous_interview_id)
    if old is None:
        return None
    why = iv.overtaken(created_at=new.created_at, status=old.status, confirmed_at=old.confirmed_at,
                       start=old.confirmed_start, now=_now())
    if why is None:
        return None
    when = iv.format_slot(old.confirmed_start, old.timezone) if old.confirmed_start else "then"
    return {
        "done": "The interview these times replace has already taken place.",
        "chosen": f"A time was agreed since you drafted this: {when}. Reschedule again if it still has to change.",
        "started": f"The interview on {when} has started since you drafted this.",
    }[why]


async def release_replaced(session: AsyncSession, new: Interview, user_id: UUID | None) -> Interview | None:
    """The new times have taken over: close the interview they replace. Safe to repeat."""
    old = await standing_original(session, new, lock=True)
    if old is None:
        return None
    await close_interview(session, old, "rescheduled", user_id)
    return old
