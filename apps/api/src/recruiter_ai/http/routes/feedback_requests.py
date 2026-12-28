"""D31: feedback from interviewers outside the workspace.

A recruiter asks a named interviewer (by email) for feedback on one candidate.
Recruiter AI emails a signed link (only its hash is stored; 14 days; one
submission). The page shows only what an interviewer needs: the candidate's
name, the role, the interview, and the role's requirements to rate. No Twin
evaluation, no contact details, no resume.

The submission becomes ordinary InterviewFeedback (`source = external_link`,
the interviewer's name and email on it) and is compiled with the rest.
Erasing the candidate cancels open links (domain/erasure.py).
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from recruiter_ai.communication import emails
from recruiter_ai.communication.feedback_tasks import link_token, send_preparation
from recruiter_ai.domain.interview_plan import questions_to_ask, round_covers
from recruiter_ai.domain.interviews import format_slot
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.models.journey import Interview, InterviewFeedback, InterviewFeedbackRequest
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.repositories import DomainError, NotFoundError, TenantRepository
from recruiter_ai.http.deps import ArqDep, DbDep, RepoDep, SettingsDep, VerifiedPrincipalDep
from recruiter_ai.domain.interview_feedback import RECOMMENDATIONS
from recruiter_ai.http.routes.journey import RatingIn, _app, _event, _iso, _label
from recruiter_ai.infra import ratelimit

router = APIRouter(prefix="/v1", tags=["feedback-requests"])
public_router = APIRouter(prefix="/v1/public", tags=["feedback-requests-public"])

LINK_LIFETIME = timedelta(days=14)


def _hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(v: datetime) -> datetime:
    return v if v.tzinfo else v.replace(tzinfo=UTC)


class RequestIn(BaseModel):
    interview_id: UUID | None = None
    reviewer_name: str = Field(min_length=1, max_length=120)
    reviewer_email: str = Field(min_length=3, max_length=320)
    interview_type: str | None = Field(default=None, max_length=80)


def _state(r: InterviewFeedbackRequest) -> str:
    if r.status == "open" and _aware(r.expires_at) <= _now():
        return "expired"
    return r.status


def _out(r: InterviewFeedbackRequest) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "application_id": str(r.application_id),
        "interview_id": str(r.interview_id) if r.interview_id else None,
        "reviewer_name": r.reviewer_name,
        "reviewer_email": r.reviewer_email,
        "interview_type": r.interview_type,
        "status": _state(r),
        "email_state": r.email_state,
        "expires_at": _iso(r.expires_at),
        "created_at": _iso(r.created_at),
        "submitted_at": _iso(r.submitted_at),
        "feedback_id": str(r.feedback_id) if r.feedback_id else None,
        "automatic": r.automatic,
        # Null: they have the link to prepare with, and are asked when the interview ends.
        "asked_at": _iso(r.asked_at),
        "reminded_at": _iso(r.nudged_at),
    }


async def _send(db, settings, r: InterviewFeedbackRequest, token: str, principal) -> None:
    from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider

    app = await db.get(CandidateApplication, r.application_id)
    cand = await db.get(Candidate, app.candidate_id)
    goal = await db.get(HiringGoal, app.hiring_goal_id)
    org = await db.get(Organization, app.organization_id)
    link = f"{settings.app_url.rstrip('/')}/f/{token}"
    email = emails.feedback_request(
        app_url=settings.app_url, link=link, interviewer=r.reviewer_name, candidate=(cand.name if cand and cand.name else "the candidate"),
        role=goal.title, company=org.name, asker=_label(principal), days=LINK_LIFETIME.days,
    )
    try:
        await ResendEmailProvider(settings).send_email(
            **email._asdict(), to_email=r.reviewer_email,
            idempotency_key=f"feedback-request:{r.token_hash}", from_name=org.name, reply_to=principal.email,
        )
        r.email_state = "sent"
    except EmailNotSent:
        r.email_state = "failed"
    except EmailDeliveryUncertain:
        r.email_state = "uncertain"


@router.get("/applications/{application_id}/feedback-requests")
async def list_requests(application_id: UUID, db: DbDep, repo: RepoDep) -> list[dict[str, Any]]:
    app = await _app(repo, application_id)
    rows = (
        await db.execute(
            select(InterviewFeedbackRequest)
            .where(
                InterviewFeedbackRequest.application_id == app.id,
                InterviewFeedbackRequest.organization_id == repo.organization_id,
            )
            .order_by(InterviewFeedbackRequest.created_at.desc())
        )
    ).scalars().all()
    return [_out(r) for r in rows]


@router.post("/applications/{application_id}/feedback-requests", status_code=201)
async def create_request(
    application_id: UUID, payload: RequestIn, db: DbDep, repo: RepoDep, principal: VerifiedPrincipalDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Email the interviewer a link. The raw link is returned once, so the
    recruiter can also share it themselves if the email does not arrive."""
    app = await _app(repo, application_id)
    try:
        email = validate_email(payload.reviewer_email.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise DomainError("invalid_email", f"'{payload.reviewer_email}' is not a valid email address.", 422) from exc
    interview_type = (payload.interview_type or "").strip()
    if payload.interview_id is not None:
        interview = (
            await db.execute(
                select(Interview).where(Interview.id == payload.interview_id, Interview.organization_id == repo.organization_id)
            )
        ).scalar_one_or_none()
        if interview is None or interview.application_id != app.id:
            raise DomainError("wrong_interview", "That interview belongs to another candidate.", 422)
        interview_type = interview_type or interview.interview_type
    if len(interview_type) < 2:
        interview_type = "Interview"
    open_one = (
        await db.execute(
            select(InterviewFeedbackRequest).where(
                InterviewFeedbackRequest.application_id == app.id,
                InterviewFeedbackRequest.organization_id == repo.organization_id,
                InterviewFeedbackRequest.reviewer_email == email,
                InterviewFeedbackRequest.status == "open",
                InterviewFeedbackRequest.expires_at > _now(),
            )
        )
    ).scalar_one_or_none()
    if open_one is not None and open_one.asked_at is None and open_one.automatic:
        # They already have this link from when the interview was booked (B-11): ask with it.
        if payload.interview_id is not None and open_one.interview_id != payload.interview_id:
            raise DomainError("feedback_already_requested", f"{open_one.reviewer_name} already has a link for another interview with this person.", 409)
        token = link_token(settings, open_one.id)
        open_one.asked_at, open_one.expires_at, open_one.email_state = _now(), _now() + LINK_LIFETIME, "pending"
        db.add(_event(app, "Feedback Requested", f"{_label(principal)} asked {open_one.reviewer_name} ({email}) for feedback by link.",
                      {"feedback_request_id": str(open_one.id)}, actor="recruiter"))
        await db.commit()
        await _send(db, settings, open_one, token, principal)
        await db.commit()
        return _out(open_one) | {"link": f"{settings.app_url.rstrip('/')}/f/{token}"}
    if open_one is not None:
        raise DomainError(
            "feedback_already_requested",
            f"{open_one.reviewer_name} already has an open link for this candidate. Send it again instead.",
            409,
        )
    token = secrets.token_urlsafe(32)
    r = InterviewFeedbackRequest(
        id=uuid4(), organization_id=app.organization_id, application_id=app.id, hiring_goal_id=app.hiring_goal_id,
        interview_id=payload.interview_id, reviewer_name=payload.reviewer_name.strip(), reviewer_email=email,
        interview_type=interview_type, token_hash=_hash(token), status="open", expires_at=_now() + LINK_LIFETIME,
        email_state="pending", created_by_user_id=principal.user_id, asked_at=_now(),
    )
    db.add(r)
    db.add(_event(app, "Feedback Requested",
                  f"{_label(principal)} asked {r.reviewer_name} ({email}) for {interview_type} feedback by link.",
                  {"feedback_request_id": str(r.id)}, actor="recruiter"))
    await db.commit()  # the link exists before any email names it
    await _send(db, settings, r, token, principal)
    await db.commit()
    return _out(r) | {"link": f"{settings.app_url.rstrip('/')}/f/{token}"}


async def _own(db, repo: TenantRepository, request_id: UUID) -> InterviewFeedbackRequest:
    r = (
        await db.execute(
            select(InterviewFeedbackRequest).where(
                InterviewFeedbackRequest.id == request_id,
                InterviewFeedbackRequest.organization_id == repo.organization_id,
            ).with_for_update()
        )
    ).scalar_one_or_none()
    if r is None:
        raise NotFoundError("Feedback request not found")
    return r


@router.post("/feedback-requests/{request_id}/resend")
async def resend_request(
    request_id: UUID, db: DbDep, repo: RepoDep, principal: VerifiedPrincipalDep, settings: SettingsDep
) -> dict[str, Any]:
    """A fresh link (the old one stops working) and a fresh 14 days."""
    r = await _own(db, repo, request_id)
    if r.status != "open":
        raise HTTPException(status_code=409, detail="This request is already answered or cancelled.")
    interview = await db.get(Interview, r.interview_id) if r.interview_id else None
    if _before(r, interview):
        # Nothing to give feedback on yet: the same email as at booking, same link.
        from recruiter_ai.communication.email import ResendEmailProvider

        await send_preparation(db, settings, ResendEmailProvider(settings), r, interview, again=f":{int(_now().timestamp())}")
        await db.commit()
        return _out(r) | {"link": f"{settings.app_url.rstrip('/')}/f/{link_token(settings, r.id)}"}
    token = secrets.token_urlsafe(32)
    r.token_hash, r.expires_at, r.email_state = _hash(token), _now() + LINK_LIFETIME, "pending"
    r.asked_at = r.asked_at or _now()
    r.nudged_at = r.nudged_at or _now()  # this is the reminder: no automatic one on top
    await db.commit()
    await _send(db, settings, r, token, principal)
    await db.commit()
    return _out(r) | {"link": f"{settings.app_url.rstrip('/')}/f/{token}"}


@router.post("/feedback-requests/{request_id}/cancel")
async def cancel_request(request_id: UUID, db: DbDep, repo: RepoDep, principal: VerifiedPrincipalDep) -> dict[str, Any]:
    r = await _own(db, repo, request_id)
    if r.status == "open":
        r.status, r.cancelled_at = "cancelled", _now()
        await db.commit()
    return _out(r)


# ---------------------------------------------------------------- public


async def _by_token(db, token: str) -> InterviewFeedbackRequest:
    if not token or len(token) < 20:
        raise HTTPException(status_code=404, detail="This feedback link isn't valid.")
    r = (
        await db.execute(select(InterviewFeedbackRequest).where(InterviewFeedbackRequest.token_hash == _hash(token)))
    ).scalar_one_or_none()
    if r is None:
        raise HTTPException(status_code=404, detail="This feedback link isn't valid.")
    org = await db.get(Organization, r.organization_id)
    if org is None or getattr(org, "suspended_at", None) is not None:
        raise HTTPException(status_code=404, detail="This feedback link isn't valid.")
    return r


def _before(r: InterviewFeedbackRequest, interview: Interview | None) -> bool:
    """They have the link to prepare with, and haven't been asked for anything yet."""
    return bool(r.asked_at is None and interview and interview.status == "confirmed" and interview.confirmed_start
                and _aware(interview.confirmed_start) > _now())


async def _gone(db, r: InterviewFeedbackRequest, interview: Interview | None) -> tuple[str, str]:
    """(heading, message) for a link whose request was closed: usually because the
    interview moved or was cancelled, which the person holding it needs to know."""
    from recruiter_ai.domain.interview_people import Person, interviewers

    off = "Nothing to do here", "The hiring team no longer needs this feedback."
    if interview is None or r.asked_at is not None:
        return off
    me = Person(r.reviewer_name, r.reviewer_email, None)
    now = interview
    while now.status == "rescheduled":
        after = (await db.execute(
            select(Interview).where(Interview.previous_interview_id == now.id, Interview.organization_id == r.organization_id,
                                    Interview.status.in_(("proposed", "confirmed", "rescheduled", "completed", "cancelled")))
            .order_by(Interview.created_at.desc()).limit(1))).scalar_one_or_none()
        if after is None:
            return off
        now = after
    if now.status == "cancelled":
        return "This interview was cancelled", "You don't need to attend."
    if now is interview or now.status == "completed":
        return off
    if not any((p.address or "") == me.address for p in await interviewers(db, now)):
        return "This interview has moved", "Someone else is taking it now, so you don't need to attend."
    if now.status == "confirmed" and now.confirmed_start is not None:
        return ("This interview has moved",
                f"The new time is {format_slot(_aware(now.confirmed_start), now.timezone, now.duration_minutes)}. "
                "The email we sent about the new time has the details.")
    return "This interview is moving", "It won't take place at the time you were given. We will email you when the new time is chosen."


async def _ratable(db, r: InterviewFeedbackRequest) -> dict[str, str]:
    """Any version of this role's criteria: the form may have been open while the
    recruiter edited them, and what the interviewer wrote must not be lost."""
    rows = await db.execute(
        select(Requirement.id, Requirement.name).where(
            Requirement.hiring_goal_id == r.hiring_goal_id, Requirement.organization_id == r.organization_id))
    return {str(i): n for i, n in rows.all()}


async def _requirements(db, r: InterviewFeedbackRequest) -> list[dict[str, Any]]:
    goal = await db.get(HiringGoal, r.hiring_goal_id)
    repo = TenantRepository(db, r.organization_id)
    return [
        {"id": str(q.id), "name": q.name, "importance": q.importance}
        for q in await repo.current_requirements(goal)
    ]


@public_router.get("/feedback/{token}")
async def public_feedback_request(token: str, db: DbDep) -> dict[str, Any]:
    from recruiter_ai.domain.interviews import validate_timezone

    r = await _by_token(db, token)
    app = await db.get(CandidateApplication, r.application_id)
    cand = await db.get(Candidate, app.candidate_id) if app else None
    goal = await db.get(HiringGoal, r.hiring_goal_id)
    org = await db.get(Organization, r.organization_id)
    state = _state(r)
    interview_date = None
    interview = await db.get(Interview, r.interview_id) if r.interview_id else None
    before = _before(r, interview)
    if interview is not None:
        if interview.confirmed_start is not None:
            interview_date = _aware(interview.confirmed_start).astimezone(validate_timezone(interview.timezone)).date().isoformat()
    preparing = state == "open" and before
    heading, gone = await _gone(db, r, interview) if state == "cancelled" else (None, None)
    return {
        "status": state,
        # B-11: "before" the interview the link helps them prepare; "after" it is the form.
        "stage": "before" if before else "after",
        "when": format_slot(_aware(interview.confirmed_start), interview.timezone, interview.duration_minutes) if preparing else None,
        "where": (interview.meeting_url or interview.location) if preparing else None,
        "questions": await questions_to_ask(TenantRepository(db, r.organization_id), app, goal, interview=interview) if state == "open" else [],
        # What the plan gives this round, so the interviewer knows why they are there.
        "covers": round_covers(goal, await TenantRepository(db, r.organization_id).current_requirements(goal), interview)
        if state == "open" and goal else [],
        "heading": heading,
        "message": {
            "open": None,
            "submitted": "Thank you. Your feedback was received.",
            "cancelled": gone,
            "expired": "This link has expired. Ask the hiring team for a new one.",
        }[state],
        "organization_name": org.name if org else None,
        "role_title": goal.title if goal else None,
        "candidate_name": (cand.name if cand and cand.name else "The candidate") if state == "open" else None,
        "reviewer_name": r.reviewer_name,
        "interview_type": r.interview_type,
        "interview_date": interview_date,
        "requirements": await _requirements(db, r) if state == "open" else [],
        "rating_labels": {"1": "Weak", "2": "Mixed", "3": "Good", "4": "Strong"},
    }


class PublicFeedbackIn(BaseModel):
    ratings: list[RatingIn] = Field(default_factory=list, max_length=40)
    strengths: str = Field(default="", max_length=5000)
    concerns: str = Field(default="", max_length=5000)
    observations: str = Field(default="", max_length=10000)
    recommendation: Literal["strongly_recommend", "recommend", "neutral", "do_not_recommend"]
    comments: str = Field(default="", max_length=5000)
    interview_date: str | None = Field(default=None, max_length=10)


@public_router.post("/feedback/{token}", status_code=201)
async def public_submit_feedback(token: str, payload: PublicFeedbackIn, request: Request, db: DbDep,
                                 arq_pool: ArqDep) -> dict[str, Any]:
    await ratelimit.enforce(request, ratelimit.INTERVIEW_PER_TOKEN, f"feedback:{token}")
    await ratelimit.enforce(request, ratelimit.APPLY_PER_IP, ratelimit.client_ip(request))
    r = await _by_token(db, token)
    r = (
        await db.execute(select(InterviewFeedbackRequest).where(InterviewFeedbackRequest.id == r.id).with_for_update())
    ).scalar_one()
    state = _state(r)
    if state != "open":
        raise HTTPException(status_code=410, detail={
            "submitted": "Your feedback was already received. Thank you.",
            "cancelled": "The hiring team no longer needs this feedback.",
            "expired": "This link has expired. Ask the hiring team for a new one.",
        }[state])
    from recruiter_ai.domain import interviews as iv

    if _before(r, await db.get(Interview, r.interview_id) if r.interview_id else None):
        raise HTTPException(status_code=409, detail="The interview hasn't started yet. Come back to this link afterwards.")
    req_names = await _ratable(db, r)
    ratings = []
    for item in payload.ratings:
        rid = str(item.requirement_id) if item.requirement_id else None
        if rid is None or rid not in req_names:
            raise DomainError("unknown_requirement", "One of the rated requirements is not part of this role.", 422)
        if item.rating is None and not item.note.strip():
            continue
        ratings.append({"requirement_id": rid, "name": req_names[rid], "rating": item.rating, "note": item.note.strip()})
    if payload.recommendation not in RECOMMENDATIONS:
        raise DomainError("recommendation_required", "Choose an overall recommendation.", 422)
    if not (payload.strengths.strip() or payload.concerns.strip() or payload.observations.strip()
            or any(x.get("rating") for x in ratings)):
        raise DomainError("feedback_empty", "Add at least one rating, strength, concern or observation.", 422)
    app = await db.get(CandidateApplication, r.application_id)
    now = _now()
    f = InterviewFeedback(
        id=uuid4(), organization_id=r.organization_id, application_id=r.application_id, hiring_goal_id=r.hiring_goal_id,
        interview_id=r.interview_id, status="submitted", interviewer_name=r.reviewer_name, interviewer_user_id=None,
        interview_type=r.interview_type, interview_date=iv.valid_iso_date(payload.interview_date), ratings=ratings,
        strengths=payload.strengths.strip(), concerns=payload.concerns.strip(),
        observations=payload.observations.strip(), recommendation=payload.recommendation,
        comments=payload.comments.strip(), author_user_id=r.created_by_user_id, source="external_link",
        reviewer_email=r.reviewer_email, submitted_at=now,
    )
    db.add(f)
    await db.flush()
    r.status, r.submitted_at, r.feedback_id = "submitted", now, f.id
    db.add(_event(app, "Interview Feedback Submitted",
                  f"{r.reviewer_name} submitted {r.interview_type} feedback through a feedback link.",
                  {"feedback_id": str(f.id), "recommendation": f.recommendation, "source": "external_link"}, actor="client"))
    await db.commit()
    # G1 (D76): submitted feedback is a trigger to read the candidate again.
    from recruiter_ai.twin.interview_rejudge import queue_rejudgment
    await queue_rejudgment(arq_pool, r.application_id, "interview_feedback", f.id)
    return {"message": "Thank you. Your feedback was received."}
