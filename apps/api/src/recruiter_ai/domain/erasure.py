"""Candidate data rights: export and erasure (G-15, D5: India, DPDP Act 2023).

Erasure removes everything that identifies a person or records what they
wrote: identity, resume files and text, embeddings, quotes, screening answers,
recipient addresses and free-text reasons that can quote them. It keeps a
non-identifying skeleton (ids, stages, lanes, timestamps, states) so counts and
the audit of who decided what, when, stay intact.

Before anything is scrubbed, every way the person could still be contacted or
processed is closed: pending and approved screening emails are declined (the
send task refuses anything not APPROVED), and queued or waiting jobs are
cancelled. Erasure is idempotent.

It also wins over work in progress (`erasure_guard`): the person's row is locked
first, so a reading that is about to write either finishes and is then cleared,
or finds the person erased and stops. `erasure_check` looks every night for
anything left, using the same table of personal columns as the erasure itself.
`erasure_log` keeps a list outside the database, so that a restored backup does
not bring anyone back.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Text, cast, func, null, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.candidates import anonymize_candidate_pii
from recruiter_ai.domain.enums import CommunicationStatus, ProcessingJobStatus, ScreeningSessionStatus
from recruiter_ai.domain.erasure_guard import keep_chat_out
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import (
    CandidateEvidence,
    Decision,
    RequirementJudgment,
    ResumeArtifact,
    ResumeChunk,
    ResumeDocument,
)
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.investigation import (
    CandidateScreeningResponse,
    Investigation,
    InvestigationCommunication,
    ScreeningQuestion,
    ScreeningResponse,
    ScreeningSession,
)
from recruiter_ai.domain.models.journey import (
    CandidateMessage,
    Interview,
    InterviewFeedback,
    InterviewFeedbackRequest,
    InboundEmail,
    InterviewBrief,
    RoleReviewResponse,
    InterviewNote,
)
from recruiter_ai.domain.models.search_room import TwinConversation, TwinMessage
from recruiter_ai.domain.models.sourcing import SourcingCandidateLink
from recruiter_ai.domain.models.twin_run import TimelineEvent, TwinRun
from recruiter_ai.domain.models.user import PilotFeedback

logger = logging.getLogger(__name__)

ERASED = "[erased]"
ERASURE_VERSION = "erase-v3"
_JOB_NOTE = "The candidate's data was erased on request."

# What each table holds about a person, and what replaces it. The erasure writes
# these values and the nightly check looks for anything else, so the two cannot
# drift apart. A column that holds someone's words belongs here
# (tests/test_erasure_wins_over_reading.py fails when one is missing).
BY_APPLICATION: dict[str, tuple[Any, dict[str, Any]]] = {
    "evidence": (CandidateEvidence, {"verbatim_text": ERASED, "relevance": None, "function_relevance": None}),
    "judgments": (RequirementJudgment, {"reason": ERASED, "unknowns": [], "contradictions": []}),
    # function_state quotes the person's job titles.
    "decisions": (Decision, {"reason": ERASED, "function_state": None}),
    "timeline": (TimelineEvent, {"why": ERASED, "event_data": {}}),
    "attention": (AttentionItem, {"context": {}}),
    "twin_runs": (TwinRun, {"context_snapshot": {}, "steps": [], "errors": [], "planned_actions": []}),
    "investigations": (Investigation, {"question": ERASED, "reason": ERASED}),
    "screening_questions": (ScreeningQuestion, {"question_text": ERASED, "reason": ERASED}),
    "screening_responses": (ScreeningResponse, {"response_text": ERASED}),
    "screening_sessions": (ScreeningSession, {"purpose": ERASED}),
    "candidate_screening_responses": (CandidateScreeningResponse, {"response_text": ERASED}),
    "processing_job_errors": (CandidateProcessingJob, {"last_error_detail": _JOB_NOTE}),
    "candidate_messages": (CandidateMessage, {
        "recipient_email": None, "approved_recipient_email": None, "subject": ERASED, "body": ERASED, "fixed_block": "",
        "error_detail": None, "link_token_hash": None}),
    "interviews": (Interview, {"candidate_note": None, "status_reason": None}),
    "interview_feedback": (InterviewFeedback, {
        "ratings": [], "strengths": ERASED, "concerns": ERASED, "observations": ERASED, "comments": ERASED}),
    "interview_notes": (InterviewNote, {"title": ERASED, "body": ERASED, "file_name": None, "candidate_speaker": None}),
    "role_review_responses": (RoleReviewResponse, {"note": "", "reply": None}),
    "interview_briefs": (InterviewBrief, {"content": {}, "error": None}),
}
BY_CANDIDATE: dict[str, tuple[Any, dict[str, Any]]] = {
    "sourcing_links": (SourcingCandidateLink, {"external_profile_url": None}),
    "resume_artifacts": (ResumeArtifact, {"extracted_text": None, "file_name": ERASED, "s3_key": ERASED}),
    "resume_documents": (ResumeDocument, {"text": "", "doc_metadata": {}}),
}
IDENTITY: dict[str, Any] = {"name": None, "email": None, "email_hash": None, "normalized_profile": {}, "pay": {}}


def personal_columns() -> set[str]:
    """table.column for everything the erasure clears on a person's own rows."""
    found = {f"candidates.{c}" for c in IDENTITY}
    for model, blanks in [*BY_APPLICATION.values(), *BY_CANDIDATE.values()]:
        found |= {f"{model.__tablename__}.{c}" for c in blanks}
    return found


def _blanks(blanks: dict[str, Any]) -> dict[str, Any]:
    # A plain None in a JSON column would be stored as the JSON value null.
    return {k: null() if v is None else v for k, v in blanks.items()}


_OPEN_JOB_STATES = (
    ProcessingJobStatus.QUEUED.value,
    ProcessingJobStatus.RUNNING.value,
    ProcessingJobStatus.RETRY_WAIT.value,
    ProcessingJobStatus.WAITING.value,
)
_UNSENT_COMMUNICATION_STATES = (
    CommunicationStatus.PREPARED.value,
    CommunicationStatus.PENDING_APPROVAL.value,
    CommunicationStatus.APPROVED.value,
    CommunicationStatus.FAILED.value,
)
_OPEN_SCREENING_STATES = (
    ScreeningSessionStatus.PLANNED.value,
    ScreeningSessionStatus.ACTIVE.value,
    ScreeningSessionStatus.WAITING.value,
)


class CandidateNotFound(Exception):
    pass


@dataclass
class ErasureResult:
    candidate_id: UUID
    already_erased: bool
    applications: int = 0
    files_deleted: int = 0
    emails_stopped: int = 0
    jobs_cancelled: int = 0
    counts: dict[str, int] = field(default_factory=dict)


async def _candidate(session: AsyncSession, organization_id: UUID, candidate_id: UUID, *, lock: bool = False) -> Candidate:
    stmt = select(Candidate).where(Candidate.id == candidate_id, Candidate.organization_id == organization_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    candidate = (await session.execute(stmt)).scalar_one_or_none()
    if candidate is None:
        raise CandidateNotFound(str(candidate_id))
    return candidate


async def _application_ids(session: AsyncSession, organization_id: UUID, candidate_id: UUID, *, lock: bool = False) -> list[UUID]:
    stmt = select(CandidateApplication.id).where(
        CandidateApplication.candidate_id == candidate_id, CandidateApplication.organization_id == organization_id,
    ).order_by(CandidateApplication.id)
    # Every row about an application refers to it, so this lock also waits for
    # inserts made by code that never asked `hold_person`.
    return list((await session.execute(stmt.with_for_update() if lock else stmt)).scalars())


async def erase_candidate(
    session: AsyncSession,
    *,
    organization_id: UUID,
    candidate_id: UUID,
    actor_user_id: UUID | None,
    delete_file=None,
) -> ErasureResult:
    """Erase one person in one organization. The caller commits.

    `delete_file(key)` removes a stored file; files are deleted only when no
    other un-erased resume in the organization points at the same key.
    """
    # Locked first: a write about this person that has begun finishes before we
    # look at anything, and none can begin until we are done (erasure_guard).
    candidate = await _candidate(session, organization_id, candidate_id, lock=True)
    name = (candidate.name or "").strip()
    email = (candidate.email or "").strip().lower()
    app_ids = await _application_ids(session, organization_id, candidate_id, lock=True)
    result = ErasureResult(candidate_id=candidate_id, already_erased=candidate.pii_cleared_at is not None)
    result.applications = len(app_ids)

    # Written down outside the database first (F13). If that fails, nothing is erased.
    from recruiter_ai.domain.erasure_log import write_down

    await write_down(organization_id, candidate_id, candidate.pii_cleared_at or datetime.now(UTC))

    inv_ids = list(
        (
            await session.execute(
                select(Investigation.id).where(
                    Investigation.application_id.in_(app_ids), Investigation.organization_id == organization_id
                )
            )
        ).scalars()
    ) if app_ids else []

    # 1. Close every way the person could still be contacted or processed.
    if inv_ids:
        res = await session.execute(
            update(InvestigationCommunication)
            .where(
                InvestigationCommunication.investigation_id.in_(inv_ids),
                InvestigationCommunication.status.in_(_UNSENT_COMMUNICATION_STATES),
            )
            .values(status=CommunicationStatus.DECLINED.value, declined_by_user_id=actor_user_id, declined_at=datetime.now(UTC))
        )
        result.emails_stopped = res.rowcount or 0
    if app_ids:
        # D26: unsent rejection and interview emails, and open interviews.
        res = await session.execute(
            update(CandidateMessage)
            .where(
                CandidateMessage.application_id.in_(app_ids),
                CandidateMessage.organization_id == organization_id,
                CandidateMessage.status.in_(("draft", "approved", "failed")),
            )
            .values(status="cancelled", cancelled_by_user_id=actor_user_id, cancelled_at=datetime.now(UTC))
        )
        result.emails_stopped += res.rowcount or 0
        await session.execute(
            update(Interview)
            .where(
                Interview.application_id.in_(app_ids),
                Interview.organization_id == organization_id,
                Interview.status.in_(("draft", "proposed", "confirmed")),
            )
            .values(status="cancelled", updated_at=datetime.now(UTC))
        )
        # D31: an open feedback link shows the candidate's name to someone
        # outside the workspace; it stops working now.
        await session.execute(
            update(InterviewFeedbackRequest)
            .where(
                InterviewFeedbackRequest.application_id.in_(app_ids),
                InterviewFeedbackRequest.organization_id == organization_id,
                InterviewFeedbackRequest.status == "open",
            )
            .values(status="cancelled", cancelled_at=datetime.now(UTC))
        )
        # D28: calendar events name the candidate; the worker's sweep removes
        # every one Recruiter AI created for this person (upcoming or past).
        await session.execute(
            update(Interview)
            .where(
                Interview.application_id.in_(app_ids),
                Interview.organization_id == organization_id,
                Interview.calendar_event_id.is_not(None),
            )
            .values(calendar_sync_state="remove_pending", calendar_sync_attempts=0)
        )
        res = await session.execute(
            update(CandidateProcessingJob)
            .where(
                CandidateProcessingJob.application_id.in_(app_ids),
                CandidateProcessingJob.organization_id == organization_id,
                CandidateProcessingJob.status.in_(_OPEN_JOB_STATES),
            )
            .values(
                status=ProcessingJobStatus.CANCELLED.value,
                lease_expires_at=None,
                next_retry_at=None,
                completed_at=datetime.now(UTC),
                last_error_code="ERASED",
                last_error_detail=_JOB_NOTE,
            )
        )
        result.jobs_cancelled = res.rowcount or 0
        # A question already sent can no longer be answered.
        await session.execute(
            update(ScreeningSession)
            .where(
                ScreeningSession.application_id.in_(app_ids),
                ScreeningSession.organization_id == organization_id,
                ScreeningSession.status.in_(_OPEN_SCREENING_STATES),
            )
            .values(status=ScreeningSessionStatus.CANCELLED.value, completed_at=datetime.now(UTC))
        )
        await session.execute(
            update(CandidateApplication).where(CandidateApplication.id.in_(app_ids)).values(waiting_for="none"))

    # 2. Files, then text and embeddings.
    artifacts = list(
        (
            await session.execute(
                select(ResumeArtifact).where(
                    ResumeArtifact.candidate_id == candidate_id, ResumeArtifact.organization_id == organization_id
                )
            )
        ).scalars()
    )
    for artifact in artifacts:
        key = artifact.s3_key
        if key and key != ERASED and delete_file is not None:
            shared = (
                await session.execute(
                    select(ResumeArtifact.id)
                    .join(Candidate, Candidate.id == ResumeArtifact.candidate_id)
                    .where(
                        ResumeArtifact.s3_key == key,
                        ResumeArtifact.organization_id == organization_id,
                        ResumeArtifact.candidate_id != candidate_id,
                        Candidate.pii_cleared_at.is_(None),
                    )
                    .limit(1)
                )
            ).first()
            if shared is None:
                try:
                    await delete_file(key)
                    result.files_deleted += 1
                except FileNotFoundError:
                    pass

    doc_ids = list(
        (
            await session.execute(
                select(ResumeDocument.id).where(
                    ResumeDocument.candidate_id == candidate_id, ResumeDocument.organization_id == organization_id
                )
            )
        ).scalars()
    )
    counts: dict[str, int] = {}

    async def _apply(label: str, stmt) -> None:
        res = await session.execute(stmt)
        counts[label] = res.rowcount or 0

    if doc_ids:
        from sqlalchemy import delete

        await _apply("resume_chunks", delete(ResumeChunk).where(ResumeChunk.document_id.in_(doc_ids)))
    for label, (model, blanks) in BY_CANDIDATE.items():
        await _apply(label, update(model).where(
            model.candidate_id == candidate_id, model.organization_id == organization_id).values(**_blanks(blanks)))
    also: dict[str, dict[str, Any]] = {
        "attention": {"status": "resolved", "resolved_at": datetime.now(UTC), "resolved_by": actor_user_id},
        "interview_briefs": {"status": "failed"},
    }
    if app_ids:
        for label, (model, blanks) in BY_APPLICATION.items():
            where = [model.application_id.in_(app_ids)]
            if hasattr(model, "organization_id"):
                where.append(model.organization_id == organization_id)
            await _apply(label, update(model).where(*where).values(**_blanks(blanks), **also.get(label, {})))
    if inv_ids:
        await _apply("communications", update(InvestigationCommunication).where(
            InvestigationCommunication.investigation_id.in_(inv_ids)).values(approved_recipient_email=None, error_detail=None))
    if email:
        # Someone who emailed their own resume in is recorded as its sender.
        await _apply("inbound_emails", update(InboundEmail).where(
            InboundEmail.organization_id == organization_id, func.lower(InboundEmail.sender) == email).values(sender=ERASED))

    # 3. The Twin's chats.
    await keep_chat_out(session, organization_id)
    counts["twin_messages_about_them"] = await _clean_chats(session, organization_id, candidate_id, app_ids, name)

    # 3a. A chat anywhere in the organization may name the person: replace the name in this
    # organization's messages.
    if len(name) >= 3:
        messages = list(
            (
                await session.execute(
                    select(TwinMessage).where(
                        TwinMessage.organization_id == organization_id, TwinMessage.content.ilike(f"%{name}%")
                    )
                )
            ).scalars()
        )
        for m in messages:
            m.content = _replace_name(m.content, name)
            m.blocks = _replace_name_json(m.blocks, name)
            m.sources = _replace_name_json(m.sources, name)
        counts["twin_messages"] = len(messages)

    # 3b. Recruiters refer to people by first or last name ("reject Rahul").
    # In the chats of the searches this person applied to, replace each name
    # part as a whole word. Over-redaction is the safe side of an erasure.
    parts = [p for p in re.split(r"\s+", name) if len(p) >= 3]
    if parts and app_ids:
        goal_ids = list(
            (
                await session.execute(
                    select(CandidateApplication.hiring_goal_id).where(
                        CandidateApplication.id.in_(app_ids), CandidateApplication.organization_id == organization_id
                    )
                )
            ).scalars()
        )
        part_rx = re.compile(r"\b(" + "|".join(re.escape(p) for p in parts) + r")\b", re.IGNORECASE)
        scoped = list(
            (
                await session.execute(
                    select(TwinMessage)
                    .join(TwinConversation, TwinConversation.id == TwinMessage.conversation_id)
                    .where(
                        TwinMessage.organization_id == organization_id,
                        TwinConversation.hiring_goal_id.in_(goal_ids),
                        or_(*[TwinMessage.content.ilike(f"%{p}%") for p in parts]),
                    )
                )
            ).scalars()
        )
        for m in scoped:
            m.content = _replace_parts(m.content, part_rx)
            m.blocks = _replace_parts_json(m.blocks, part_rx)
            m.sources = _replace_parts_json(m.sources, part_rx)
        counts["twin_messages_name_parts"] = len(scoped)

    # 3c. A "Report a problem" message may name the person ("Priya's resume
    # didn't load"). Replace each name part as a whole word. A copy already
    # emailed to the support address cannot be recalled.
    if parts:
        part_rx = re.compile(r"\b(" + "|".join(re.escape(p) for p in parts) + r")\b", re.IGNORECASE)
        reports = list(
            (
                await session.execute(
                    select(PilotFeedback).where(
                        PilotFeedback.organization_id == organization_id,
                        or_(*[PilotFeedback.message.ilike(f"%{p}%") for p in parts]),
                    )
                )
            ).scalars()
        )
        for r in reports:
            r.message = _replace_parts(r.message, part_rx) or ""
        counts["feedback_reports"] = len(reports)

        # 3d. D30: what Recruiter AI staff wrote about this workspace in the admin
        # dashboard (a note on a report, a reason in the audit log) may quote the same name. Same whole-word replacement.
        from recruiter_ai.domain.models.platform import PlatformAuditEvent

        staff_written = 0
        for r in (
            await session.execute(
                select(PilotFeedback).where(
                    PilotFeedback.organization_id == organization_id,
                    or_(*[PilotFeedback.internal_note.ilike(f"%{p}%") for p in parts]),
                )
            )
        ).scalars():
            r.internal_note = _replace_parts(r.internal_note, part_rx)
            staff_written += 1
        for e in (
            await session.execute(select(PlatformAuditEvent).where(PlatformAuditEvent.organization_id == organization_id))
        ).scalars():
            reason = _replace_parts(e.reason, part_rx) if e.reason else e.reason
            details = _replace_parts_json(e.details, part_rx) if e.details is not None else None
            if reason != e.reason or details != e.details:
                e.reason, e.details = reason, details
                staff_written += 1
        counts["staff_notes"] = staff_written

    # 4. Identity last.
    anonymize_candidate_pii(candidate)
    result.counts = counts
    logger.info(
        "candidate_erased organization_id=%s candidate_id=%s actor=%s applications=%s files=%s emails_stopped=%s version=%s",
        organization_id, candidate_id, actor_user_id, result.applications, result.files_deleted,
        result.emails_stopped, ERASURE_VERSION,
    )
    return result


def _name_parts(name: str) -> re.Pattern[str] | None:
    parts = [p for p in re.split(r"\s+", name) if len(p) >= 3]
    return re.compile(r"\b(" + "|".join(re.escape(p) for p in parts) + r")\b", re.IGNORECASE) if parts else None


def _without_person(value: Any, ids: set[str], rx: re.Pattern[str] | None) -> Any:
    """`value` with every card, quote or source about the person removed (None: it
    was all about them). Cards and quotes don't repeat the name in the message text."""
    if isinstance(value, dict):
        own = {str(value[k]) for k in ("candidate_id", "application_id", "id") if value.get(k)}
        named = [value.get(k) for k in ("candidate_name", "name", "label")]
        # Someone else's card stays, even when they share a name.
        if own & ids or (not own and rx is not None and any(isinstance(n, str) and rx.search(n) for n in named)):
            return None
        out = {k: _without_person(v, ids, rx) for k, v in value.items()}
        return {k: v for k, v in out.items() if v is not None or value[k] is None}
    if isinstance(value, list):
        return [v for v in (_without_person(v, ids, rx) for v in value) if v is not None]
    return _replace_parts(value, rx) if isinstance(value, str) and rx is not None else value


async def _clean_chats(session: AsyncSession, organization_id: UUID, candidate_id: UUID, app_ids: list[UUID], name: str) -> int:
    """Messages that point at the person by id or by name: their cards, quotes and
    sources go; an answer about nobody else goes entirely."""
    ids = {str(candidate_id), *map(str, app_ids)}
    rx = _name_parts(name)
    goals = select(CandidateApplication.hiring_goal_id).where(CandidateApplication.id.in_(app_ids))
    in_goals = select(TwinConversation.id).where(
        TwinConversation.organization_id == organization_id, TwinConversation.hiring_goal_id.in_(goals))
    look_for = [*ids, *([p for p in re.split(r"\s+", name) if len(p) >= 3] if rx else [])]
    stored = [cast(c, Text) for c in (TwinMessage.blocks, TwinMessage.sources, TwinMessage.tool_calls)]
    touched = 0
    for m in (await session.execute(select(TwinMessage).where(
            TwinMessage.organization_id == organization_id, TwinMessage.conversation_id.in_(in_goals),
            or_(*[c.ilike(f"%{w}%") for c in stored for w in look_for])))).scalars():
        cited = set(re.findall(r'"(?:candidate_id|application_id)": "([^"]+)"', json.dumps([m.blocks, m.sources])))
        focus = (m.tool_calls or {}).get("focus") if isinstance(m.tool_calls, dict) else None
        cited |= {str(i) for i in (focus or {}).get("candidate_ids") or []}
        cited |= {str(s.get("id")) for s in m.sources or [] if s.get("type") in ("evaluation", "evidence", "resume") and s.get("id")}
        if m.role == "assistant" and cited & ids and not cited - ids:
            m.content, m.blocks, m.sources = ERASED, [{"type": "text", "content": ERASED}], []
        else:
            blocks = _without_person(m.blocks, ids, rx)
            m.blocks = [{"type": "text", "content": ERASED}] if m.blocks and not blocks else blocks
            m.sources = _without_person(m.sources, ids, rx)
            if m.role == "assistant" and m.content.lstrip().startswith("["):
                m.content = json.dumps(m.blocks)  # an answer without prose keeps its cards as its text
        m.tool_calls = _without_person(m.tool_calls, ids, rx)
        touched += 1
    if rx is not None:
        for c in (await session.execute(select(TwinConversation).where(TwinConversation.id.in_(in_goals)))).scalars():
            if c.title and rx.search(c.title):
                c.title = _replace_parts(c.title, rx)
                touched += 1
    return touched


def _replace_name(text: str | None, name: str) -> str | None:
    if not text:
        return text
    import re

    return re.sub(re.escape(name), ERASED, text, flags=re.IGNORECASE)


def _replace_parts(text: str | None, rx: "re.Pattern[str]") -> str | None:
    return rx.sub(ERASED, text) if text else text


def _replace_parts_json(value: Any, rx: "re.Pattern[str]") -> Any:
    if isinstance(value, str):
        return _replace_parts(value, rx)
    if isinstance(value, list):
        return [_replace_parts_json(v, rx) for v in value]
    if isinstance(value, dict):
        return {k: _replace_parts_json(v, rx) for k, v in value.items()}
    return value


def _replace_name_json(value: Any, name: str) -> Any:
    if isinstance(value, str):
        return _replace_name(value, name)
    if isinstance(value, list):
        return [_replace_name_json(v, name) for v in value]
    if isinstance(value, dict):
        return {k: _replace_name_json(v, name) for k, v in value.items()}
    return value


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


async def export_candidate(session: AsyncSession, *, organization_id: UUID, candidate_id: UUID) -> dict[str, Any]:
    """Everything this organization holds about one person, as plain data."""
    candidate = await _candidate(session, organization_id, candidate_id)
    apps = list(
        (
            await session.execute(
                select(CandidateApplication, HiringGoal.title)
                .join(HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id)
                .where(
                    CandidateApplication.candidate_id == candidate_id,
                    CandidateApplication.organization_id == organization_id,
                )
                .order_by(CandidateApplication.created_at)
            )
        ).all()
    )
    out_apps = []
    for app, title in apps:
        rows = lambda model, *order: select(model).where(  # noqa: E731
            model.application_id == app.id, model.organization_id == organization_id
        ).order_by(*order)
        artifacts = (await session.execute(rows(ResumeArtifact, ResumeArtifact.created_at))).scalars().all()
        evidence = (await session.execute(rows(CandidateEvidence, CandidateEvidence.created_at))).scalars().all()
        judgments = (await session.execute(rows(RequirementJudgment, RequirementJudgment.created_at))).scalars().all()
        decisions = (await session.execute(rows(Decision, Decision.created_at))).scalars().all()
        questions = (await session.execute(rows(ScreeningQuestion, ScreeningQuestion.created_at))).scalars().all()
        answers = (await session.execute(rows(ScreeningResponse, ScreeningResponse.created_at))).scalars().all()
        investigations = (await session.execute(rows(Investigation, Investigation.created_at))).scalars().all()
        comms = []
        if investigations:
            comms = (
                await session.execute(
                    select(InvestigationCommunication).where(
                        InvestigationCommunication.investigation_id.in_([i.id for i in investigations])
                    )
                )
            ).scalars().all()
        messages = (await session.execute(rows(CandidateMessage, CandidateMessage.created_at))).scalars().all()
        interviews = (await session.execute(rows(Interview, Interview.created_at))).scalars().all()
        feedback = (await session.execute(rows(InterviewFeedback, InterviewFeedback.created_at))).scalars().all()
        notes = (await session.execute(rows(InterviewNote, InterviewNote.created_at))).scalars().all()
        briefs = (await session.execute(rows(InterviewBrief, InterviewBrief.created_at))).scalars().all()
        out_apps.append({
            "application_id": str(app.id),
            "search": title,
            "source": app.source,
            "stage": app.stage,
            "lane": app.current_lane,
            "created_at": _iso(app.created_at),
            "resumes": [
                {"file_name": a.file_name, "uploaded_at": _iso(a.created_at), "text": a.extracted_text} for a in artifacts
            ],
            "evidence": [
                {"quote": e.verbatim_text, "state": e.state, "verified": e.verified, "at": _iso(e.created_at)} for e in evidence
            ],
            "judgments": [{"state": j.state, "reason": j.reason, "at": _iso(j.created_at)} for j in judgments],
            "decisions": [
                {"type": d.decision_type, "lane": d.lane, "reason": d.reason, "by": d.created_by, "at": _iso(d.created_at)}
                for d in decisions
            ],
            "screening_questions": [{"question": q.question_text, "at": _iso(q.created_at)} for q in questions],
            "screening_answers": [{"answer": a.response_text, "at": _iso(a.created_at)} for a in answers],
            "emails": [
                {"status": c.status, "to": c.approved_recipient_email, "sent_at": _iso(c.sent_at)} for c in comms
            ],
            "messages": [
                {"kind": m.kind, "status": m.status, "to": m.recipient_email, "subject": m.subject, "body": m.body,
                 "details": m.fixed_block, "sent_at": _iso(m.sent_at)}
                for m in messages
            ],
            "interviews": [
                {"type": i.interview_type, "status": i.status, "interviewer": i.interviewer_name,
                 "offered_times": [s["start"] for s in (i.proposed_slots or [])], "confirmed_start": _iso(i.confirmed_start),
                 "timezone": i.timezone, "candidate_note": i.candidate_note}
                for i in interviews
            ],
            "interview_feedback": [
                {"interviewer": f.interviewer_name, "type": f.interview_type, "date": f.interview_date, "status": f.status,
                 "ratings": f.ratings, "strengths": f.strengths, "concerns": f.concerns, "observations": f.observations,
                 "recommendation": f.recommendation, "comments": f.comments, "submitted_at": _iso(f.submitted_at)}
                for f in feedback
            ],
            "interview_notes": [
                {"kind": n.kind, "source": n.source, "title": n.title, "text": n.body, "at": _iso(n.created_at)} for n in notes
            ],
            "hiring_manager_answers": [{"answer": r.verdict, "note": r.note, "reply": r.reply, "at": _iso(r.updated_at)} for r in (
                await session.execute(rows(RoleReviewResponse, RoleReviewResponse.created_at))).scalars()],
            "interview_briefs": [{"status": b.status, "content": b.content, "at": _iso(b.created_at)} for b in briefs],
        })
    return {
        "export_version": ERASURE_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "candidate": {
            "candidate_id": str(candidate.id),
            "name": candidate.name,
            "email": candidate.email,
            "source": candidate.source,
            "profile": candidate.normalized_profile,
            "pay_and_notice_period": {k: v for k, v in (candidate.pay or {}).items() if isinstance(v, dict)},
            "added_at": _iso(candidate.created_at),
            "erased_at": _iso(candidate.pii_cleared_at),
        },
        "applications": out_apps,
    }
