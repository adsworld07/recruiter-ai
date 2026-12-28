from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from recruiter_ai.communication.screening_links import hash_screening_token
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from recruiter_ai.infra import ratelimit
from recruiter_ai.infra.jobs import commit_then_enqueue
from recruiter_ai.http.deps import ArqDep, DbDep
from recruiter_ai.domain.models.investigation import (
    InvestigationCommunication, 
    Investigation, 
    ScreeningSession, 
    ScreeningQuestion, 
    ScreeningResponse
)
from recruiter_ai.domain.erasure_guard import PersonErased, hold_person
from recruiter_ai.domain.candidate_messages import first_name as tidy_first_name
from recruiter_ai.domain.models.candidate import CandidateApplication, Candidate
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.reading_jobs import newest_job, wake_for_answer
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.enums import CommunicationStatus, InvestigationStatus, ProcessingJobStatus, ScreeningSessionStatus

router = APIRouter(tags=["Screening"])

# G-30: screening links expire; answers are bounded.
LINK_LIFETIME = timedelta(days=14)
MAX_RESPONSE_CHARS = 5000


def link_expired(comm, now: datetime | None = None) -> bool:
    released = comm.sent_at or comm.approved_at
    if released is None:
        return False
    if released.tzinfo is None:
        released = released.replace(tzinfo=UTC)
    return (now or datetime.now(UTC)) - released > LINK_LIFETIME


# T4 (G-04): only links whose email was released by an approved send.
RELEASED_STATUSES = {CommunicationStatus.SENDING.value, CommunicationStatus.SENT.value}

class ScreeningResponseInput(BaseModel):
    # G-30: bounded; candidate text goes into model context.
    response_text: str = Field(min_length=1, max_length=MAX_RESPONSE_CHARS)


class ScreeningRequestOut(BaseModel):
    candidate_name: str
    role_title: str
    welcome_message: str
    context: str
    conversation_history: list[dict[str, Any]]
    current_question: str | None
    is_complete: bool
    is_processing: bool
    organization_name: str | None = None  # G-15: who receives the answers


@router.get("/s/{token}", response_model=ScreeningRequestOut)
async def get_screening_request(token: str, db: DbDep) -> ScreeningRequestOut:
    # 1. Find communication by token (case-insensitive for resilience against email link click-trackers)
    from sqlalchemy import func
    comm = (await db.execute(
        select(InvestigationCommunication)
        # G-30: only the token's hash is stored; hashing the (lowercased)
        # input keeps click-tracker resilience and uses the index.
        .where(InvestigationCommunication.secure_token_hash == hash_screening_token(token))
    )).scalar_one_or_none()
    if not comm or comm.status not in RELEASED_STATUSES:
        # T4: a link works only once a recruiter-approved email was released.
        raise HTTPException(status_code=404, detail="Screening request not found")
    if link_expired(comm):
        raise HTTPException(status_code=410, detail="This link has expired. Please contact the hiring team.")

    # 2. Find investigation and session
    inv = await db.get(Investigation, comm.investigation_id)
    if not inv:
        raise HTTPException(status_code=400, detail="This screening request is invalid.")
        
    res_session = await db.execute(
        select(ScreeningSession).where(ScreeningSession.investigation_id == inv.id)
    )
    session_obj = res_session.scalars().first()
    if not session_obj:
        raise HTTPException(status_code=400, detail="No screening session found.")

    # 3. Get candidate name and role title
    app = await db.get(CandidateApplication, inv.application_id)
    cand = await db.get(Candidate, app.candidate_id)
    if cand is None or cand.pii_cleared_at is not None:
        raise HTTPException(status_code=404, detail="Screening request not found")
    goal = await db.get(HiringGoal, inv.hiring_goal_id)

    role_title = goal.title
    first_name = tidy_first_name(cand.name) if (cand.name or "").strip() else "Candidate"

    # 4. Fetch questions and responses
    res_qs = await db.execute(
        select(ScreeningQuestion)
        .where(ScreeningQuestion.screening_session_id == session_obj.id)
        .order_by(ScreeningQuestion.question_index)
    )
    questions = res_qs.scalars().all()
    
    q_ids = [q.id for q in questions]
    res_resps = await db.execute(
        select(ScreeningResponse)
        .where(ScreeningResponse.screening_question_id.in_(q_ids))
    )
    responses_by_q = {r.screening_question_id: r for r in res_resps.scalars().all()}

    history = []
    current_question = None
    
    for q in questions:
        resp = responses_by_q.get(q.id)
        if resp:
            history.append({
                "question": q.question_text,
                "response": resp.response_text
            })
        else:
            current_question = q.question_text
            break # Stop at first unanswered question

    job = await newest_job(db, inv.application_id)
    is_complete = session_obj.status in (ScreeningSessionStatus.COMPLETE.value, ScreeningSessionStatus.ABANDONED.value)
    is_processing = session_obj.status == ScreeningSessionStatus.ACTIVE.value
    if job and job.status == ProcessingJobStatus.FAILED.value and is_processing:
        is_processing = False

    # Candidate-safe greeting that protects internal evaluation directives
    safe_welcome = f"Thank you for taking the time to share more about your experience for the {role_title} role."

    return ScreeningRequestOut(
        candidate_name=first_name,
        role_title=role_title,
        welcome_message=safe_welcome,
        context=safe_welcome,
        conversation_history=history,
        current_question=current_question,
        is_complete=is_complete,
        is_processing=is_processing,
        organization_name=await _organization_name(db, goal.organization_id),
    )


async def _organization_name(db, organization_id) -> str | None:
    from recruiter_ai.domain.models.organization import Organization

    org = await db.get(Organization, organization_id)
    return org.name if org else None


@router.post("/s/{token}")
async def submit_screening_response(
    token: str,
    payload: ScreeningResponseInput,
    db: DbDep,
    arq_pool: ArqDep,
    request: Request,
) -> dict[str, str]:
    # G-13: bound answers per link and per source address.
    await ratelimit.enforce(request, ratelimit.SCREENING_PER_TOKEN, token)
    await ratelimit.enforce(request, ratelimit.APPLY_PER_IP, ratelimit.client_ip(request))
    # 1. Find communication by token
    from sqlalchemy import func
    comm = (await db.execute(
        select(InvestigationCommunication)
        # G-30: only the token's hash is stored; hashing the (lowercased)
        # input keeps click-tracker resilience and uses the index.
        .where(InvestigationCommunication.secure_token_hash == hash_screening_token(token))
    )).scalar_one_or_none()
    if not comm or comm.status not in RELEASED_STATUSES:
        # T4: a link works only once a recruiter-approved email was released.
        raise HTTPException(status_code=404, detail="Screening request not found")
    if link_expired(comm):
        raise HTTPException(status_code=410, detail="This link has expired. Please contact the hiring team.")

    # 2. Find investigation and session
    inv = await db.get(Investigation, comm.investigation_id)
    try:  # F1: an answer is never stored for someone who was erased
        await hold_person(db, application_id=inv.application_id)
    except PersonErased:
        raise HTTPException(status_code=404, detail="Screening request not found") from None
    res_session = await db.execute(
        select(ScreeningSession).where(ScreeningSession.investigation_id == inv.id).with_for_update()
    )
    session_obj = res_session.scalars().first()
    if not session_obj:
        raise HTTPException(status_code=400, detail="No screening session found.")
        
    if session_obj.status != ScreeningSessionStatus.WAITING.value:
        raise HTTPException(status_code=400, detail="Session is not currently accepting responses.")

    # 3. Find current unanswered question
    res_q = await db.execute(
        select(ScreeningQuestion)
        .where(ScreeningQuestion.screening_session_id == session_obj.id)
        .order_by(ScreeningQuestion.question_index.desc())
    )
    current_q = res_q.scalars().first()
    if not current_q:
        raise HTTPException(status_code=400, detail="No pending question.")
        
    existing_resp = (await db.execute(select(ScreeningResponse).where(ScreeningResponse.screening_question_id == current_q.id))).scalar_one_or_none()
    if existing_resp:
        return {"status": "already_received"}

    # 4. Create ScreeningResponse
    response_record = ScreeningResponse(
        id=uuid4(),
        screening_question_id=current_q.id,
        screening_session_id=session_obj.id,
        organization_id=inv.organization_id,
        application_id=inv.application_id,
        response_text=payload.response_text
    )
    db.add(response_record)

    # 5. Mark session as ACTIVE (Twin evaluating)
    session_obj.status = ScreeningSessionStatus.ACTIVE.value

    # 6. Wake the CandidateProcessingJob
    job = await wake_for_answer(db, inv.application_id)

    # G-08: commit first, then queue.
    await commit_then_enqueue(db, arq_pool, [job.id] if job else [])

    return {"status": "received"}
