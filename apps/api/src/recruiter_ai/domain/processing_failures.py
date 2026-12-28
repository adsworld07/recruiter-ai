"""A candidate the Twin could not finish reading is put in front of a recruiter.

Both ways a processing job can end FAILED (the runtime giving up after its
retries, and recovery of a job whose worker died) used to leave the candidate
unjudged with no "Needs you" item and no digest line: the recruiter saw raw
exception text in a list column, if they looked. Every terminal failure now
raises one open attention item per application, in plain words; retrying the
candidate resolves it.
"""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select

from recruiter_ai.domain.enums import AttentionPriority, AttentionStatus
from recruiter_ai.domain.models.attention import AttentionItem

REASON = "processing_failed"
TITLE = "I couldn't finish reading this resume"

PROVIDER_UNAVAILABLE = (
    "The AI service was unavailable on every attempt, so this candidate has not been judged. "
    "Retry from the candidate panel, or review the resume yourself."
)
UNEXPECTED = (
    "Something went wrong while I was reading this resume, so this candidate has not been judged. "
    "Retry from the candidate panel, or review the resume yourself."
)
INTERRUPTED = (
    "Reading this resume was interrupted (the worker stopped part-way), so this candidate has not been judged. "
    "Retry from the candidate panel, or review the resume yourself."
)


async def raise_processing_failed(session, job, description: str) -> None:
    """Open one attention item for the job's application, unless one is open."""
    already_open = (await session.execute(
        select(AttentionItem.id).where(
            AttentionItem.application_id == job.application_id,
            AttentionItem.status == AttentionStatus.OPEN.value,
            AttentionItem.reason == REASON,
        )
    )).scalars().first()
    if already_open is not None:
        return
    session.add(AttentionItem(
        id=uuid4(),
        organization_id=job.organization_id,
        hiring_goal_id=job.hiring_goal_id,
        application_id=job.application_id,
        status=AttentionStatus.OPEN.value,
        priority=AttentionPriority.ATTENTION.value,
        reason=REASON,
        context={"kind": REASON, "title": TITLE, "description": description, "stage": job.current_stage},
    ))
