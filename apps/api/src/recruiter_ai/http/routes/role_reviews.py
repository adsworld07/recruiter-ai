"""B-14: a hiring manager sees one role's shortlist through a link, and says
yes, no or asks a question.

The recruiter chooses who is on it and sees the page before it goes. The page
shows evidence per requirement. It never shows contact details, the resume
file, interview transcripts or the Twin's decision; pay and notice period only
when the recruiter shares them, for everybody alike. An answer is an
opinion for the recruiter; it decides nothing. Only a hash of the link is kept.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from recruiter_ai.communication import emails
from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider
from recruiter_ai.communication.layout import PRIVATE_LINK, Email
from recruiter_ai.domain import candidate_story, client_words, compensation
from recruiter_ai.domain.enums import AttentionStatus
from recruiter_ai.domain.interviews import validate_timezone
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision, ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import RoleReviewLink, RoleReviewResponse
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.next_step import client_said
from recruiter_ai.domain.repositories import DomainError, NotFoundError, TenantRepository
from recruiter_ai.domain.staleness import stale_assessments
from recruiter_ai.http.deps import DbDep, PrincipalDep, RepoDep, SettingsDep, VerifiedPrincipalDep
from recruiter_ai.http.routes.journey import _event, _iso, _label
from recruiter_ai.infra import ratelimit
from recruiter_ai.infra.settings import get_settings
from recruiter_ai.intelligence.work_history import SUM, UNCOUNTED

router = APIRouter(prefix="/v1", tags=["role-reviews"])
public_router = APIRouter(prefix="/v1/public", tags=["role-reviews-public"])

LINK_LIFETIME = timedelta(days=30)
SHOWN = ("recruiter_advance",)
_CONTACT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?:\+?\d[\s().-]{0,2}){10,}|(?:https?://|www\.|linkedin\.com|github\.com)\S*", re.IGNORECASE)
_SAID = {"yes": "Yes", "no": "No", "question": "a Question"}


def _hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode()).hexdigest()


def _open(link: RoleReviewLink) -> bool:
    return link.status == "open" and link.expires_at > datetime.now(UTC)


class ReviewIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=320)
    # Left out: everyone shortlisted.
    application_ids: list[UUID] | None = Field(default=None, max_length=200)
    show_pay: bool = False
    # Where the recruiter is, for the date in the subject.
    timezone: str | None = Field(default=None, max_length=64)


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


async def _shortlist(repo: TenantRepository, goal: HiringGoal) -> list[tuple[CandidateApplication, Candidate]]:
    return list((await repo.session.execute(
        select(CandidateApplication, Candidate).join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .join(Decision, Decision.id == CandidateApplication.current_decision_id)
        .where(CandidateApplication.organization_id == repo.organization_id, CandidateApplication.hiring_goal_id == goal.id,
               Decision.next_action.in_(SHOWN), Candidate.pii_cleared_at.is_(None))
        .order_by(Decision.created_at))).all())


async def _on_link(repo: TenantRepository, goal: HiringGoal, link: RoleReviewLink) -> list[tuple[CandidateApplication, Candidate]]:
    """Whoever was chosen for this link and is still on the shortlist."""
    chosen = None if link.application_ids is None else set(link.application_ids)
    return [(a, c) for a, c in await _shortlist(repo, goal) if chosen is None or str(a.id) in chosen]


async def _answers(db: DbDep, link: RoleReviewLink) -> dict[UUID, RoleReviewResponse]:
    """What this person last said about each candidate, whichever of their links they used."""
    rows = (await db.execute(
        select(RoleReviewResponse).join(RoleReviewLink, RoleReviewLink.id == RoleReviewResponse.link_id)
        .where(RoleReviewLink.hiring_goal_id == link.hiring_goal_id, RoleReviewLink.organization_id == link.organization_id,
               RoleReviewLink.reviewer_email == link.reviewer_email)
        .order_by(RoleReviewResponse.updated_at))).scalars()
    return {r.application_id: r for r in rows}


async def _page(repo: TenantRepository, goal: HiringGoal, people: list[tuple[CandidateApplication, Candidate]], *, show_pay: bool,
                answers: dict[UUID, RoleReviewResponse]) -> list[dict[str, Any]]:
    """The client's page, and the recruiter's preview of it."""

    def clean(quote: str) -> str | None:
        quote = _CONTACT.sub(compensation.HIDDEN, quote)
        return client_words.for_client(quote if show_pay else compensation.without_pay(quote))

    def requirement(r: dict[str, Any]) -> dict[str, Any]:
        # The years, added up, say more than the dates they were added up from.
        # A sum that counted no job is the Twin's caution to the recruiter, not something to tell a client.
        added_up = r["note"] if (r["note"] or "").startswith(SUM) and UNCOUNTED not in r["note"] and r["verdict"] in ("shown", "partly") else None
        said = [q for x in [*r["answers"][:1], *([] if r["disputed"] else r["resume"])]
                if (q := clean(x)) and client_words.says_more_than_dates(q)]
        once: dict[str, str] = {}
        for q in said:
            once.setdefault(q.rstrip(" .").lower(), q)
        quotes = list(once.values())[:2]
        ratings = [{"interviewer": x["interviewer"], "label": x["label"]} for x in r["ratings"]]
        # "Partly shown" with nothing under it tells the client nothing they can weigh.
        bare = r["verdict"] == "partly" and not (quotes or ratings or added_up)
        return {"name": r["name"], "importance": r["importance"], "verdict": "open" if bare else r["verdict"],
                "note": client_words.sum_for_client(added_up) if added_up else None, "quotes": quotes, "ratings": ratings}

    resumes: dict[UUID, str | None] = {}
    for candidate_id, text in (await repo.session.execute(
        select(ResumeArtifact.candidate_id, ResumeArtifact.extracted_text).where(
            ResumeArtifact.organization_id == repo.organization_id, ResumeArtifact.candidate_id.in_([c.id for _, c in people]),
            ResumeArtifact.parse_status == "success").order_by(ResumeArtifact.created_at))).all():
        resumes[candidate_id] = text  # the newest has the last word
    out = []
    for app, cand in people:
        story, mine = await candidate_story.build(repo, app, goal, transcripts=False), answers.get(app.id)
        out.append({
            "application_id": str(app.id), "name": cand.name or "Unnamed candidate", "read": story["read"],
            "now": clean(now) if (now := client_words.job_now(resumes.get(cand.id))) else None,
            "pay": {k: v["text"] if v else None for k, v in compensation.view(cand.pay).items()} if show_pay else None,
            "requirements": [requirement(r) for r in story["requirements"]],
            "answer": {"verdict": mine.verdict, "note": mine.note, "reply": mine.reply} if mine else None,
        })
    return out


async def _out(db, link: RoleReviewLink) -> dict[str, Any]:
    rows = (await db.execute(
        select(RoleReviewResponse, Candidate.name).join(CandidateApplication, CandidateApplication.id == RoleReviewResponse.application_id)
        .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .where(RoleReviewResponse.link_id == link.id).order_by(RoleReviewResponse.updated_at.desc()))).all()
    return {
        "id": str(link.id), "name": link.reviewer_name, "email": link.reviewer_email, "email_state": link.email_state,
        "status": "open" if _open(link) else "closed", "expires_at": _iso(link.expires_at), "created_at": _iso(link.created_at),
        "last_opened_at": _iso(link.last_opened_at), "show_pay": link.show_pay,
        "people": None if link.application_ids is None else len(link.application_ids),
        "responses": [{"application_id": str(r.application_id), "candidate_name": name, "verdict": r.verdict, "note": r.note, "reply": r.reply,
                       "at": _iso(r.updated_at)} for r, name in rows],
    }


async def _goal(repo, goal_id: UUID) -> HiringGoal:
    goal = await repo.get_hiring_goal(goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    return goal


async def _proposed(repo: TenantRepository, goal: HiringGoal, payload: ReviewIn) -> tuple[str, list[tuple[CandidateApplication, Candidate]]]:
    """(their address, who they will see), refusing anything that isn't as the recruiter believes."""
    try:
        to = validate_email(payload.email.strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise DomainError("invalid_email", "Enter a valid email address.", 422) from exc
    people = await _shortlist(repo, goal)
    if not people:
        raise DomainError("nobody_shortlisted", "Shortlist someone first, so there is something to look at.", 409)
    if payload.application_ids is not None:
        wanted = set(payload.application_ids)
        people = [(a, c) for a, c in people if a.id in wanted]
        if not wanted:
            raise DomainError("nobody_chosen", "Choose at least one person to send.", 409)
        if len(people) != len(wanted):
            raise DomainError("not_shortlisted", "Someone you chose is no longer on the shortlist. Check the list and try again.", 409)
    return to, people


async def _org_name(db: DbDep, organization_id: UUID) -> str:
    org = await db.get(Organization, organization_id)
    return org.name if org else "Recruiter AI"


async def _sent_today(db: DbDep, goal: HiringGoal, to: str, timezone: str | None) -> int:
    """How many shortlists for a role of this name this person was already sent today."""
    midnight = datetime.now(validate_timezone(timezone) if timezone else UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return (await db.execute(select(func.count()).select_from(RoleReviewLink).join(HiringGoal, HiringGoal.id == RoleReviewLink.hiring_goal_id).where(
        RoleReviewLink.organization_id == goal.organization_id, RoleReviewLink.reviewer_email == to, HiringGoal.title == goal.title,
        RoleReviewLink.email_state != "failed", RoleReviewLink.created_at >= midnight))).scalar_one()


def _email(principal: PrincipalDep, goal: HiringGoal, org_name: str, name: str, url: str, people: int, timezone: str | None,
           sent_today: int) -> Email:
    # A subject of its own: with the same one, a mail app stacks a second
    # shortlist on the first and folds the new link away as repeated text.
    today = datetime.now(validate_timezone(timezone) if timezone else UTC)
    who = f"{people} {'person' if people == 1 else 'people'}"
    return emails.shortlist_request(
        app_url=get_settings().app_url, company=org_name, asker=_label(principal), reviewer=name, role=goal.title, link=url, days=LINK_LIFETIME.days,
        subject=f"Your view on {who} for {goal.title}, {today.day} {today:%b}{f' ({sent_today + 1})' if sent_today else ''}")


@router.post("/hiring-goals/{hiring_goal_id}/reviews/preview")
async def preview_shortlist(hiring_goal_id: UUID, payload: ReviewIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    """The email and the page exactly as the client would get them. Nothing is sent or saved."""
    goal = await _goal(repo, hiring_goal_id)
    to, people = await _proposed(repo, goal, payload)
    name = payload.name.strip()
    org_name = await _org_name(db, goal.organization_id)
    unsaved = RoleReviewLink(organization_id=goal.organization_id, hiring_goal_id=goal.id, reviewer_email=to)
    email = _email(principal, goal, org_name, name, PRIVATE_LINK, len(people), payload.timezone,
                   await _sent_today(db, goal, to, payload.timezone))
    stale = {s.application_id for s in await stale_assessments(db, repo, goal)}
    return {
        "email": {"to": to, "subject": email.subject, "text": email.text, "html": email.html}, "role": goal.title, "organization": org_name, "reviewer": name,
        "people": await _page(repo, goal, people, show_pay=payload.show_pay, answers=await _answers(db, unsaved)),
        # What was added since shows as not settled on their page, though nobody has looked for it.
        "read_before_change": [c.name or "Unnamed candidate" for a, c in people if a.id in stale],
    }


@router.post("/hiring-goals/{hiring_goal_id}/reviews", status_code=201)
async def share_shortlist(
    hiring_goal_id: UUID, payload: ReviewIn, request: Request, db: DbDep, repo: RepoDep, principal: VerifiedPrincipalDep, settings: SettingsDep
) -> dict[str, Any]:
    """Email a hiring manager their own link to this role's shortlist."""
    goal = await _goal(repo, hiring_goal_id)
    to, people = await _proposed(repo, goal, payload)
    if payload.timezone:
        validate_timezone(payload.timezone)  # before anything is saved
    await ratelimit.enforce(request, ratelimit.FEEDBACK_PER_USER, str(principal.user_id))
    for old in (await db.execute(select(RoleReviewLink).where(
            RoleReviewLink.hiring_goal_id == goal.id, RoleReviewLink.reviewer_email == to, RoleReviewLink.status == "open"))).scalars():
        old.status = "revoked"  # one working link per person
    sent_today = await _sent_today(db, goal, to, payload.timezone)
    token = secrets.token_urlsafe(32)
    link = RoleReviewLink(
        id=uuid4(), organization_id=goal.organization_id, hiring_goal_id=goal.id, reviewer_name=payload.name.strip(), reviewer_email=to,
        token_hash=_hash(token), expires_at=datetime.now(UTC) + LINK_LIFETIME, created_by_user_id=principal.user_id,
        application_ids=[str(a.id) for a, _ in people], show_pay=payload.show_pay)
    db.add(link)
    await db.commit()
    org_name = await _org_name(db, goal.organization_id)
    email = _email(principal, goal, org_name, link.reviewer_name, f"{settings.app_url.rstrip('/')}/r/{token}", len(people), payload.timezone, sent_today)
    try:
        await ResendEmailProvider(settings).send_email(
            **email._asdict(), to_email=to,
            idempotency_key=f"role-review:{link.id}", from_name=org_name, reply_to=principal.email)
        link.email_state = "sent"
    except EmailNotSent:
        link.email_state = "failed"
    except EmailDeliveryUncertain:
        link.email_state = "uncertain"
    await db.commit()
    return await _out(db, link)


@router.get("/hiring-goals/{hiring_goal_id}/reviews")
async def list_reviews(hiring_goal_id: UUID, db: DbDep, repo: RepoDep) -> list[dict[str, Any]]:
    goal = await _goal(repo, hiring_goal_id)
    links = (await db.execute(select(RoleReviewLink).where(
        RoleReviewLink.hiring_goal_id == goal.id, RoleReviewLink.organization_id == repo.organization_id)
        .order_by(RoleReviewLink.created_at.desc()))).scalars().all()
    return [await _out(db, link) for link in links]


@router.post("/role-reviews/{link_id}/revoke")
async def revoke(link_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    link = (await db.execute(select(RoleReviewLink).where(
        RoleReviewLink.id == link_id, RoleReviewLink.organization_id == repo.organization_id).with_for_update())).scalar_one_or_none()
    if link is None:
        raise NotFoundError("Link not found")
    link.status = "revoked"
    await db.flush()
    return await _out(db, link)


# ------------------------------------------------------------------ what they said, on the candidate


def _reply_out(r: RoleReviewResponse, link: RoleReviewLink) -> dict[str, Any]:
    return {"id": str(r.id), "from": link.reviewer_name, "email": link.reviewer_email, "verdict": r.verdict, "note": r.note,
            "at": _iso(r.updated_at), "reply": r.reply, "reply_state": r.reply_state, "replied_at": _iso(r.replied_at),
            "kept": r.settled_at is not None}


async def _response(db: DbDep, repo: TenantRepository, response_id: UUID) -> tuple[RoleReviewResponse, RoleReviewLink, CandidateApplication]:
    row = (await db.execute(
        select(RoleReviewResponse, RoleReviewLink, CandidateApplication)
        .join(RoleReviewLink, RoleReviewLink.id == RoleReviewResponse.link_id)
        .join(CandidateApplication, CandidateApplication.id == RoleReviewResponse.application_id)
        .where(RoleReviewResponse.id == response_id, RoleReviewResponse.organization_id == repo.organization_id)
        .with_for_update(of=RoleReviewResponse))).first()
    if row is None:
        raise NotFoundError("Answer not found")
    return row[0], row[1], row[2]


async def _settle_question(db: DbDep, app: CandidateApplication, link: RoleReviewLink, now: datetime) -> None:
    for item in (await db.execute(select(AttentionItem).where(
            AttentionItem.application_id == app.id, AttentionItem.status == AttentionStatus.OPEN.value,
            AttentionItem.context["link_id"].astext == str(link.id)))).scalars():
        item.status, item.resolved_at = AttentionStatus.RESOLVED.value, now


@router.get("/applications/{application_id}/client-replies")
async def client_replies(application_id: UUID, db: DbDep, repo: RepoDep) -> list[dict[str, Any]]:
    """The latest answer from each client or hiring manager about this person."""
    if await repo.get_application(application_id) is None:
        raise NotFoundError("Application not found")
    rows = (await db.execute(
        select(RoleReviewResponse, RoleReviewLink).join(RoleReviewLink, RoleReviewLink.id == RoleReviewResponse.link_id)
        .where(RoleReviewResponse.application_id == application_id, RoleReviewResponse.organization_id == repo.organization_id)
        .order_by(RoleReviewResponse.updated_at))).all()
    latest = {link.reviewer_email: (r, link) for r, link in rows}
    return [_reply_out(r, link) for r, link in sorted(latest.values(), key=lambda x: x[0].updated_at, reverse=True)]


@router.post("/role-review-responses/{response_id}/reply")
async def reply_to_client(
    response_id: UUID, payload: ReplyIn, request: Request, db: DbDep, repo: RepoDep, principal: VerifiedPrincipalDep, settings: SettingsDep
) -> dict[str, Any]:
    """Email the client the recruiter's own words. They also see it on their page. No candidate is contacted."""
    words = payload.text.strip()
    if not words:
        raise HTTPException(status_code=422, detail="Write your reply first.")
    await ratelimit.enforce(request, ratelimit.FEEDBACK_PER_USER, str(principal.user_id))
    r, link, app = await _response(db, repo, response_id)
    cand = await repo.get_candidate(app.candidate_id)
    if cand is None or cand.pii_cleared_at is not None:
        raise DomainError("erased", "This person's data was erased.", 409)
    goal, org_name = await _goal(repo, link.hiring_goal_id), await _org_name(db, link.organization_id)
    about = cand.name or "a candidate"
    earlier = client_said("You", r.verdict, r.note).replace("You asked:", "You asked about them:", 1)
    email = emails.client_reply(app_url=settings.app_url, company=org_name, sender=_label(principal), reviewer=link.reviewer_name,
                                candidate=about, role=goal.title, earlier=earlier, words=words)
    try:
        await ResendEmailProvider(settings).send_email(
            **email._asdict(), to_email=link.reviewer_email,
            idempotency_key=f"role-review-reply:{r.id}:{_hash(f'{r.updated_at} {words}')[:32]}", from_name=org_name, reply_to=principal.email)
        state = "sent"
    except EmailNotSent:
        state = "failed"
    except EmailDeliveryUncertain:
        state = "uncertain"
    now = datetime.now(UTC)
    r.reply, r.reply_state, r.replied_at = words, state, now
    if state != "failed":
        await _settle_question(db, app, link, now)
        db.add(_event(app, f"Replied To {link.reviewer_name}", words, {"role_review_link_id": str(link.id)}, actor="recruiter"))
    await db.commit()
    return _reply_out(r, link)


@router.post("/role-review-responses/{response_id}/keep")
async def keep_anyway(response_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    """The recruiter read a No, or a Yes that came after an interview was arranged, and
    keeps the person where they are. Their earlier decision stands."""
    r, link, app = await _response(db, repo, response_id)
    if r.verdict == "question":
        raise DomainError("not_an_answer", "They asked a question. Reply to it instead.", 409)
    if r.settled_at is None:
        r.settled_at = datetime.now(UTC)
        what, how = ("Kept On The Shortlist", "is going ahead") if r.verdict == "no" else ("Interview Kept", "is keeping the interview")
        db.add(_event(app, what, f"{_label(principal)} {how} after {link.reviewer_name} said {r.verdict}.",
                      {"role_review_link_id": str(link.id)}, actor="recruiter"))
    await db.commit()
    return _reply_out(r, link)


# ------------------------------------------------------------------ the manager's side


async def _by_token(db, request: Request, token: str) -> tuple[RoleReviewLink, HiringGoal, Organization]:
    await ratelimit.enforce(request, ratelimit.REVIEW_PER_TOKEN, token[:64])
    link = (await db.execute(select(RoleReviewLink).where(RoleReviewLink.token_hash == _hash(token)))).scalar_one_or_none()
    if link is None:
        raise NotFoundError("Link not found")
    return link, await db.get(HiringGoal, link.hiring_goal_id), await db.get(Organization, link.organization_id)


@public_router.get("/reviews/{token}")
async def see_shortlist(token: str, request: Request, db: DbDep) -> dict[str, Any]:
    link, goal, org = await _by_token(db, request, token)
    out: dict[str, Any] = {"status": "closed", "role": goal.title, "organization": org.name, "reviewer": link.reviewer_name, "people": []}
    if not _open(link) or org.suspended_at is not None or goal.status in ("closed", "achieved"):
        return out
    repo = TenantRepository(db, link.organization_id)
    link.last_opened_at = datetime.now(UTC)
    out["people"] = await _page(repo, goal, await _on_link(repo, goal, link), show_pay=link.show_pay, answers=await _answers(db, link))
    await db.flush()
    return {**out, "status": "open"}


class ResponseIn(BaseModel):
    application_id: UUID
    verdict: Literal["yes", "no", "question"]
    note: str = Field(default="", max_length=2000)


@public_router.post("/reviews/{token}/responses")
async def respond(token: str, payload: ResponseIn, request: Request, db: DbDep) -> dict[str, str]:
    link, goal, org = await _by_token(db, request, token)
    if not _open(link) or org.suspended_at is not None or goal.status in ("closed", "achieved"):
        raise DomainError("link_closed", "This link is no longer open. Ask the recruiter for a new one.", 409)
    note = payload.note.strip()
    if payload.verdict == "question" and not note:
        raise HTTPException(status_code=422, detail="Write your question first.")
    repo = TenantRepository(db, link.organization_id)
    app = next((a for a, _ in await _on_link(repo, goal, link) if a.id == payload.application_id), None)
    if app is None:
        raise NotFoundError("This person is no longer on the shortlist")
    await db.refresh(link, with_for_update=True)  # two clicks at once make one answer
    now = datetime.now(UTC)
    r = (await db.execute(select(RoleReviewResponse).where(
        RoleReviewResponse.link_id == link.id, RoleReviewResponse.application_id == app.id))).scalar_one_or_none()
    if r is None:
        r = RoleReviewResponse(id=uuid4(), organization_id=link.organization_id, link_id=link.id, application_id=app.id)
        db.add(r)
    r.verdict, r.note, r.updated_at = payload.verdict, note, now
    r.reply = r.reply_state = r.replied_at = r.settled_at = None  # those were about what they said before
    await _settle_question(db, app, link, now)  # a newer answer settles their earlier question
    if payload.verdict == "question":
        db.add(AttentionItem(
            organization_id=link.organization_id, hiring_goal_id=goal.id, application_id=app.id, reason="reviewer_question",
            context={"kind": "reviewer_question", "title": client_said(link.reviewer_name, "question", note), "description": note,
                     "link_id": str(link.id)}))
    db.add(_event(app, f"Hiring Manager {'Asked' if payload.verdict == 'question' else 'Said'} {_SAID[payload.verdict]}",
                  f"{link.reviewer_name}: {note}" if note else f"{link.reviewer_name} answered through their link.",
                  {"role_review_link_id": str(link.id)}, actor="client"))
    await db.commit()
    return {"verdict": r.verdict}
