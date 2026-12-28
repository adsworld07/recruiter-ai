"""Interview scheduling rules (D26): pure, no I/O.

There is no calendar integration. The recruiter offers times; the candidate
picks one on a link that works only after a recruiter-approved invitation was
released, or the recruiter records a time agreed another way. A proposed time
is never shown as a confirmed interview.

    draft ──approve invite──▶ proposed ──candidate/recruiter──▶ confirmed ──▶ completed
      │                          │                                 │
      └──────────▶ cancelled ◀───┴─────────────────────────────────┘
                   rescheduled ◀── proposed | confirmed  (once the new times have reached
                   the candidate; see interview_closing.py)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from recruiter_ai.domain.repositories import DomainError


class InterviewStatus(StrEnum):
    DRAFT = "draft"
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    RESCHEDULED = "rescheduled"


TRANSITIONS: dict[str, frozenset[str]] = {
    # draft -> confirmed: a time agreed with the candidate outside Recruiter AI.
    "draft": frozenset({"proposed", "confirmed", "cancelled"}),
    "proposed": frozenset({"confirmed", "cancelled", "rescheduled"}),
    "confirmed": frozenset({"completed", "cancelled", "rescheduled"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
    "rescheduled": frozenset(),
}
OPEN = frozenset({"draft", "proposed", "confirmed"})
MAX_SLOTS = 10
MIN_DURATION, MAX_DURATION = 10, 480
# A candidate link stops working this long after the invitation was released.
LINK_LIFETIME = timedelta(days=14)


class InvalidTransition(DomainError):
    def __init__(self, current: str, target: str) -> None:
        super().__init__(
            "invalid_interview_transition",
            f"An interview that is {current} cannot become {target}.",
            409,
        )


def check_transition(current: str, target: str) -> None:
    if target not in TRANSITIONS.get(current, frozenset()):
        raise InvalidTransition(current, target)


def validate_timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo((name or "").strip())
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise DomainError("invalid_timezone", f"Unknown time zone: {name!r}.", 422) from exc


def parse_local_slot(value: str, tz: ZoneInfo) -> datetime:
    """'2026-12-16T10:30' in the interview's time zone -> aware UTC datetime.

    A value that already carries an offset is taken as written."""
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise DomainError("invalid_slot", f"Not a date and time: {value!r}.", 422) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
        # A local time skipped by a DST change does not round-trip.
        if parsed.astimezone(UTC).astimezone(tz).replace(tzinfo=None) != parsed.replace(tzinfo=None):
            raise DomainError("invalid_slot", f"{value} does not exist in {tz.key} (clock change).", 422)
    return parsed.astimezone(UTC)


def validate_slots(values: list[str], tz: ZoneInfo, *, now: datetime | None = None) -> list[datetime]:
    now = now or datetime.now(UTC)
    if not values:
        raise DomainError("no_slots", "Offer at least one time.", 422)
    if len(values) > MAX_SLOTS:
        raise DomainError("too_many_slots", f"Offer at most {MAX_SLOTS} times.", 422)
    slots = sorted({parse_local_slot(v, tz) for v in values})
    if len(slots) != len(values):
        raise DomainError("duplicate_slots", "The same time is offered twice.", 422)
    if slots[0] <= now:
        raise DomainError("slot_in_past", "Every offered time must be in the future.", 422)
    return slots


def validate_duration(minutes: int) -> int:
    if not MIN_DURATION <= minutes <= MAX_DURATION:
        raise DomainError("invalid_duration", f"Duration must be {MIN_DURATION}–{MAX_DURATION} minutes.", 422)
    return minutes


def slot_starts(interview) -> list[datetime]:
    return [datetime.fromisoformat(str(s["start"])) for s in (interview.proposed_slots or [])]


def overlaps(a_start: datetime, a_minutes: int, b_start: datetime, b_minutes: int) -> bool:
    return a_start < b_start + timedelta(minutes=b_minutes) and b_start < a_start + timedelta(minutes=a_minutes)


def overtaken(*, created_at: datetime, status: str, confirmed_at: datetime | None, start: datetime | None,
              now: datetime) -> str | None:
    """Why new times drafted at `created_at` no longer fit the interview they
    replace: "done", "chosen" (a time agreed since), "started" (it began since)."""
    if status == "completed":
        return "done"
    if status != "confirmed":
        return None
    if confirmed_at is not None and confirmed_at > created_at:
        return "chosen"
    return "started" if start is not None and created_at < start <= now else None


def day_of(start: datetime, tz_name: str) -> str:
    """'Mon 28 Dec', where the interview is."""
    local = start.astimezone(ZoneInfo(tz_name))
    return f"{local:%a} {local.day} {local:%b}"


def format_slot(start: datetime, tz_name: str, minutes: int | None = None) -> str:
    """'Tue 16 Dec 2026, 10:30–11:15 IST (Asia/Kolkata)'."""
    tz = ZoneInfo(tz_name)
    local = start.astimezone(tz)
    label = local.strftime("%a %d %b %Y, %H:%M")
    if minutes:
        label += "–" + (local + timedelta(minutes=minutes)).strftime("%H:%M")
    abbrev = local.strftime("%Z")
    return f"{label} {abbrev} ({tz_name})" if abbrev and abbrev != tz_name else f"{label} ({tz_name})"


_SAYS_WHAT_IT_IS = ("interview", "call", "chat", "conversation", "screen", "meeting", "discussion", "session", "round", "panel")


def spoken(kind: str, *, lower: bool = True) -> str:
    """"Technical" is a technical interview; an "Introduction call" is already named."""
    words = [w if not lower or (w.isupper() and len(w) > 1) else w.lower() for w in kind.split()]
    named = bool(words) and words[-1].lower() in _SAYS_WHAT_IT_IS
    return " ".join(words if named else [*words, "interview"])


def a_spoken(kind: str) -> str:
    name = spoken(kind)
    an = name[0].lower() in "aeio" or name.split()[0] in ("HR",)
    return f"{'an' if an else 'a'} {name}"


# In the confirmation and the reminder (B-06) the recruiter approves this text with
# the chosen time still open. Sending fills in one of the times they offered.
CHOSEN_TIME = "[the time they choose]"


def _about(interview, with_whom: str | None) -> list[str]:
    where = interview.meeting_url or interview.location
    return [f"What: {spoken(interview.interview_type, lower=False)}", f"Length: {interview.duration_minutes} minutes",
            f"With: {with_whom or interview.interviewer_name}", *([f"Where: {where}"] if where else [])]


def details_block(interview, with_whom: str | None = None) -> str:
    """The generated, non-editable part of a confirmation or reminder."""
    lines = [f"When: {CHOSEN_TIME}", *_about(interview, with_whom)]
    return "\n".join(lines)


def invitation_block(interview, link_label: str = "Choose a time", with_whom: str | None = None, replaces=None) -> str:
    """The generated, non-editable part of an invitation. When it `replaces` another
    interview it always says which time no longer holds."""
    lines = []
    if replaces is not None:
        old = format_slot(replaces.confirmed_start, replaces.timezone, replaces.duration_minutes) if replaces.confirmed_start else None
        lines.append(f"This replaces your interview on {old}. Please don't join at that time." if old
                     else "These times replace the ones we sent you before.")
    lines += _about(interview, with_whom)
    lines.append("Times we can offer:")
    lines += [f"  • {format_slot(s, interview.timezone, interview.duration_minutes)}" for s in slot_starts(interview)]
    lines.append(f"{link_label} using the link below. If none of these work, say so there and we'll find another time.")
    return "\n".join(lines)


def link_expired(released_at: datetime | None, now: datetime | None = None) -> bool:
    if released_at is None:
        return False
    released = released_at if released_at.tzinfo else released_at.replace(tzinfo=UTC)
    return (now or datetime.now(UTC)) - released > LINK_LIFETIME


@dataclass(frozen=True)
class IcsEvent:
    uid: str
    start: datetime
    minutes: int
    summary: str
    location: str | None
    description: str


def _ics_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def to_ics(event: IcsEvent, now: datetime | None = None) -> str:
    fmt = "%Y%m%dT%H%M%SZ"
    start = event.start.astimezone(UTC)
    end = start + timedelta(minutes=event.minutes)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Recruiter AI//Interview//EN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{event.uid}",
        f"DTSTAMP:{(now or datetime.now(UTC)).astimezone(UTC).strftime(fmt)}",
        f"DTSTART:{start.strftime(fmt)}",
        f"DTEND:{end.strftime(fmt)}",
        f"SUMMARY:{_ics_escape(event.summary)}",
    ]
    if event.location:
        lines.append(f"LOCATION:{_ics_escape(event.location)}")
    lines += [f"DESCRIPTION:{_ics_escape(event.description)}", "END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


def valid_iso_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise DomainError("invalid_date", f"Not a date: {value!r}.", 422) from exc
