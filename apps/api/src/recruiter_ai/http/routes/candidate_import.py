"""S4 (D21): CSV candidate import with column mapping and per-row errors."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from recruiter_ai.domain import compensation
from recruiter_ai.domain.candidates import CreateCandidateInput, create_candidate_application, email_hash
from recruiter_ai.domain.enums import CandidateSource
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.repositories import ConflictError, DomainError, NotFoundError
from recruiter_ai.http.deps import ArqDep, DbDep, RepoDep
from recruiter_ai.infra.jobs import commit_then_enqueue
from recruiter_ai.intelligence import file_reader
from recruiter_ai.sourcing import csv_import, spreadsheet
from recruiter_ai.sourcing.profile_document import queue_for_reading

router = APIRouter(prefix="/v1/hiring-goals/{hiring_goal_id}/candidates/csv", tags=["candidates"])

SOURCE_LABEL = "a CSV import"


class FieldOut(BaseModel):
    key: str
    label: str


class PreviewOut(BaseModel):
    headers: list[str]
    suggested_mapping: dict[str, str]
    fields: list[FieldOut]
    sample: list[dict[str, str]]
    row_count: int
    truncated: bool
    max_rows: int
    # D31: which export this looks like (naukri, linkedin_recruiter, greenhouse, indeed), if any.
    detected_source: str | None = None
    detected_source_label: str | None = None


class RowErrorOut(BaseModel):
    row: int
    reason: str


class ImportOut(BaseModel):
    imported: int
    already_on_role: int
    reading: int
    errors: list[RowErrorOut]
    # Added or already here, with something worth saying about the row.
    notes: list[RowErrorOut] = []
    truncated: bool


async def _published_goal(repo, hiring_goal_id: UUID):
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    if goal.status != "published":
        message = (
            "This role is closed, so it no longer takes new candidates."
            if goal.status == "closed"
            else "Publish the role before adding candidates."
        )
        raise DomainError("GOAL_NOT_PUBLISHED", message, 409)
    return goal


class _People:
    def __init__(self) -> None:
        self.urls: set[str] = set()
        self.phones: set[str] = set()
        self.names: set[str] = set()

    def add(self, name: str | None, profile: dict | None) -> None:
        profile = profile or {}
        if profile.get("linkedin_url"):
            self.urls.add(str(profile["linkedin_url"]).strip().lower().rstrip("/"))
        if profile.get("phone"):
            self.phones.add(_digits(str(profile["phone"])))
        if name:
            self.names.add(name.strip().lower())

    def add_person(self, result: csv_import.RowResult) -> None:
        self.add(result.name, result.profile)


def _digits(phone: str) -> str:
    return "".join(ch for ch in phone if ch.isdigit())[-10:]


def _already_on_role(result: csv_import.RowResult, people: _People) -> bool:
    url = (result.profile.get("linkedin_url") or "").strip().lower().rstrip("/")
    phone = _digits(result.profile.get("phone") or "")
    if url:
        return url in people.urls
    if phone:
        return phone in people.phones
    return bool(result.name) and result.name.strip().lower() in people.names


async def _people_on_role(db, repo, hiring_goal_id: UUID) -> _People:
    people = _People()
    rows = await db.execute(
        repo.scoped(
            select(Candidate.name, Candidate.normalized_profile)
            .join(CandidateApplication, CandidateApplication.candidate_id == Candidate.id)
            .where(CandidateApplication.hiring_goal_id == hiring_goal_id),
            CandidateApplication.organization_id,
        )
    )
    for name, profile in rows.all():
        people.add(name, profile)
    return people


async def _read(file: UploadFile) -> csv_import.Parsed:
    data = await file.read(csv_import.MAX_CSV_BYTES + 1)
    try:
        return await file_reader.read_spreadsheet(data)  # F2: never opened inside the API
    except file_reader.FileHeld as held:
        raise DomainError("csv_unreadable", held.reason, 422) from None
    except ValueError as exc:
        raise DomainError("csv_unreadable", str(exc), 422) from exc


@router.post("/preview", response_model=PreviewOut)
async def preview_csv(hiring_goal_id: UUID, repo: RepoDep, file: UploadFile = File(...)) -> PreviewOut:
    """Nothing is written: the columns, a suggested mapping and a few rows."""
    await _published_goal(repo, hiring_goal_id)
    parsed = await _read(file)
    detected = spreadsheet.detect_source(parsed.headers)
    return PreviewOut(
        headers=parsed.headers,
        suggested_mapping=csv_import.suggest_mapping(parsed.headers),
        fields=[FieldOut(key=k, label=label) for k, (label, _) in csv_import.FIELDS.items()],
        sample=parsed.rows[:5],
        row_count=len(parsed.rows),
        truncated=parsed.truncated,
        max_rows=csv_import.MAX_ROWS,
        detected_source=detected,
        detected_source_label=spreadsheet.SOURCES.get(detected) if detected else None,
    )


@router.post("/import", response_model=ImportOut, status_code=201)
async def import_csv(
    hiring_goal_id: UUID,
    db: DbDep,
    repo: RepoDep,
    arq_pool: ArqDep,
    file: UploadFile = File(...),
    mapping: str = Form(...),
) -> ImportOut:
    """Each row stands alone: a bad row is reported, never blocks the others.
    Nobody is contacted; each new person is read from what the row says."""
    await _published_goal(repo, hiring_goal_id)
    parsed = await _read(file)
    try:
        chosen: dict[str, Any] = json.loads(mapping)
        if not isinstance(chosen, dict):
            raise ValueError
        chosen = {str(k): str(v) for k, v in chosen.items() if v}
        csv_import.validate_mapping(chosen, parsed.headers)
    except (ValueError, TypeError) as exc:
        message = str(exc) if str(exc) else "The column mapping could not be read."
        raise DomainError("csv_mapping_invalid", message, 422) from exc

    detected = spreadsheet.detect_source(parsed.headers)
    reading_label = spreadsheet.SOURCES.get(detected, SOURCE_LABEL) if detected else SOURCE_LABEL
    existing = await _people_on_role(db, repo, hiring_goal_id)
    errors: list[RowErrorOut] = []
    notes: list[RowErrorOut] = []
    imported = already = 0
    jobs: list[Any] = []
    seen_emails: dict[str, int] = {}
    for index, row in enumerate(parsed.rows):
        row_number = parsed.numbers[index]
        result = csv_import.interpret(row_number, row, chosen, source_platform=detected)
        if result.status == "error":
            errors.append(RowErrorOut(row=row_number, reason=result.reason or "Invalid row."))
            continue
        if result.email and result.email in seen_emails:
            errors.append(RowErrorOut(row=row_number, reason=f"Same email as row {seen_emails[result.email]}."))
            continue
        if result.email:
            seen_emails[result.email] = row_number
        elif _already_on_role(result, existing):
            # No email to deduplicate on: the same LinkedIn URL, phone, or
            # (failing those) exact name already on this role is the same person.
            already += 1
            continue
        try:
            async with db.begin_nested():
                created = await create_candidate_application(
                    db,
                    repo,
                    hiring_goal_id=hiring_goal_id,
                    data=CreateCandidateInput(
                        name=result.name,
                        email=result.email,
                        source=CandidateSource.CSV_IMPORT,
                        normalized_profile=result.profile,
                    ),
                    pay=result.pay,
                )
                candidate = await repo.get_candidate(created.candidate_id)
                application = await repo.get_application(created.application_id)
                queued = await queue_for_reading(
                    db,
                    repo,
                    candidate=candidate,
                    application=application,
                    hiring_goal_id=hiring_goal_id,
                    source=reading_label,
                )
        except ConflictError:
            already += 1
            # They're here already; the file may still say what nobody had recorded.
            if result.pay and result.email and (known := await repo.get_candidate_by_email_hash(email_hash(result.email))):
                before = known.pay or {}
                known.pay = compensation.merge(before, result.pay)
                changed = [f"{label[0].lower()}{label[1:]} {known.pay[k]['text']}" for k, label in compensation.FIELDS.items()
                           if (known.pay.get(k) or {}).get("text") != (before.get(k) or {}).get("text")]
                if changed:
                    notes.append(RowErrorOut(row=row_number, reason=(
                        f"{known.name or result.name or 'Someone'} was already on this role. I added what your file says: {', '.join(changed)}.")))
            continue
        imported += 1
        if result.note:
            notes.append(RowErrorOut(row=row_number, reason=result.note))
        existing.add_person(result)
        if queued is not None:
            jobs.append(queued[1])
    await commit_then_enqueue(db, arq_pool, jobs)
    return ImportOut(
        imported=imported, already_on_role=already, reading=len(jobs), errors=errors, notes=notes, truncated=parsed.truncated
    )
