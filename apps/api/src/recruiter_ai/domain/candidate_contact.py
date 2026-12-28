"""Correcting a candidate's email address (after a bounce, or a typo).

The new address is never used on an approval given for the old one: every
email to this person that has not gone out (a draft, an approved one waiting,
one that failed or bounced) goes back to a draft addressed to the new address,
and needs the recruiter's approval again. Its send key is renewed, so the
provider can't mistake the new send for the old one. Nothing already sent
changes. Nothing is sent here.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.domain.candidates import email_hash, normalize_email
from recruiter_ai.domain.enums import AttentionStatus, CommunicationStatus
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication
from recruiter_ai.domain.models.journey import CandidateMessage
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.repositories import ConflictError, NotFoundError

_UNSENT_MESSAGE = ("draft", "approved", "failed")
_UNSENT_QUESTION = (
    CommunicationStatus.PENDING_APPROVAL.value, CommunicationStatus.APPROVED.value, CommunicationStatus.FAILED.value,
)


async def correct_email(session, repo, application_id: UUID, new_email: str, *, user_id: UUID, by: str) -> dict:
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")
    cand = await session.get(Candidate, app.candidate_id)
    if cand is None or cand.organization_id != repo.organization_id:
        raise NotFoundError("Application not found")
    email = normalize_email(new_email)
    old = cand.email
    if old and normalize_email(old) == email:
        return {"email": email, "changed": False, "redrafted": 0}
    hashed = email_hash(email)
    other = await repo.get_candidate_by_email_hash(hashed)
    if other is not None and other.id != cand.id:
        raise ConflictError(f"That address is already on {other.name or 'another candidate'}'s record.")

    cand.email, cand.email_hash = email, hashed
    now = datetime.now(UTC)
    stamp = now.strftime("%Y%m%d%H%M%S")
    apps = list((await session.execute(select(CandidateApplication.id).where(
        CandidateApplication.candidate_id == cand.id,
        CandidateApplication.organization_id == repo.organization_id))).scalars())

    redrafted = 0
    msgs = (await session.execute(select(CandidateMessage).where(
        CandidateMessage.application_id.in_(apps), CandidateMessage.status.in_(_UNSENT_MESSAGE),
    ).with_for_update())).scalars()
    for m in msgs:
        m.recipient_email = email
        if m.status != "draft":
            m.status = "draft"
            redrafted += 1
        m.approved_by_user_id = m.approved_at = m.approved_recipient_email = m.approved_content_hash = None
        m.error_detail = None
        m.queued_at = None
        m.queue_failed = False
        m.idempotency_key = f"{m.idempotency_key.split(':to:')[0]}:to:{hashed[:12]}:{stamp}"
        m.updated_at = now

    comms = (await session.execute(
        select(InvestigationCommunication).join(Investigation, Investigation.id == InvestigationCommunication.investigation_id)
        .where(Investigation.application_id.in_(apps), Investigation.organization_id == repo.organization_id,
               InvestigationCommunication.status.in_(_UNSENT_QUESTION)).with_for_update()
    )).scalars()
    for c in comms:
        if c.status != CommunicationStatus.PENDING_APPROVAL.value:
            redrafted += 1
            inv = await session.get(Investigation, c.investigation_id)
            # Approving it again is the recruiter's next step, as when it was first drafted.
            session.add(AttentionItem(
                organization_id=repo.organization_id, hiring_goal_id=inv.hiring_goal_id, application_id=inv.application_id,
                status=AttentionStatus.OPEN.value, priority="attention", reason="screening_approval_required",
                context={"kind": "screening_approval", "communication_id": str(c.id), "investigation_id": str(inv.id),
                         "title": "Approve screening question",
                         "description": f"Their address changed to {email}. Nothing is sent until you approve it."}))
        c.status = CommunicationStatus.PENDING_APPROVAL.value
        c.approved_by_user_id = c.approved_at = c.approved_recipient_email = c.approved_question_id = None
        c.error_detail = None
        c.idempotency_key = f"{c.idempotency_key.split(':to:')[0]}:to:{hashed[:12]}:{stamp}"

    again = (f" {redrafted} unsent {'email goes' if redrafted == 1 else 'emails go'} back to draft for your approval."
             if redrafted else "")
    session.add(TimelineEvent(
        organization_id=repo.organization_id, application_id=app.id, twin_run_id=None,
        title="Email address corrected",
        why=f"{by} changed it from {old or 'none'} to {email}.{again}",
        event_data={"by_user_id": str(user_id), "from": old, "to": email},
        sort_key=150, actor="recruiter",
    ))
    return {"email": email, "changed": True, "redrafted": redrafted}
