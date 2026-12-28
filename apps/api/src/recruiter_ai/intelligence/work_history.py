"""Job titles and job dates read from the resume itself.

The candidate's function used to rest on whatever line the extraction model
chose to quote for it. It was never asked for job titles, so it sometimes
quoted a sentence about the work or a skills line, or retyped a title in other
capitals; the function then read as unknown and a person who met everything was
set aside. Titles are found here by rule, and each one is an exact slice of the
resume text (D12).

How long someone has worked is added up here too. A model asked to do it
subtracted a career break from the total and called seven years "under five".
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from recruiter_ai.domain.enums import EvidenceState
from recruiter_ai.intelligence.function_taxonomy import _NOT_A_JOB, SALES, Relationship, canonical_function, classify_title, relationship
from recruiter_ai.intelligence.segmentation import _header_label, _lines

_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_BULLET = re.compile(r"^\s*(?:[•●▪◦‣·*–—-]|\d+[.)])\s+")
_SEPARATOR = re.compile(r"\s*(?:\||\t|\s[-–—]\s|[–—,;(@:]|\s{3,}|\bat\b)\s*")
_NOT_HELD = re.compile(r"\b(?:report(?:s|ed|ing)|managed|led|mentored|assisted|supported|client|worked|working)\b", re.IGNORECASE)
_SMALL_WORDS = {"of", "and", "in", "for", "the"}
_NOT_WORK = {"Skills", "Education", "Projects", "Certifications", "Awards", "Publications", "Languages", "Interests", "Volunteering"}


@dataclass(frozen=True)
class JobTitle:
    start: int
    end: int
    text: str


def _looks_like_a_title(text: str) -> bool:
    words = text.split()
    if not words or len(words) > 7 or _NOT_HELD.search(text):
        return False
    return all(w[0].isupper() or not w[0].isalpha() or w.lower() in _SMALL_WORDS for w in words)


def find_job_titles(text: str | None) -> list[JobTitle]:
    """The titles of jobs held, in resume order: short, title-cased pieces of a
    line that a date sits on or next to, outside skills, education and projects."""
    text = text or ""
    found: list[JobTitle] = []
    lines = _lines(text)
    section = "Header"
    for i, (start, end) in enumerate(lines):
        line = text[start:end]
        if (label := _header_label(line)) is not None:
            section = label
            continue
        # "Senior Developer, Acme": only the piece is a known title, so the pieces are asked, not the line.
        if section in _NOT_WORK or not line.strip() or _BULLET.match(line) or _NOT_A_JOB.search(line.lower()):
            continue
        near = [text[a:b] for a, b in lines[max(0, i - 1):i + 2]]
        if not any(_YEAR.search(n) for n in near):
            continue
        pos = 0
        for m in [*_SEPARATOR.finditer(line), None]:
            piece_end = m.start() if m else len(line)
            piece = line[pos:piece_end]
            title = piece.strip()
            if _looks_like_a_title(title) and classify_title(title) is not None:
                at = start + pos + piece.index(title)
                found.append(JobTitle(at, at + len(title), title))
                break  # one title per line; the rest is the employer, place and dates
            pos = m.end() if m else len(line)
    return found


# ------------------------------------------------------------------- dates

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"


def _point(tag: str) -> str:
    return (rf"(?:(?P<{tag}name>{_MONTH})\.?(?:[\s,]*(?P<{tag}y1>(?:19|20)\d{{2}})|\s*['’](?P<{tag}yy>\d{{2}}))"
            rf"|(?P<{tag}num>0?[1-9]|1[0-2])[/.](?P<{tag}y2>(?:19|20)\d{{2}})|(?P<{tag}y3>(?:19|20)\d{{2}}))")


_RANGE = re.compile(
    rf"(?<![\w/]){_point('a')}\s*(?:-|–|—|to|till|until)\s*(?:{_point('b')}|(?P<now>present|now|current(?:ly)?|to\s?date|date|today|ongoing))(?![\w/])",
    re.IGNORECASE)
_STUDY_OR_BREAK = re.compile(
    r"\b(?:b\.?\s?(?:tech|e|sc|com|a)|m\.?\s?(?:tech|sc|com|a)|bachelor\w*|master'?s|mba|ph\.?d|diploma|degree|university|college|school|institute|"
    r"career break|sabbatical|(?:maternity|paternity|parental) leave|gap year)\b", re.IGNORECASE)
_BREAK = re.compile(r"\b(?:career break|sabbatical|(?:maternity|paternity|parental) leave|gap year)\b", re.IGNORECASE)
_LABEL = re.compile(r"[^A-Za-z]*(?:duration|period|dates?|tenure|from)?[\s:(–-]*", re.IGNORECASE)


@dataclass(frozen=True)
class DatedJob:
    start: int  # where the dates are written
    end: int
    line: tuple[int, int]
    title: str | None
    begins: int  # months since year 0
    ends: int  # the month after the last one worked
    exact: bool  # months were written, not only years
    field: str | None = None  # the kind of work: what the title names, or what the same company called it before

    @property
    def months(self) -> int:
        return self.ends - self.begins


@dataclass(frozen=True)
class WorkDates:
    jobs: list[DatedJob]
    months: int  # added up; months worked in two jobs at once count once


def _when(m: re.Match[str], tag: str) -> tuple[int, bool]:
    g = m.groupdict()
    name, number = g[f"{tag}name"], g[f"{tag}num"]
    year = int(g[f"{tag}y1"] or g[f"{tag}y2"] or g[f"{tag}y3"] or 2000 + int(g[f"{tag}yy"]))
    month = _MONTHS.index(name[:3].lower()) if name else int(number) - 1 if number else 0
    return year * 12 + month, bool(name or number)


def _added_up(jobs: Iterable[DatedJob]) -> int:
    total, reached = 0, 0
    for j in sorted(jobs, key=lambda j: j.begins):
        total += max(0, j.ends - max(j.begins, reached))
        reached = max(reached, j.ends)
    return total


def work_dates(text: str | None, today: date | None = None) -> WorkDates:
    """Every job with dates, outside education, projects and career breaks. The
    dates must stand where a job's dates stand: after its title or employer, or on a line of their own."""
    text = text or ""
    today = today or datetime.now(UTC).date()
    this_month = today.year * 12 + today.month - 1
    titles = find_job_titles(text)
    lines = _lines(text)
    jobs: list[DatedJob] = []
    section = "Header"
    for i, (start, end) in enumerate(lines):
        line = text[start:end]
        if (label := _header_label(line)) is not None:
            section = label
            continue
        if section in _NOT_WORK or (m := _RANGE.search(line)) is None or _STUDY_OR_BREAK.search(line):
            continue
        near = lines[max(0, i - 1):i + 2]
        if i and _BREAK.search(text[slice(*lines[i - 1])]) and not _BULLET.match(text[slice(*lines[i - 1])]):
            continue  # "Career break" on the line above its dates
        title = next((t for a, b in [lines[i], *near] for t in titles if a <= t.start < b), None)
        # Without a title by it, only a plain "Employer, 2019 to 2021" line is a job.
        if title is None and (_BULLET.match(line) or not _looks_like_a_title(re.sub(r"[^\w\s&.'-]", " ", line[:m.start()]).strip() or "Dates")):
            continue
        begins, exact_start = _when(m, "a")
        if m.group("now"):
            ends, exact_end = this_month + 1, True
        else:
            ends, exact_end = _when(m, "b")
            ends += exact_end  # "to Nov 2022" includes November; "to 2021" says no month
        ends = min(ends, this_month + 1)
        if ends <= begins:
            continue
        jobs.append(DatedJob(start + m.start(), start + m.end(), (start, end), title.text if title else None, begins, ends, exact_start and exact_end,
                             classify_title(title.text) if title else None))
    jobs = [w if w.field else replace(w, field=_field_before_promotion(w, jobs, text)) for w in jobs]
    return WorkDates(jobs, _added_up(jobs))


_OPEN_ENGINEER = re.compile(r"(?:(?:senior|sr\.?|junior|jr\.?|lead|principal|staff|associate|distinguished) )*engineer(?: (?:[1-5]|i{1,3}|iv|v))?", re.IGNORECASE)


def _employer(job: DatedJob, text: str) -> str | None:
    """The company beside a job's title: the next piece of the line the title stands on."""
    title = job.title or title_beside(job, text)
    lines = _lines(text)
    i = lines.index(job.line)
    for line in (text[job.line[0]:job.start], text[slice(*lines[i - 1])] if i else ""):
        pieces = [p.strip() for p in _SEPARATOR.split(line.strip()) if p.strip()]
        if title in pieces[:-1]:
            return pieces[pieces.index(title) + 1].casefold()
    return None


def _field_before_promotion(job: DatedJob, jobs: list[DatedJob], text: str) -> str | None:
    """"Staff Engineer" names no field. When every other job at the same company
    names one and the same, it is a step up in that work; otherwise it stays open."""
    title = title_beside(job, text)
    if title is None or not _OPEN_ENGINEER.fullmatch(title) or (company := _employer(job, text)) is None:
        return None
    fields = {w.field for w in jobs if w is not job and w.field and _employer(w, text) == company}
    return fields.pop() if len(fields) == 1 else None


def spoken_months(months: int) -> str:
    years, rest = divmod(months, 12)
    parts = [f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in ((years, "year"), (rest, "month")) if n]
    return " ".join(parts) or "less than a month"


_ASKED = re.compile(r"(\d{1,2})\s*(?:\+|(?:-|–|to)\s*\d{1,2}\s*\+?|or more|plus)?\s*(?:years?|yrs?)\b(?!\s*old)", re.IGNORECASE)
_PLAIN = re.compile(
    r"\d+\s*\+?|\b(?:years?|yrs?|at|least|minimum|min|over|more|than|or|plus|of|in|with|as|an?|the|to|and|has|have|having|must|should|candidates?|total|overall|relevant|professional|"
    r"work|working|industry|hands-on|full-time|experience|duration|length|tenure|level|seniority|building|developing|systems?|services?|software|strong|proven)\b|[^\w\s]", re.IGNORECASE)


def years_asked(name: str, description: str | None) -> int | None:
    """"5+ years", "at least 5 years", "5 to 8 years": 5. None when no number of years is asked for."""
    for text in (name, description or ""):
        if m := _ASKED.search(text):
            return int(m.group(1))
    return None


def says_only_years(name: str) -> bool:
    """"Experience", "Professional experience duration": a name that says nothing of what kind."""
    return not _PLAIN.sub(" ", name).split()


_SOFTWARE_WORK = re.compile(r"\b(?:software|back-?\s?end|front-?\s?end|full-?\s?stack|web)\s+(?:software\s+)?(?:engineering|development)\b", re.IGNORECASE)


def _kind_in(text: str) -> str | None:
    text = _SOFTWARE_WORK.sub("backend", text)  # "software" alone says nothing; "software development" is the field
    rest = " ".join(_PLAIN.sub(" ", text).split())
    if not rest:
        return ""
    return canonical_function(rest) or canonical_function(f"{rest} engineer" if rest.lower() in ("backend", "frontend", "full stack") else rest)


def _what_kind(name: str, description: str | None) -> str | None:
    """The field the years are asked in: "" for any work, a function, or None for
    something job dates can't show, such as years of one tool.

    A name that names a field decides: a description repeating the years in
    other words ("5+ years in production", "for 5 or more years") changes
    nothing, and one naming another field leaves it to the recruiter. A name
    that names no field ("5+ years") takes the description's reading, which
    may be a field, any work, or something dates can't show ("of Python").
    """
    named = _kind_in(name)
    if named is None:
        return None
    said = _kind_in(description) if description and _ASKED.search(description) else ""
    if named == "":
        return said
    return named if said in (None, "", named) else None


# Not dates, whatever digits they hold: an address or a link.
_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?:https?://|www\.|linkedin\.com|github\.com)\S*", re.IGNORECASE)
_ANY_DATE = re.compile(rf"{_YEAR.pattern}|['’]\d{{2}}\b|(?<![\d/])\d{{1,2}}/\d{{2}}(?![\d/])")


def dates_are_complete(text: str, worked: WorkDates, asked: int) -> bool:
    """Whether the dates are the whole story, so that too short a sum shows something (D40).

    Every job has a start and an end month, and nothing else on the resume
    hints at more work: no other date, no undated job, no larger number of
    years claimed. In any doubt, no.
    """
    if not worked.jobs or not all(w.exact for w in worked.jobs):
        return False
    if any(int(m.group(1)) >= asked for m in _ASKED.finditer(text)):
        return False
    lines = _lines(text)
    dated = {w.line for w in worked.jobs}
    first_job = min(w.line[0] for w in worked.jobs)
    section = "Header"
    for i, (start, end) in enumerate(lines):
        line = text[start:end]
        if (label := _header_label(line)) is not None:
            section = label
            continue
        if (start, end) in dated:
            if len(_RANGE.findall(line)) > 1:
                return False
            continue
        near = lines[max(0, i - 1):i + 2]
        names_a_job = classify_title(line) is not None and not _BULLET.match(line)
        if _ANY_DATE.search(_ADDRESS.sub(" ", line)):
            study = section == "Education" or any(_STUDY_OR_BREAK.search(text[a:b]) for a, b in near)
            if _BREAK.search(line) or (section in _NOT_WORK and study and not names_a_job):
                continue
            return False
        # The headline above the first job repeats the current title; below it, a title without dates is another job.
        if names_a_job and start > first_job and section not in _NOT_WORK and not any(n in dated for n in near) and any(
                _looks_like_a_title(p.strip()) for p in _SEPARATOR.split(line)):
            return False
    return True


SUM = "Jobs on the resume add up to"
UNCOUNTED = ", but the job titles"  # none of the jobs says it was the kind of work asked for
_OPEN = (EvidenceState.UNKNOWN.value, EvidenceState.NOT_ASSESSABLE.value, EvidenceState.PARTIALLY_SUPPORTED.value, EvidenceState.ADJACENT.value)


@dataclass(frozen=True)
class DateQuote:
    """A line of the resume that the sum rests on."""

    requirement_id: UUID
    start: int
    end: int
    state: str = EvidenceState.SUPPORTED.value


def _month(n: int) -> str:
    return f"{_MONTHS[n % 12].capitalize()} {n // 12}"


def _spelled_out(job: DatedJob, text: str) -> str:
    written = _RANGE.match(text[job.start:job.end])
    until = "now" if written and written.group("now") else _month(job.ends - 1) if job.exact else str(job.ends // 12)
    return f"{_month(job.begins) if job.exact else job.begins // 12} to {until} ({spoken_months(job.months)})"


# Sales work that books the meeting rather than closing the deal. Both are Sales; years
# asked for in a closing job are not years spent booking meetings.
_BOOKS_MEETINGS = re.compile(r"\b(?:sales development|business development rep(?:resentative)?|lead generation|sdr|bdr)\b", re.IGNORECASE)
_CLOSES = re.compile(r"\baccount executives?\b|\bclos(?:ing|er)\b", re.IGNORECASE)


def title_beside(job: DatedJob, text: str) -> str | None:
    """What the resume calls a job whose title names no field, when it stands where a title stands."""
    lines = _lines(text)
    i = lines.index(job.line)
    before = text[job.line[0]:job.start]
    above = text[slice(*lines[i - 1])] if i else ""
    for line in (before, above):
        piece = _SEPARATOR.split(line.strip())[0].strip()
        if piece and not _BULLET.match(line) and _header_label(line) is None and _looks_like_a_title(piece):
            return piece
    return None


def _left_out(jobs: list[DatedJob], text: str, kind: str) -> str:
    """The dated jobs the sum doesn't include, each with why: never left out without a word."""
    said = []
    for w in sorted(jobs, key=lambda w: -w.begins):
        title = w.title or title_beside(w, text)
        why = ("" if w.field and w.field != kind else
               ", because that is booking meetings, not closing" if w.title else
               f", because the title doesn't say it was {kind.lower()} work")
        said.append(_spelled_out(w, text) + (f" as {title}" if title else "") + why)
    return f" Not counted: {'; '.join(said)}." if said else ""


def apply_work_dates(
    requirements: Iterable[Any], judgments: Iterable[Any], text: str | None, *, role_function: str | None, today: date | None = None,
) -> list[DateQuote]:
    """Settle "how many years" by adding up the jobs, whatever the model made of them.

    Enough years is shown, on the dated lines themselves. Too few is not met
    when the dates are complete (D40); otherwise it is said in numbers and
    stays open. A requirement the resume denies is left alone, and so is one
    that dates can't settle ("5 years of Python").
    Changes `judgments` in place; returns the lines to keep as evidence.
    """
    quotes: list[DateQuote] = []
    worked = work_dates(text, today)
    by_req = {r.id: r for r in requirements}
    for j in judgments:
        req = by_req.get(j.requirement_id)
        if req is None:
            continue
        asked = years_asked(req.name, req.description)
        if asked is None or j.state not in (*_OPEN, EvidenceState.SUPPORTED.value):
            continue
        kind = _what_kind(req.name, req.description)
        if kind is None or (kind and kind != canonical_function(role_function)):
            continue
        closing = kind == SALES and _CLOSES.search(f"{req.name} {req.description or ''}")
        jobs = [w for w in worked.jobs if not kind or (
            w.field == kind and not (closing and w.title and _BOOKS_MEETINGS.search(w.title)))]
        if not jobs:
            if worked.jobs:
                # The dates are there; the titles don't say what kind of work it was. Say so and change nothing
                # else: what was open stays open, and years taken from a headline are shown for what they are.
                titles = list(dict.fromkeys(t for w in worked.jobs if (t := w.title or title_beside(w, text or ""))))
                j.reason = (f"{SUM} {spoken_months(_added_up(worked.jobs))}{UNCOUNTED}"
                            f"{f' ({", ".join(titles)})' if titles else ''} don't say it was {kind.lower()} work. "
                            f"You asked for {asked} or more.")
            continue
        months = _added_up(jobs)
        slack = 0 if all(w.exact for w in jobs) else 11 * len(jobs)  # "2019 - 2024" may be a little over four years
        said = (f"{SUM} {spoken_months(months)}: " + ", ".join(_spelled_out(w, text or "") for w in jobs) + "."
                + _left_out([w for w in worked.jobs if w not in jobs], text or "", kind) + f" You asked for {asked} or more.")
        if months - slack >= asked * 12:
            if j.state != EvidenceState.SUPPORTED.value:
                quotes += [DateQuote(req.id, *_trimmed(text or "", w.line)) for w in jobs]
                j.state, j.unknowns = EvidenceState.SUPPORTED.value, []
            j.reason = said
        elif months + slack < asked * 12:
            open_titles = [w for w in worked.jobs if w not in jobs and w.field is None
                           and _OPEN_ENGINEER.fullmatch(title_beside(w, text or "") or "")]
            if j.state == EvidenceState.SUPPORTED.value and _added_up([*jobs, *open_titles]) >= asked * 12:
                continue  # "Senior Engineer" may be the same work: too few years isn't shown, so what was read stands
            j.reason = said
            if dates_are_complete(text or "", worked, asked) and (not kind or _nothing_nearby(worked, kind, asked)):
                against = EvidenceState.CONTRADICTED.value
                quotes += [DateQuote(req.id, *_trimmed(text or "", w.line), against) for w in jobs]
                j.state, j.unknowns = against, []
            elif j.state == EvidenceState.SUPPORTED.value:
                j.state = EvidenceState.PARTIALLY_SUPPORTED.value
                j.unknowns = [*(j.unknowns or []), {"text": f"The dates add up to {spoken_months(months)}; {asked} years were asked for."}]
    return quotes


def _nothing_nearby(worked: WorkDates, kind: str, asked: int) -> bool:
    """Every job's field is known, and counting related fields would still be too few."""
    fields = [w.field for w in worked.jobs]
    if None in fields:
        return False
    close = [w for w, f in zip(worked.jobs, fields, strict=True) if f and relationship(kind, f) in (Relationship.MATCH, Relationship.ADJACENT)]
    return _added_up(close) < asked * 12


def _trimmed(text: str, line: tuple[int, int]) -> tuple[int, int]:
    start, end = line
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end
