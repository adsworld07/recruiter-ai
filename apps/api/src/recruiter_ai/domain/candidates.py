from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, EmailStr
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain import compensation
from recruiter_ai.domain.enums import ApplicationStage, CandidateSource, EligibilityStatus, WaitingFor
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.repositories import ConflictError, NotFoundError, TenantRepository


def normalize_email(email: str) -> str:
    return email.strip().lower()


def email_hash(email: str) -> str:
    return hashlib.sha256(normalize_email(email).encode("utf-8")).hexdigest()


class CreateCandidateInput(BaseModel):
    name: str | None = None
    email: EmailStr | None = None
    source: CandidateSource = CandidateSource.MANUAL
    normalized_profile: dict[str, Any] | None = None


class CreatedApplication(BaseModel):
    candidate_id: UUID
    application_id: UUID
    eligibility_status: EligibilityStatus


async def create_candidate_application(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    hiring_goal_id: UUID,
    data: CreateCandidateInput,
    pay: dict[str, Any] | None = None,  # compensation.stated_by(...); fills only what nobody has stated
) -> CreatedApplication:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")

    now = datetime.now(UTC)
    hashed: str | None = None
    email_value: str | None = None
    if data.email is not None:
        email_value = normalize_email(str(data.email))
        hashed = email_hash(email_value)
        existing = await repo.get_candidate_by_email_hash(hashed)
        if existing is not None:
            candidate = existing
            if data.name and not candidate.name:
                candidate.name = data.name
            if data.normalized_profile:
                merged = dict(candidate.normalized_profile or {})
                merged.update(data.normalized_profile)
                candidate.normalized_profile = merged
            if pay:
                candidate.pay = compensation.merge(candidate.pay, pay)
            candidate.updated_at = now
            session.add(candidate)
        else:
            candidate = Candidate(
                organization_id=repo.organization_id,
                email_hash=hashed,
                email=email_value,
                name=data.name,
                source=data.source.value,
                normalized_profile=data.normalized_profile or {}, pay=pay or {},
                created_at=now,
                updated_at=now,
            )
            session.add(candidate)
            await session.flush()
    else:
        candidate = Candidate(
            organization_id=repo.organization_id,
            email_hash=None,
            email=None,
            name=data.name,
            source=data.source.value,
            normalized_profile=data.normalized_profile or {}, pay=pay or {},
            created_at=now,
            updated_at=now,
        )
        session.add(candidate)
        await session.flush()

    prior = await repo.get_application_for_goal(candidate.id, hiring_goal_id)
    if prior is not None:
        raise ConflictError("This person is already on this hiring goal")

    application = CandidateApplication(
        organization_id=repo.organization_id,
        candidate_id=candidate.id,
        hiring_goal_id=hiring_goal_id,
        source=data.source.value,
        stage=ApplicationStage.APPLIED.value,
        eligibility_status=EligibilityStatus.PENDING.value,
        waiting_for=WaitingFor.NONE.value,
        created_at=now,
        updated_at=now,
    )
    session.add(application)
    await session.flush()
    return CreatedApplication(
        candidate_id=candidate.id,
        application_id=application.id,
        eligibility_status=EligibilityStatus.PENDING,
    )


def anonymize_candidate_pii(candidate: Candidate) -> None:
    """Clear identity fields. Keep the row and org-scoped id for non-PII history joins."""
    candidate.email = None
    candidate.name = None
    candidate.email_hash = None
    candidate.normalized_profile = {}
    candidate.pay = {}
    candidate.pii_cleared_at = datetime.now(UTC)
    candidate.updated_at = datetime.now(UTC)
