"""Keep each interview's calendar event in step with the interview (D28).

One reconcile function, run when an interview is confirmed, cancelled,
rescheduled or erased, and again by a sweep for anything still owed:

    confirmed, upcoming, no event   -> create it on the owner's calendar
    remove_pending with an event    -> remove it (cancel, reschedule, erasure)

The owner is the interviewer if they connected a calendar, otherwise the
recruiter who scheduled it. Attendees are workspace people only, never the
candidate: the candidate already has the time from Recruiter AI, and every email a
candidate receives is one a recruiter approved (D26).

Creation is idempotent on a key derived from the interview id, so a retry
after an uncertain answer cannot create a second event. A revoked connection
becomes a "Needs you" item instead of a silent failure.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.calendar import service
from recruiter_ai.calendar.availability import busy_overlaps
from recruiter_ai.calendar.providers import CalendarAuthError, CalendarError, CalendarUncertain, EventSpec, provider_for
from recruiter_ai.domain.enums import AttentionStatus
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.calendar import CalendarConnection
from recruiter_ai.domain.interview_people import interviewers, join_names
from recruiter_ai.domain.interviews import format_slot, spoken
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import Interview
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.models.user import User
from recruiter_ai.infra.settings import Settings, get_settings

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 8
OWED = ("pending", "failed", "remove_pending")


def event_key(interview_id: UUID) -> str:
    return f"recruiter-ai-interview-{interview_id}"


def _now() -> datetime:
    return datetime.now(UTC)


async def _owner(session, interview: Interview) -> tuple[CalendarConnection | None, CalendarConnection | None]:
    """(active owner, a connection that needs reconnecting) in owner order."""
    stale = None
    for user_id in (interview.interviewer_user_id, interview.created_by_user_id):
        if user_id is None:
            continue
        conn = await service.connection_for(session, interview.organization_id, user_id)
        if conn is not None and conn.status == "active":
            return conn, None
        if conn is not None and stale is None:
            stale = conn
    return None, stale


async def _needs_reconnect(session, interview: Interview, conn: CalendarConnection) -> str:
    already = interview.calendar_sync_state == "needs_reconnect"
    interview.calendar_sync_state = "needs_reconnect"
    interview.calendar_owner_user_id = conn.user_id
    interview.calendar_sync_detail = "The calendar connection stopped working. Reconnect it in Settings → Calendar."
    if not already:
        session.add(_attention(
            interview, "calendar_reconnect", "Reconnect your calendar",
            "The interview could not be added to the calendar because the connection stopped working. "
            "Reconnect it in Settings → Calendar; the interview is added once it works again.",
        ))
    return "needs_reconnect"


def _timeline(interview: Interview, title: str, why: str, *, actor: str) -> TimelineEvent:
    return TimelineEvent(
        organization_id=interview.organization_id,
        application_id=interview.application_id,
        twin_run_id=None,
        title=title,
        why=why,
        event_data={"interview_id": str(interview.id)},
        sort_key=int(_now().timestamp()),
        actor=actor,
    )


def _attention(interview: Interview, kind: str, title: str, description: str) -> AttentionItem:
    return AttentionItem(
        organization_id=interview.organization_id,
        hiring_goal_id=interview.hiring_goal_id,
        application_id=interview.application_id,
        priority="attention",
        reason=kind,
        status=AttentionStatus.OPEN.value,
        context={"kind": kind, "title": title, "description": description, "interview_id": str(interview.id)},
    )


async def _spec(session, interview: Interview, owner: CalendarConnection, settings: Settings) -> EventSpec:
    app = await session.get(CandidateApplication, interview.application_id)
    cand = await session.get(Candidate, app.candidate_id) if app else None
    goal = await session.get(HiringGoal, interview.hiring_goal_id)
    org = await session.get(Organization, interview.organization_id)
    creator = await session.get(User, interview.created_by_user_id)
    people = await interviewers(session, interview)
    who = cand.name if cand and cand.name and not cand.pii_cleared_at else "Candidate"
    where = interview.meeting_url or interview.location
    link = f"{settings.app_url.rstrip('/')}/applications/{interview.application_id}"
    lines = [
        f"{spoken(interview.interview_type, lower=False)} with {who} for {goal.title if goal else 'the role'}"
        + (f" at {(goal.client_name if goal else None) or org.name}." if org else "."),
        f"Interviewer{'s' if len(people) > 1 else ''}: {join_names([p.name for p in people])}.",
        f"When: {format_slot(interview.confirmed_start, interview.timezone, interview.duration_minutes)}",
    ]
    if where:
        lines.append(f"Where: {where}")
    # A client or guest has no account: their own link is in Recruiter AI's email to them.
    if all(p.user_id for p in people):
        lines.append(f"Candidate profile and evidence: {link}")
    lines += [
        "",
        "Added by Recruiter AI. The candidate chose this time in Recruiter AI and is not on this invitation.",
    ]
    attendees = {
        e.strip().lower()
        for e in (*(p.email for p in people), creator.email if creator else None)
        if e and e.strip() and e.strip().lower() != owner.account_email.strip().lower()
    }
    return EventSpec(
        key=event_key(interview.id),
        summary=f"Interview: {who} ({interview.interview_type}, {goal.title if goal else 'role'})",
        description="\n".join(lines),
        start=interview.confirmed_start,
        end=interview.confirmed_start + timedelta(minutes=interview.duration_minutes),
        attendees=sorted(attendees),
        location=where,
        timezone=interview.timezone,
    )


async def reconcile_interview(session_factory, interview_id: UUID, settings: Settings | None = None) -> str:
    """Bring one interview's calendar event in line. Returns the new state."""
    settings = settings or get_settings()
    async with session_factory() as session:
        interview = (
            await session.execute(
                select(Interview).where(Interview.id == interview_id).with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if interview is None:
            return "missing"
        state = interview.calendar_sync_state
        try:
            if interview.calendar_event_id and interview.status in ("cancelled", "rescheduled"):
                state = await _remove(session, interview, settings)
            elif state == "remove_pending":
                state = await _remove(session, interview, settings)
            elif state in ("pending", "failed", "needs_reconnect", "not_connected"):
                state = await _create(session, interview, settings)
        finally:
            await session.commit()
        return state


async def _create(session, interview: Interview, settings: Settings) -> str:
    upcoming = interview.confirmed_start is not None and interview.confirmed_start > _now()
    if interview.status != "confirmed" or not upcoming:
        interview.calendar_sync_state = "none"
        return "none"
    if interview.calendar_event_id:
        interview.calendar_sync_state = "created"
        return "created"
    owner, stale = await _owner(session, interview)
    if owner is None and stale is not None:
        return await _needs_reconnect(session, interview, stale)
    if owner is None:
        interview.calendar_sync_state = "not_connected"
        interview.calendar_sync_detail = "Nobody on this interview has a connected calendar."
        return "not_connected"
    interview.calendar_sync_attempts += 1
    try:
        provider, token = await service.access_token(session, owner, settings)
        clash = False
        try:
            busy = await provider.busy(
                token, account_email=owner.account_email, start=interview.confirmed_start,
                end=interview.confirmed_start + timedelta(minutes=interview.duration_minutes),
            )
            clash = busy_overlaps(busy, interview.confirmed_start, interview.duration_minutes)
        except CalendarError:
            pass  # the event still goes in; a clash check is a courtesy
        spec = await _spec(session, interview, owner, settings)
        event_id = await provider.create_event(token, spec)
    except CalendarAuthError:
        return await _needs_reconnect(session, interview, owner)
    except (CalendarError, CalendarUncertain) as exc:
        interview.calendar_sync_state = "failed"
        interview.calendar_sync_detail = str(exc)
        if interview.calendar_sync_attempts >= MAX_ATTEMPTS:
            session.add(_attention(
                interview, "calendar_failed", "Interview not on the calendar",
                "Recruiter AI could not add this interview to the calendar after several tries. "
                "Add it by hand, or download the calendar file from the interview.",
            ))
        logger.warning("calendar_create_failed interview=%s attempt=%s", interview.id, interview.calendar_sync_attempts)
        return "failed"
    interview.calendar_sync_state = "created"
    interview.calendar_owner_user_id = owner.user_id
    interview.calendar_provider = owner.provider
    interview.calendar_event_id = event_id
    interview.calendar_sync_detail = None
    interview.calendar_synced_at = _now()
    session.add(_timeline(
        interview, "Added to Calendar",
        f"The interview was added to {owner.account_email}'s {provider.label}."
        + (" It overlaps something already on that calendar." if clash else ""),
        actor="system",
    ))
    if clash:
        session.add(_attention(
            interview, "calendar_clash", "Interview time clashes",
            f"The time the candidate chose overlaps something already on {owner.account_email}'s calendar.",
        ))
    return "created"


async def _remove(session, interview: Interview, settings: Settings) -> str:
    if not interview.calendar_event_id:
        interview.calendar_sync_state = "removed" if interview.calendar_provider else "none"
        return interview.calendar_sync_state
    conn = (
        await service.connection_for(session, interview.organization_id, interview.calendar_owner_user_id)
        if interview.calendar_owner_user_id else None
    )
    if conn is None or conn.provider != interview.calendar_provider:
        interview.calendar_sync_state = "removed"
        interview.calendar_sync_detail = (
            "The calendar was disconnected, so Recruiter AI could not remove the event. Remove it by hand."
        )
        interview.calendar_event_id = None
        return "removed"
    interview.calendar_sync_attempts += 1
    try:
        provider, token = await service.access_token(session, conn, settings)
        await provider.delete_event(token, interview.calendar_event_id)
    except CalendarAuthError:
        interview.calendar_sync_state = "needs_reconnect"
        interview.calendar_sync_detail = "Reconnect the calendar so Recruiter AI can remove this event."
        return "needs_reconnect"
    except (CalendarError, CalendarUncertain) as exc:
        interview.calendar_sync_detail = str(exc)
        if interview.calendar_sync_attempts >= MAX_ATTEMPTS:
            interview.calendar_sync_state = "failed"
            session.add(_attention(
                interview, "calendar_failed", "Remove the interview from the calendar",
                "Recruiter AI could not remove a cancelled interview from the calendar. Remove it by hand.",
            ))
        return interview.calendar_sync_state
    interview.calendar_sync_state = "removed"
    interview.calendar_event_id = None
    interview.calendar_sync_detail = None
    interview.calendar_synced_at = _now()
    session.add(_timeline(interview, "Removed from Calendar", "The interview's calendar event was removed.", actor="system"))
    return "removed"


async def resume_after_reconnect(session, organization_id: UUID, user_id: UUID) -> list[UUID]:
    """A reconnected calendar picks up what it owed. Returns interviews to sync."""
    candidates = (
        await session.execute(
            select(Interview).where(
                Interview.organization_id == organization_id,
                Interview.calendar_sync_state.in_(("needs_reconnect", "not_connected", "failed")),
                (Interview.interviewer_user_id == user_id)
                | (Interview.created_by_user_id == user_id)
                | (Interview.calendar_owner_user_id == user_id),
            )
        )
    ).scalars().all()
    rows = []
    for interview in candidates:
        if interview.calendar_event_id and interview.status in ("cancelled", "rescheduled"):
            interview.calendar_sync_state = "remove_pending"
        elif interview.status == "confirmed" and interview.confirmed_start and interview.confirmed_start > _now():
            interview.calendar_sync_state = "pending"
        else:
            continue
        interview.calendar_sync_attempts = 0
        rows.append(interview)
    for item in (
        await session.execute(
            select(AttentionItem).where(
                AttentionItem.organization_id == organization_id,
                AttentionItem.status == AttentionStatus.OPEN.value,
                AttentionItem.reason == "calendar_reconnect",
            )
        )
    ).scalars():
        if (item.context or {}).get("interview_id") in {str(i.id) for i in rows}:
            item.status = AttentionStatus.RESOLVED.value
    return [i.id for i in rows]


async def sweep(session_factory, settings: Settings | None = None) -> int:
    """Retry whatever is still owed (worker cron)."""
    async with session_factory() as session:
        ids = (
            await session.execute(
                select(Interview.id).where(
                    Interview.calendar_sync_state.in_(OWED),
                    Interview.calendar_sync_attempts < MAX_ATTEMPTS,
                ).limit(200)
            )
        ).scalars().all()
    for interview_id in ids:
        try:
            await reconcile_interview(session_factory, interview_id, settings)
        except Exception:
            logger.exception("calendar_reconcile_failed interview=%s", interview_id)
    return len(ids)


async def sync_interview_calendar(ctx: dict[str, Any], interview_id: UUID) -> None:
    await reconcile_interview(ctx["session_factory"], interview_id)


async def reconcile_calendar_events(ctx: dict[str, Any]) -> None:
    await sweep(ctx["session_factory"])


def provider_label(name: str | None) -> str | None:
    if not name:
        return None
    return {"google": "Google Calendar", "microsoft": "Microsoft Outlook"}.get(name, name)


__all__ = [
    "event_key",
    "provider_for",
    "provider_label",
    "reconcile_calendar_events",
    "reconcile_interview",
    "resume_after_reconnect",
    "sweep",
    "sync_interview_calendar",
]
