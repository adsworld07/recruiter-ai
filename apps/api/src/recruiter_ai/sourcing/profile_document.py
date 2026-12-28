"""S2 (G-22, D20): a profile imported without a resume is still read.

Details typed into the browser extension, or a CSV row, used to
create an application that nothing ever evaluated. The imported fields are
written into a plain-text document, labelled as self-reported profile data,
and that document goes through the same pipeline as a resume: the same
extraction, the same verifier (every quote must occur in this text), the same
judgment. Nothing is invented: a field that was not imported is not written.

Recruiter notes are never part of it: they are the recruiter's words, not the
candidate's, and must not become evidence about the candidate.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from recruiter_ai.domain.enums import ProcessingJobStage, ProcessingJobStatus
from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.infra.storage import store_file

PROFILE_MIME = "text/plain"
HEADER = "SELF-REPORTED PROFILE (imported from {source}; not a resume)"
NOTES_MARKER = "--- Recruiter Notes ---"


def _value(field: Any) -> str:
    return "" if field is None or isinstance(field, (dict, list)) else str(field).strip()


def build(normalized_profile: dict[str, Any], *, name: str | None, source: str) -> str | None:
    """The document text, or None when there is nothing to read beyond a name."""
    profile = normalized_profile or {}
    raw = profile.get("raw") if isinstance(profile.get("raw"), dict) else {}
    about = _value(profile.get("summary")).split(NOTES_MARKER)[0].strip()

    body: list[str] = []
    title, company = _value(profile.get("title")), _value(profile.get("company"))
    location = _value(profile.get("location"))
    if location:
        body.append(f"Location: {location}")
    if about:
        body += ["", "About", about]
    # A spreadsheet's experience column: free text, one entry, carried as written.
    experience = [text for e in raw.get("experience") or [] if (text := _value(e.get("title")))]
    # The current role, written the way a resume writes a job, so its title can
    # be read as a job title. Not repeated when the history already has it.
    current = f"{title}{', ' + company if company and title else company} (current)" if (title or company) else ""
    if current and not any(title and title in line for line in experience):
        experience = [current, *experience]
    if experience:
        body += ["", "Experience", *experience]
    skills = profile.get("skills") or []
    if isinstance(skills, str):
        skills = [s.strip() for s in skills.split(",") if s.strip()]
    if skills:
        body += ["", f"Skills: {', '.join(str(s) for s in skills)}"]

    if not body:
        return None
    lines = [HEADER.format(source=source or "a profile"), name.strip() if name and name.strip() else "", *body]
    return "\n".join(line for line in lines if line is not None).strip() + "\n"


async def queue_for_reading(
    db,
    repo,
    *,
    candidate,
    application,
    hiring_goal_id,
    source: str,
) -> tuple[str, Any] | None:
    """Store the profile document and queue the same pipeline a resume uses.

    Returns (status, job_id) or None when there is nothing to read or the
    application already has a document. The job is queued after commit by the
    caller (G-08)."""
    existing = (
        await db.execute(
            repo.scoped(
                select(ResumeArtifact.id).where(ResumeArtifact.application_id == application.id).limit(1),
                ResumeArtifact.organization_id,
            )
        )
    ).first()
    if existing is not None:
        return None
    text = build(candidate.normalized_profile or {}, name=candidate.name, source=source)
    if text is None:
        await _ask_for_a_document(db, repo, application=application, hiring_goal_id=hiring_goal_id)
        return None
    data = text.encode("utf-8")
    sha = hashlib.sha256(data).hexdigest()
    key = await store_file(sha, data, organization_id=repo.organization_id)
    artifact = ResumeArtifact(
        id=uuid4(),
        organization_id=repo.organization_id,
        candidate_id=candidate.id,
        application_id=application.id,
        s3_key=key,
        content_sha256=sha,
        file_name=f"Self-reported profile ({source}).txt",
        mime_type=PROFILE_MIME,
        parse_status="pending",
        # Read as written: the parse stage uses this text instead of re-reading the file.
        extracted_text=text,
    )
    db.add(artifact)
    await db.flush()
    job = CandidateProcessingJob(
        id=uuid4(),
        organization_id=repo.organization_id,
        hiring_goal_id=hiring_goal_id,
        application_id=application.id,
        resume_artifact_id=artifact.id,
        status=ProcessingJobStatus.QUEUED.value,
        current_stage=ProcessingJobStage.RECEIVED.value,
    )
    db.add(job)
    db.add(
        TimelineEvent(
            organization_id=repo.organization_id,
            application_id=application.id,
            twin_run_id=None,
            title="Reading a self-reported profile",
            why=(
                f"No resume was attached, so I'm reading the profile imported from {source}. "
                "It is the candidate's own description, not a resume."
            ),
            event_data={"source": source},
            sort_key=int(datetime.now(UTC).timestamp()),
            actor="system",
        )
    )
    await db.flush()
    return "processing", job.id


NOTHING_TO_READ = "nothing_to_read"


async def _ask_for_a_document(db, repo, *, application, hiring_goal_id) -> None:
    """Only a name (or email) was imported: there is nothing to judge, so the
    person is put in front of the recruiter instead of looking "in progress"
    forever. Uploading a resume resolves it."""
    from recruiter_ai.domain.models.attention import AttentionItem

    open_item = (
        await db.execute(
            repo.scoped(
                select(AttentionItem.id).where(
                    AttentionItem.application_id == application.id,
                    AttentionItem.status == "open",
                    AttentionItem.reason == NOTHING_TO_READ,
                ),
                AttentionItem.organization_id,
            )
        )
    ).first()
    if open_item is None:
        db.add(AttentionItem(
            organization_id=repo.organization_id,
            hiring_goal_id=hiring_goal_id,
            application_id=application.id,
            status="open",
            priority="attention",
            reason=NOTHING_TO_READ,
            context={
                "kind": NOTHING_TO_READ,
                "title": "Nothing to read yet",
                "description": "Only a name or email was imported. Upload their resume and I'll read it.",
            },
        ))
    application.waiting_for = "recruiter"
    await db.flush()
