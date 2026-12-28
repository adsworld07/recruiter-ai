"""S4 (D21): bring candidates in from a spreadsheet (CSV; D31 adds Excel and
Naukri / LinkedIn Recruiter / Greenhouse / Indeed exports, see spreadsheet.py).

Two steps, as the recruiter sees them:
1. preview: the columns, a suggested mapping to Recruiter AI fields, and a few rows.
   Nothing is written.
2. import: every row is validated on its own; good rows become candidates on
   the role (deduplicated by email like every other door), bad rows are
   reported with the row number and the reason. Each new person is read from a
   self-reported profile document (S2); nobody is contacted.

Parsing and validation here are pure; the route does the writes.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any

from email_validator import EmailNotValidError, validate_email

from recruiter_ai.domain import compensation
from recruiter_ai.sourcing import spreadsheet

MAX_CSV_BYTES = spreadsheet.MAX_SPREADSHEET_BYTES
MAX_ROWS = 1000

# Recruiter AI field -> (label, header spellings that map to it)
FIELDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "name": ("Name", ("name", "full name", "candidate name", "candidate")),
    "first_name": ("First name", ("first name", "firstname", "given name")),
    "last_name": ("Last name", ("last name", "lastname", "surname", "family name")),
    "email": ("Email", (
        "email", "e-mail", "email address", "mail", "email id", "e-mail id", "e mail id", "candidate email",
        "personal email", "primary email", "email addresses", "work email",
    )),
    "phone": ("Phone", (
        "phone", "mobile", "phone number", "contact number", "mobile number", "mobile no", "phone no",
        "contact no", "tel", "telephone", "tel no", "telephone number", "cell", "cell phone", "contact", "ph", "ph no", "candidate phone", "phone numbers", "mobile phone", "primary phone",
    )),
    "linkedin_url": ("LinkedIn URL", (
        "linkedin", "linkedin url", "linkedin profile", "profile url", "public profile url",
        "linkedin profile url", "linkedin public profile url",
    )),
    "current_title": ("Current title", (
        "title", "current title", "job title", "designation", "headline", "role", "current designation",
        "current position", "current job title",
    )),
    "current_company": ("Current company", (
        "company", "current company", "employer", "organisation", "organization", "current employer",
        "current company name",
    )),
    "location": ("Location", ("location", "city", "current location", "candidate location", "current city")),
    "skills": ("Skills", ("skills", "key skills", "skill set", "it skills", "tags")),
    "summary": ("Summary", ("summary", "about", "profile summary", "bio", "resume headline", "profile headline")),
    "experience": ("Experience", (
        "experience", "work experience", "employment history", "work history", "relevant experience",
        "previous employers", "positions",
    )),
    "years_experience": (
        "Years of experience",
        ("years of experience", "experience (years)", "total experience", "yoe", "total exp", "experience in years"),
    ),
    # Kept beside the person, never in what the Twin reads to judge them.
    "current_ctc": ("Current pay", (
        "current pay", "current ctc", "cctc", "ctc", "current salary", "annual salary", "present ctc", "current annual salary",
        "current ctc (lpa)", "current ctc (in lakhs)", "current ctc lpa", "present salary", "curr ctc", "curr. ctc", "cur ctc", "curr salary", "current package",
        "current base", "current base salary", "base salary",
    )),
    "expected_ctc": ("Expected pay", (
        "expected pay", "expected ctc", "ectc", "expected salary", "expected annual salary", "expected ctc (lpa)", "expected ctc (in lakhs)",
        "expected ctc lpa", "salary expectation", "salary expectations", "exp ctc", "exp. ctc", "exp salary", "exp. salary", "expected package",
        "expected base", "expected base salary", "exp base", "exp. base", "desired salary", "desired base",
    )),
    "notice_period": ("Notice period", (
        "notice period", "notice", "np", "notice period (days)", "notice period (in days)", "notice period/ availability to join",
        "notice period/availability to join", "availability to join", "availability",
    )),
}
# A bare number means what its column says it counts.
_COLUMN_UNITS = (("lpa", "LPA"), ("lakh", "lakhs"), ("lac", "lakhs"), ("days", "days"), ("months", "months"))


def _norm(header: str) -> str:
    return re.sub(r"[\s_]+", " ", (header or "").strip().lower()).strip().rstrip(".:").strip()


def decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("The file isn't readable text. Save it as CSV (UTF-8) and try again.")


@dataclass
class Parsed:
    headers: list[str]
    rows: list[dict[str, str]]
    truncated: bool = False
    # Each row's number as the spreadsheet shows it, so "row 6" is the sixth line.
    numbers: list[int] = field(default_factory=list)


_KNOWN = {spelling for _, spellings in FIELDS.values() for spelling in spellings}
_LOOK_FOR_HEADINGS = 10


def _heading_row(grid: list[list[str]]) -> int | None:
    """Where the columns are named: the first row, unless a title or a note stands above it."""
    filled = [i for i, cells in enumerate(grid[:_LOOK_FOR_HEADINGS * 2]) if any(c.strip() for c in cells)][:_LOOK_FOR_HEADINGS]
    if not filled:
        return None
    for i in filled:
        if sum(_norm(c) in _KNOWN for c in grid[i]) >= 2:
            return i
    first = filled[0]
    if len(filled) > 1 and sum(bool(c.strip()) for c in grid[first]) == 1 and sum(bool(c.strip()) for c in grid[filled[1]]) > 2:
        return filled[1]
    return first


def _from_grid(grid: list[list[str]]) -> Parsed:
    """Rows of cells -> Parsed, from the row that names the columns."""
    at = _heading_row(grid)
    if at is None:
        raise ValueError("The file has no header row. The first row should name the columns.")
    raw_headers = [c.strip() for c in grid[at]]
    headers = [h for h in raw_headers if h]
    if not headers:
        raise ValueError("The file has no header row. The first row should name the columns.")
    rows: list[dict[str, str]] = []
    numbers: list[int] = []
    truncated = False
    for number, cells in enumerate(grid[at + 1:], at + 2):
        if len(rows) >= MAX_ROWS:
            truncated = True
            break
        row = {h: (cells[i].strip() if i < len(cells) else "") for i, h in enumerate(raw_headers) if h}
        if any(row.values()):
            rows.append(row)
            numbers.append(number)
    return Parsed(headers=headers, rows=rows, truncated=truncated, numbers=numbers)


def parse(data: bytes) -> Parsed:
    if len(data) > MAX_CSV_BYTES:
        raise ValueError(f"The file is larger than {MAX_CSV_BYTES // (1024 * 1024)} MB. Split it and import in parts.")
    kind = spreadsheet.kind_of(data)
    if kind == "ole":
        raise ValueError(spreadsheet.OLD_EXCEL_MESSAGE)
    if kind == "xlsx":
        return _from_grid(spreadsheet.read_xlsx(data))
    if kind == "html":
        return _from_grid(spreadsheet.read_html_table(decode(data)))
    text = decode(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    grid: list[list[str]] = []
    filled = 0
    for cells in csv.reader(io.StringIO(text), dialect=dialect):
        grid.append(cells)
        filled += any(c.strip() for c in cells)
        if filled > MAX_ROWS + _LOOK_FOR_HEADINGS + 1:
            break
    return _from_grid(grid)


def suggest_mapping(headers: list[str]) -> dict[str, str]:
    """Recruiter AI field -> header, for headers whose name clearly says what they hold."""
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for key, (_, spellings) in FIELDS.items():
        for header in headers:
            if header in used:
                continue
            if _norm(header) in spellings:
                mapping[key] = header
                used.add(header)
                break
    if "name" in mapping:
        mapping.pop("first_name", None)
        mapping.pop("last_name", None)
    return mapping


@dataclass
class RowResult:
    row: int  # 1-based, as a spreadsheet numbers data rows after the header (header is row 1)
    status: str  # "ready" | "error"
    reason: str | None = None
    note: str | None = None  # added, but something in the row couldn't be used
    name: str | None = None
    email: str | None = None
    profile: dict = field(default_factory=dict)
    pay: dict[str, Any] = field(default_factory=dict)


def validate_mapping(mapping: dict[str, str], headers: list[str]) -> None:
    unknown = [k for k in mapping if k not in FIELDS]
    if unknown:
        raise ValueError(f"Unknown field(s): {', '.join(unknown)}.")
    missing = [h for h in mapping.values() if h not in headers]
    if missing:
        raise ValueError(f"Column(s) not in the file: {', '.join(missing)}.")
    if not ({"name", "first_name", "last_name", "email"} & set(mapping)):
        raise ValueError("Map at least a name or an email column.")


def interpret(
    row_number: int, row: dict[str, str], mapping: dict[str, str], source_platform: str | None = None
) -> RowResult:
    def get(key: str) -> str:
        return (row.get(mapping[key], "") if key in mapping else "").strip()

    name = get("name") or " ".join(p for p in (get("first_name"), get("last_name")) if p)
    email, note = get("email"), None
    if email:
        try:
            email = validate_email(email, check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            if not name:
                return RowResult(row=row_number, status="error", reason=f"'{email}' is not a valid email address.")
            # A typing slip costs the email, not the person.
            note = f"{name} was added without an email: “{email}” isn't an email address. You can correct it on their page."
            email = ""
    if not name and not email:
        return RowResult(row=row_number, status="error", reason="No name or email in this row.")
    skills = [s.strip() for s in re.split(r"[,;|]", get("skills")) if s.strip()]
    summary_parts = [get("summary")]
    if get("years_experience"):
        summary_parts.append(f"Years of experience: {get('years_experience')}")
    experience_text = get("experience")
    profile = {
        "title": get("current_title") or None,
        "company": get("current_company") or None,
        "location": get("location") or None,
        "skills": skills,
        "summary": "\n".join(p for p in summary_parts if p) or None,
        "phone": get("phone") or None,
        "linkedin_url": get("linkedin_url") or None,
        "source_platform": source_platform or "csv",
        # The experience column is free text: carried as written, one entry.
        "raw": {"experience": [{"title": experience_text}]} if experience_text else {},
    }
    pay = compensation.stated_by("spreadsheet", {k: _with_unit(get(k), mapping.get(k, "")) for k in compensation.FIELDS})
    return RowResult(row=row_number, status="ready", note=note, name=name or None, email=email or None, profile=profile, pay=pay)


def _with_unit(value: str, header: str) -> str:
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        for word, unit in _COLUMN_UNITS:
            if word in header.lower():
                return f"{value} {unit}"
        return f"{value} (unit not given)"
    return value
