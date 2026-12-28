"""Rediscovery routes (D19): preview people the workspace already holds, then add the chosen ones."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from recruiter_ai.http.deps import DbDep, LlmDep, PrincipalDep, RepoDep
from recruiter_ai.sourcing import rediscovery

router = APIRouter(prefix="/v1/hiring-goals/{hiring_goal_id}/sourcing/rediscovery", tags=["sourcing"])


class TermsOut(BaseModel):
    requirement_id: UUID
    requirement_name: str
    importance: str
    terms: list[str]


class MatchOut(BaseModel):
    requirement_id: UUID
    requirement_name: str
    importance: str
    term: str
    quote: str


class OtherSearchOut(BaseModel):
    hiring_goal_id: UUID
    title: str
    lane: str | None


class PersonOut(BaseModel):
    candidate_id: UUID
    name: str | None
    resume_date: datetime
    matches: list[MatchOut]
    other_searches: list[OtherSearchOut]


class PreviewOut(BaseModel):
    run_id: UUID
    terms: list[TermsOut]
    people: list[PersonOut]
    unreadable_count: int
    max_add: int


class AddIn(BaseModel):
    candidate_ids: list[UUID] = Field(min_length=1, max_length=rediscovery.MAX_ADD)


class AddedOut(BaseModel):
    candidate_id: UUID
    application_id: UUID


class SkippedOut(BaseModel):
    candidate_id: UUID
    reason: str


class AddOut(BaseModel):
    run_id: UUID
    added: list[AddedOut]
    skipped: list[SkippedOut]
    replay: bool


@router.post("/preview", response_model=PreviewOut)
async def preview_rediscovery(
    hiring_goal_id: UUID,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
    llm: LlmDep,
) -> PreviewOut:
    """People already in this workspace whose resumes mention what this search needs. Changes no candidate."""
    result = await rediscovery.preview(db, repo, llm, hiring_goal_id=hiring_goal_id, user_id=principal.user_id)
    await db.commit()
    return PreviewOut(
        run_id=result.run_id,
        terms=[
            TermsOut(requirement_id=r.id, requirement_name=r.name, importance=r.importance, terms=ts)
            for r, ts in result.terms
        ],
        people=[
            PersonOut(
                candidate_id=p.candidate_id,
                name=p.name,
                resume_date=p.resume_date,
                matches=[MatchOut(**m.__dict__) for m in p.matches],
                other_searches=[OtherSearchOut(**o.__dict__) for o in p.other_searches],
            )
            for p in result.people
        ],
        unreadable_count=result.unreadable_count,
        max_add=rediscovery.MAX_ADD,
    )


@router.post("/{run_id}/add", response_model=AddOut, status_code=status.HTTP_201_CREATED)
async def add_rediscovered(
    hiring_goal_id: UUID,
    run_id: UUID,
    payload: AddIn,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
) -> AddOut:
    """Add the chosen people to this search, held as "Not yet applied" (D35).
    Nobody is read or contacted: next, draft their invitations to apply
    (POST /v1/hiring-goals/{id}/invitations/drafts) and approve them."""
    outcome = await rediscovery.add(
        db, repo, hiring_goal_id=hiring_goal_id, run_id=run_id, candidate_ids=payload.candidate_ids
    )
    await db.commit()
    return AddOut(
        run_id=outcome.run_id,
        added=[AddedOut(candidate_id=c, application_id=a) for c, a in outcome.added],
        skipped=[SkippedOut(candidate_id=c, reason=r) for c, r in outcome.skipped],
        replay=outcome.replay,
    )
