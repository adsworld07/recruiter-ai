"""Free-time suggestions (D28): pure, no I/O.

A time is suggested only when every chosen interviewer is inside their own
working hours (in their own time zone) and none of them is busy, with a buffer
before and after, and when it is daytime where the interview's times are read:
a recruiter in Bengaluru booking for London is never handed 03:30. Suggestions
are spread across days, and across each day, so a recruiter can offer a
candidate a real choice.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from recruiter_ai.calendar.providers import Busy
from recruiter_ai.domain.repositories import DomainError

STEP = timedelta(minutes=30)
MIN_NOTICE = timedelta(hours=2)
MAX_RANGE_DAYS = 21
MAX_SUGGESTIONS = 12
PER_DAY = 3
# Daytime in the interview's own time zone, whoever's calendar is being read.
DAYTIME = (time(8, 0), time(20, 0))


@dataclass
class Participant:
    label: str
    timezone: str
    working_hours: dict[str, object]
    busy: list[Busy] = field(default_factory=list)


def _hhmm(value: object, fallback: str) -> time:
    try:
        hours, minutes = str(value or fallback).split(":")
        return time(int(hours), int(minutes))
    except (ValueError, TypeError):
        hours, minutes = fallback.split(":")
        return time(int(hours), int(minutes))


def validate_working_hours(value: dict[str, object]) -> dict[str, object]:
    days = value.get("days")
    if not isinstance(days, list) or not days or not all(isinstance(d, int) and 0 <= d <= 6 for d in days):
        raise DomainError("invalid_working_hours", "Choose at least one working day.", 422)
    try:
        start = datetime.strptime(str(value.get("start")), "%H:%M").time()
        end = datetime.strptime(str(value.get("end")), "%H:%M").time()
    except ValueError as exc:
        raise DomainError("invalid_working_hours", "Working hours must be HH:MM.", 422) from exc
    if end <= start:
        raise DomainError("invalid_working_hours", "Working hours must end after they start.", 422)
    return {"days": sorted(set(days)), "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M")}


def _within_hours(p: Participant, start: datetime, end: datetime) -> bool:
    tz = ZoneInfo(p.timezone)
    local_start, local_end = start.astimezone(tz), end.astimezone(tz)
    if local_start.date() != local_end.date():
        return False
    days = p.working_hours.get("days") or [0, 1, 2, 3, 4]
    if local_start.weekday() not in days:
        return False
    open_, close = _hhmm(p.working_hours.get("start"), "09:00"), _hhmm(p.working_hours.get("end"), "18:00")
    return open_ <= local_start.time() and local_end.time() <= close


def _free(p: Participant, start: datetime, end: datetime, buffer: timedelta) -> bool:
    return not any(b.start < end + buffer and b.end > start - buffer for b in p.busy)


def _daytime(start: datetime, end: datetime, tz: ZoneInfo) -> bool:
    local_start, local_end = start.astimezone(tz), end.astimezone(tz)
    return local_start.date() == local_end.date() and DAYTIME[0] <= local_start.time() and local_end.time() <= DAYTIME[1]


def _spread(starts: list[datetime], count: int, gap: timedelta) -> list[datetime]:
    """Up to `count` of one day's possible starts: the first, the last, then the
    ones nearest an even spacing between them, never closer together than `gap`."""
    first, last = starts[0], starts[-1]
    targets = [first, last, *(first + (last - first) * k / (count - 1) for k in range(1, count - 1))][:count]
    chosen: list[datetime] = []
    for target in targets:
        open_ = [s for s in starts if all(abs(s - c) >= gap for c in chosen)]
        if not open_:
            break
        chosen.append(min(open_, key=lambda s: (abs(s - target), s)))
    return sorted(chosen)


def free_slots(
    participants: list[Participant],
    *,
    display_timezone: str,
    duration_minutes: int,
    range_start: datetime,
    range_end: datetime,
    now: datetime | None = None,
    buffer_minutes: int = 0,
    limit: int = MAX_SUGGESTIONS,
    per_day: int = PER_DAY,
    daytime_only: bool = True,
) -> list[datetime]:
    """Start times (UTC), earliest first, at most `per_day` per local day."""
    if not participants:
        return []
    now = now or datetime.now(UTC)
    tz = ZoneInfo(display_timezone)
    length = timedelta(minutes=duration_minutes)
    buffer = timedelta(minutes=buffer_minutes)
    earliest = max(range_start, now + MIN_NOTICE)
    # Align to the next half hour in the display time zone.
    local = earliest.astimezone(tz).replace(second=0, microsecond=0)
    if local.minute % 30:
        local += timedelta(minutes=30 - local.minute % 30)
    cursor = local.astimezone(UTC)
    by_day: dict[object, list[datetime]] = defaultdict(list)
    while cursor + length <= range_end:
        end = cursor + length
        if (not daytime_only or _daytime(cursor, end, tz)) and all(
            _within_hours(p, cursor, end) and _free(p, cursor, end, buffer) for p in participants
        ):
            by_day[cursor.astimezone(tz).date()].append(cursor)
        cursor += STEP
    # Within a day, not back to back.
    gap = max(length, timedelta(hours=1))
    return [s for day in sorted(by_day) for s in _spread(by_day[day], per_day, gap)][:limit]


def busy_overlaps(busy: list[Busy], start: datetime, minutes: int) -> bool:
    end = start + timedelta(minutes=minutes)
    return any(b.start < end and b.end > start for b in busy)
