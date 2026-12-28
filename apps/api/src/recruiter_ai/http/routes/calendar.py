"""Calendar connections and free-time suggestions (D28).

Every route is authenticated and scoped to the caller's workspace. A person
connects only their own calendar; teammates' calendars are used only for
busy times and only through interviews they are named on.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from recruiter_ai.calendar import availability, crypto, service
from recruiter_ai.calendar.providers import CalendarAuthError, CalendarError, configured_providers, provider_for
from recruiter_ai.calendar.sync import resume_after_reconnect
from recruiter_ai.domain import interviews as iv
from recruiter_ai.domain.models.calendar import DEFAULT_WORKING_HOURS, CalendarConnection
from recruiter_ai.domain.models.user import Membership, User
from recruiter_ai.domain.repositories import DomainError, NotFoundError
from recruiter_ai.http.deps import ArqDep, DbDep, PrincipalDep, RepoDep, SettingsDep
from recruiter_ai.infra import ratelimit

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/v1", tags=["calendar"])

PROVIDER_LABELS = {"google": "Google Calendar", "microsoft": "Microsoft Outlook"}


def _connection_out(conn: CalendarConnection | None) -> dict[str, Any] | None:
    if conn is None:
        return None
    return {
        "provider": conn.provider,
        "provider_label": PROVIDER_LABELS.get(conn.provider, conn.provider),
        "account_email": conn.account_email,
        "status": conn.status,
        "status_detail": conn.status_detail,
        "timezone": conn.timezone,
        "working_hours": conn.working_hours or DEFAULT_WORKING_HOURS,
        "connected_at": conn.created_at.isoformat() if conn.created_at else None,
    }


@router.get("/calendar")
async def calendar_status(db: DbDep, principal: PrincipalDep, settings: SettingsDep) -> dict[str, Any]:
    """My connection, which providers this workspace can use, and which
    teammates have a calendar connected (for choosing interviewers)."""
    mine = await service.connection_for(db, principal.organization_id, principal.user_id)
    rows = (
        await db.execute(
            select(User, CalendarConnection)
            .join(Membership, Membership.user_id == User.id)
            .outerjoin(
                CalendarConnection,
                (CalendarConnection.user_id == User.id)
                & (CalendarConnection.organization_id == principal.organization_id),
            )
            .where(Membership.organization_id == principal.organization_id)
            .order_by(User.name, User.email)
        )
    ).all()
    providers = configured_providers(settings)
    return {
        "providers": [{"id": p, "label": PROVIDER_LABELS[p]} for p in providers],
        "setup_needed": not providers,
        "connection": _connection_out(mine),
        "members": [
            {
                "user_id": str(user.id),
                "name": user.name or user.email,
                "email": user.email,
                "calendar": None if conn is None else {
                    "provider_label": PROVIDER_LABELS.get(conn.provider, conn.provider),
                    "status": conn.status,
                },
            }
            for user, conn in rows
        ],
    }


class ConnectIn(BaseModel):
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)


@router.post("/calendar/connect/{provider}")
async def start_connect(provider: str, payload: ConnectIn, principal: PrincipalDep, settings: SettingsDep) -> dict[str, str]:
    if provider not in configured_providers(settings):
        raise HTTPException(status_code=409, detail="Calendar connection isn't set up for this workspace yet.")
    tz = iv.validate_timezone(payload.timezone)
    state = service.make_state(
        settings, user_id=principal.user_id, organization_id=principal.organization_id, provider=provider, timezone=tz.key
    )
    parsed = service.read_state(settings, state)
    challenge = service.pkce_challenge(service.pkce_verifier(settings, parsed.nonce))
    url = provider_for(provider, settings).authorize_url(
        state=state, code_challenge=challenge, redirect_uri=service.redirect_uri(settings, provider)
    )
    return {"authorize_url": url}


def _back(settings, outcome: str, detail: str | None = None) -> RedirectResponse:
    query = {"tab": "calendar", "calendar": outcome}
    if detail:
        query["detail"] = detail
    return RedirectResponse(f"{settings.app_url.rstrip('/')}/settings?{urlencode(query)}", status_code=303)


@router.get("/calendar/oauth/{provider}/callback")
async def oauth_callback(
    provider: str,
    request: Request,
    db: DbDep,
    principal: PrincipalDep,
    settings: SettingsDep,
    arq_pool: ArqDep,
    state: str = "",
    code: str = "",
    error: str = "",
) -> RedirectResponse:
    parsed = service.read_state(settings, state)
    if (
        parsed is None
        or parsed.provider != provider
        or parsed.user_id != principal.user_id
        or parsed.organization_id != principal.organization_id
    ):
        # A link that expired, was tampered with, or belongs to someone else.
        return _back(settings, "error", "The connection request expired or did not match your sign-in. Try again.")
    if error or not code:
        return _back(settings, "cancelled", "The calendar was not connected.")
    calendar = provider_for(provider, settings)
    try:
        grant = await calendar.exchange_code(
            code=code,
            code_verifier=service.pkce_verifier(settings, parsed.nonce),
            redirect_uri=service.redirect_uri(settings, provider),
        )
        if not grant.refresh_token:
            return _back(settings, "error", "The provider did not grant ongoing access. Remove Recruiter AI from your "
                         "account's connected apps and connect again.")
        email = await calendar.account_email(grant.access_token)
    except (CalendarAuthError, CalendarError):
        logger.warning("calendar_connect_failed", provider=provider)
        return _back(settings, "error", "The calendar could not be connected. Try again.")

    conn = await service.connection_for(db, principal.organization_id, principal.user_id)
    now = datetime.now(UTC)
    if conn is None:
        conn = CalendarConnection(
            organization_id=principal.organization_id, user_id=principal.user_id,
            working_hours=dict(DEFAULT_WORKING_HOURS), timezone=parsed.timezone, created_at=now,
        )
        db.add(conn)
    conn.provider = provider
    conn.account_email = email
    conn.refresh_token_sealed = crypto.seal(grant.refresh_token, settings)
    conn.scopes = grant.scope or ""
    conn.status, conn.status_detail, conn.updated_at = "active", None, now
    await db.flush()
    owed = await resume_after_reconnect(db, principal.organization_id, principal.user_id)
    await db.commit()
    for interview_id in owed:
        try:
            await arq_pool.enqueue_job("sync_interview_calendar", interview_id)
        except Exception:
            logger.warning("calendar_resume_enqueue_failed", interview_id=str(interview_id))
    return _back(settings, "connected")


class ConnectionEditIn(BaseModel):
    timezone: str | None = Field(default=None, max_length=64)
    working_hours: dict[str, Any] | None = None


@router.patch("/calendar/connection")
async def edit_connection(payload: ConnectionEditIn, db: DbDep, principal: PrincipalDep) -> dict[str, Any]:
    conn = await service.connection_for(db, principal.organization_id, principal.user_id)
    if conn is None:
        raise NotFoundError("No calendar is connected")
    if payload.timezone is not None:
        conn.timezone = iv.validate_timezone(payload.timezone).key
    if payload.working_hours is not None:
        conn.working_hours = availability.validate_working_hours(payload.working_hours)
    conn.updated_at = datetime.now(UTC)
    await db.commit()
    return _connection_out(conn)


@router.delete("/calendar/connection")
async def disconnect(db: DbDep, principal: PrincipalDep, settings: SettingsDep) -> dict[str, str]:
    conn = await service.connection_for(db, principal.organization_id, principal.user_id)
    if conn is None:
        return {"message": "No calendar was connected."}
    try:
        await provider_for(conn.provider, settings).revoke(crypto.unseal(conn.refresh_token_sealed, settings))
    except Exception:
        logger.warning("calendar_revoke_failed", provider=conn.provider)
    await db.delete(conn)
    await db.commit()
    return {"message": "Disconnected. Interviews already on your calendar stay there."}


# ------------------------------------------------------------ free times


class FreeTimesIn(BaseModel):
    interviewer_user_ids: list[UUID] = Field(min_length=1, max_length=6)
    duration_minutes: int = 45
    timezone: str = Field(min_length=1, max_length=64)
    from_date: str | None = None  # YYYY-MM-DD in `timezone`; default today
    days: int = Field(default=7, ge=1, le=availability.MAX_RANGE_DAYS)


@router.post("/applications/{application_id}/interviews/free-times")
async def free_times(
    application_id: UUID,
    payload: FreeTimesIn,
    request: Request,
    db: DbDep,
    repo: RepoDep,
    principal: PrincipalDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    await ratelimit.enforce(request, ratelimit.CALENDAR_LOOKUPS_PER_USER, str(principal.user_id))
    if await repo.get_application(application_id) is None:
        raise NotFoundError("Application not found")
    tz = iv.validate_timezone(payload.timezone)
    minutes = iv.validate_duration(payload.duration_minutes)
    start_day = date.fromisoformat(iv.valid_iso_date(payload.from_date)) if payload.from_date else datetime.now(tz).date()
    range_start = datetime.combine(start_day, time(0, 0), tzinfo=tz).astimezone(UTC)
    range_end = range_start + timedelta(days=payload.days)

    members = {
        u.id: u
        for u in (
            await db.execute(
                select(User).join(Membership, Membership.user_id == User.id).where(
                    Membership.organization_id == principal.organization_id,
                    User.id.in_(payload.interviewer_user_ids),
                )
            )
        ).scalars()
    }
    if len(members) != len(set(payload.interviewer_user_ids)):
        raise DomainError("unknown_interviewer", "Every interviewer must be a member of this workspace.", 422)

    participants: list[availability.Participant] = []
    checked: list[str] = []
    not_connected: list[str] = []
    unreadable: list[dict[str, str]] = []
    for user_id in payload.interviewer_user_ids:
        user = members[user_id]
        label = user.name or user.email
        conn = await service.connection_for(db, principal.organization_id, user_id)
        if conn is None:
            not_connected.append(label)
            continue
        try:
            busy = await service.busy_for(db, conn, settings, range_start, range_end)
        except (CalendarAuthError, CalendarError) as exc:
            unreadable.append({"name": label, "reason": service.describe_error(exc)})
            continue
        checked.append(label)
        participants.append(availability.Participant(label, conn.timezone, conn.working_hours or DEFAULT_WORKING_HOURS, busy))
    await db.commit()  # a revoked grant is recorded as needing reconnect

    slots = availability.free_slots(
        participants, display_timezone=tz.key, duration_minutes=minutes,
        range_start=range_start, range_end=range_end, buffer_minutes=10,
    )
    at_night = not slots and bool(availability.free_slots(
        participants, display_timezone=tz.key, duration_minutes=minutes,
        range_start=range_start, range_end=range_end, buffer_minutes=10, limit=1, daytime_only=False,
    ))
    zone = ZoneInfo(tz.key)
    return {
        "slots": [
            {
                "start": s.isoformat(),
                "local": s.astimezone(zone).strftime("%Y-%m-%dT%H:%M"),
                "label": iv.format_slot(s, tz.key, minutes),
            }
            for s in slots
        ],
        "checked": checked,
        "not_connected": not_connected,
        "unreadable": unreadable,
        "message": _free_times_message(slots, checked, not_connected, unreadable, tz.key if at_night else None),
    }


def _free_times_message(slots, checked, not_connected, unreadable, night_in: str | None = None) -> str:
    if not checked:
        return "No interviewer's calendar could be read, so Recruiter AI can't suggest times. Offer times yourself."
    if night_in:
        place = night_in.split("/")[-1].replace("_", " ")
        return (f"{', '.join(checked)} {'is' if len(checked) == 1 else 'are'} only free when it isn't daytime in {place} "
                "(08:00 to 20:00). Type a time you have agreed, or choose another time zone.")
    parts = [f"Free for {', '.join(checked)}." if slots else f"No shared free time found for {', '.join(checked)} in this range."]
    if not_connected:
        parts.append(f"{', '.join(not_connected)} {'has' if len(not_connected) == 1 else 'have'} no calendar connected; check with them.")
    for u in unreadable:
        parts.append(f"{u['name']}'s calendar {u['reason']}.")
    return " ".join(parts)
