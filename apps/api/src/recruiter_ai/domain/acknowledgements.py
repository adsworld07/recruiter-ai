"""B-08: "we have your application", in words the recruiter approved (D37).

The approval covers one text for everyone who applies to this job page; only
the applicant's first name is filled in. The apply form is public, so the name
is treated as hostile: anything that isn't plainly a first name becomes
"there", and one address hears from us at most a few times a day."""

from __future__ import annotations

import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.candidate_messages import MAX_BODY, MAX_SUBJECT, MessageKind, MessageStatus, content_hash, first_name
from recruiter_ai.domain.models.candidate import Candidate
from recruiter_ai.domain.models.journey import CandidateMessage
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.domain.models.user import User

FIRST_NAME = "[first name]"
PER_ADDRESS_A_DAY = 3


def safe_first_name(name: str | None) -> str:
    first = ((name or "").split() or [""])[0]
    plain = first.replace("'", "").replace("’", "").replace("-", "", 1)
    if 1 < len(first) <= 20 and plain and all(unicodedata.category(ch)[0] in "LM" for ch in plain):
        return first_name(first)
    return "there"


def default_text(*, role_title: str, organization: str, sender: str, company: str | None = None) -> tuple[str, str]:
    return (
        f"We have your application for {role_title} at {company or organization}",
        f"Hi {FIRST_NAME},\n\nThank you for applying for the {role_title} role at {company or organization}. "
        "Your application has arrived, and we will read it.\n\n"
        f"If you have a question in the meantime, reply to this email.\n\nKind regards,\n{sender}\n{organization}",
    )


class AcknowledgementIn(BaseModel):
    enabled: bool
    subject: str = Field(default="", max_length=MAX_SUBJECT)
    body: str = Field(default="", max_length=MAX_BODY)

    @model_validator(mode="after")
    def _words(self) -> AcknowledgementIn:
        self.subject, self.body = " ".join(self.subject.split()), self.body.strip()
        if self.enabled and not (self.subject and self.body):
            raise ValueError("Write a subject and a message first.")
        return self


async def describe(
    db: AsyncSession, pj: PublicJob | None, *, role_title: str, sender: str, organization_id: UUID, company: str | None = None
) -> dict[str, Any]:
    org = await db.get(Organization, organization_id)
    ack = pj.acknowledgement if pj else None
    subject, body = default_text(role_title=role_title, organization=org.name, sender=sender, company=company)
    if ack:
        subject, body = ack["subject"], ack["body"]
    approver = await db.get(User, UUID(ack["approved_by_user_id"])) if ack else None
    return {
        "enabled": bool(ack), "subject": subject, "body": body,
        "approved_by": (approver.name or approver.email) if approver else None,
        "approved_at": ack["approved_at"] if ack else None,
        # The title changed after the words were approved: worth another look.
        "names_role": role_title in f"{subject}\n{body}",
    }


def save(pj: PublicJob, data: AcknowledgementIn, *, user_id: UUID) -> None:
    pj.acknowledgement = {
        "subject": data.subject, "body": data.body, "content_hash": content_hash(data.subject, data.body),
        "approved_by_user_id": str(user_id), "approved_at": datetime.now(UTC).isoformat(),
    } if data.enabled else None
    pj.updated_at = datetime.now(UTC)


async def create_for(db: AsyncSession, pj: PublicJob, *, application_id: UUID, candidate_id: UUID) -> UUID | None:
    """An approved message for a new applicant, or None when there is nothing
    approved to send. The caller commits, then queues it."""
    ack = pj.acknowledgement
    if not ack or content_hash(ack["subject"], ack["body"]) != ack["content_hash"]:
        return None
    cand = await db.get(Candidate, candidate_id)
    to = (cand.email or "").strip()
    if not to:
        return None
    recent = (await db.execute(select(func.count()).select_from(CandidateMessage).where(
        CandidateMessage.kind == MessageKind.ACKNOWLEDGEMENT.value, func.lower(CandidateMessage.recipient_email) == to.lower(),
        CandidateMessage.created_at > datetime.now(UTC) - timedelta(days=1)))).scalar_one()
    already = (await db.execute(select(CandidateMessage.id).where(
        CandidateMessage.application_id == application_id, CandidateMessage.kind == MessageKind.ACKNOWLEDGEMENT.value))).first()
    if already or recent >= PER_ADDRESS_A_DAY:
        return None
    approver = await db.get(User, UUID(ack["approved_by_user_id"]))
    name = safe_first_name(cand.name)
    subject, body = ack["subject"].replace(FIRST_NAME, name), ack["body"].replace(FIRST_NAME, name)
    msg = CandidateMessage(
        id=uuid4(), organization_id=pj.organization_id, application_id=application_id, hiring_goal_id=pj.hiring_goal_id,
        kind=MessageKind.ACKNOWLEDGEMENT.value, status=MessageStatus.APPROVED.value, recipient_email=to, subject=subject,
        body=body, reply_to=approver.email if approver else None, created_by_user_id=UUID(ack["approved_by_user_id"]), approved_by_user_id=UUID(ack["approved_by_user_id"]),
        approved_at=datetime.fromisoformat(ack["approved_at"]), approved_recipient_email=to,
        approved_content_hash=content_hash(subject, body), idempotency_key=f"acknowledgement:{application_id}",
        queued_at=datetime.now(UTC))
    db.add(msg)
    await db.flush()
    return msg.id
