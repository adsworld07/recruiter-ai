"""Asking interviewers for feedback when an interview ends (B-04).

The interviewer is a colleague, not a candidate, so no approval is needed
(D1 covers candidate email). Asked once, reminded once on the next working day,
and not at all when the recruiter switched it off, has already asked, or has
already decided. The request is the same link a recruiter can send by hand
(http/routes/feedback_requests.py).

One link per interviewer (B-11). It goes out when the interview is booked and
shows when, where and what to ask; after the interview the same link is the form.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select

from recruiter_ai.communication import emails
from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider
from recruiter_ai.domain.interview_people import Person, interviewers, panels, people_on
from recruiter_ai.domain.interviews import format_slot, spoken
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import Interview, InterviewFeedbackRequest
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.models.user import User
from recruiter_ai.domain.next_step import ENDED_PHASES, add_working_days, load_standings
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.domain.working_agreements import agreed

logger = logging.getLogger(__name__)

# An interview that ended longer ago than this is left to the recruiter: after
# an outage nobody should get a request about last month.
LOOKBACK = timedelta(days=3)
LINK_LIFETIME = timedelta(days=14)
NO_LONGER_WANTED = {*ENDED_PHASES, "hired", "offer_made", "offer_accepted"}


def hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode()).hexdigest()


def link_token(settings, request_id: UUID) -> str:
    """Derived, not random, so the reminder can carry the same link without the
    link ever being stored."""
    key = settings.secret_key.get_secret_value().encode()
    return hmac.new(key, f"feedback-request:{request_id}".encode(), hashlib.sha256).hexdigest()


def _ends():
    return Interview.confirmed_start + func.make_interval(0, 0, 0, 0, 0, Interview.duration_minutes)


async def _wanted(session, interview: Interview, now: datetime, agreement: str = "ask_feedback") -> bool:
    """Feedback still matters: the role is open, nobody has decided, and none is in."""
    org = await session.get(Organization, interview.organization_id)
    app = await session.get(CandidateApplication, interview.application_id)
    if org is None or org.suspended_at is not None or app is None or not (agreed(org, "ask_feedback") and agreed(org, agreement)):
        return False
    facts = (await load_standings(TenantRepository(session, interview.organization_id), [app], now=now))[app.id].facts
    if facts.erased or not facts.role_open or facts.action in NO_LONGER_WANTED:
        return False
    return not any(i.feedback_in for i in facts.interviews if i.id == str(interview.id))


async def send_preparation(session, settings, provider, r: InterviewFeedbackRequest, interview: Interview, *, again: str = "") -> bool:
    """The booking, what to ask, and the link that later collects the feedback."""
    app = await session.get(CandidateApplication, r.application_id)
    cand = await session.get(Candidate, app.candidate_id)
    goal = await session.get(HiringGoal, r.hiring_goal_id)
    org = await session.get(Organization, r.organization_id)
    booked_by = await session.get(User, r.created_by_user_id)
    link = f"{settings.app_url.rstrip('/')}/f/{link_token(settings, r.id)}"
    who = (cand.name if cand else None) or "the candidate"
    when = format_slot(interview.confirmed_start, interview.timezone, interview.duration_minutes)
    email = emails.interview_details(
        app_url=settings.app_url, company=org.name, interviewer=r.reviewer_name, candidate=who, role=goal.title, when=when,
        where=interview.meeting_url or interview.location, link=link, booked_by=(booked_by.name or booked_by.email) if booked_by else None)
    try:
        await provider.send_email(
            **email._asdict(), to_email=r.reviewer_email,
            idempotency_key=f"feedback-request:{r.id}:prepare{again}", from_name=org.name, reply_to=booked_by.email if booked_by else None)
        r.email_state = "sent"
    except EmailNotSent as exc:
        logger.warning("interview_preparation_not_sent request=%s: %s", r.id, exc)
        r.email_state = "failed"
        return False
    except EmailDeliveryUncertain:
        r.email_state = "uncertain"
    return True


def _new_request(settings, interview: Interview, person: Person, *, now: datetime, asked_at: datetime | None) -> InterviewFeedbackRequest:
    rid = uuid4()
    ends = interview.confirmed_start + timedelta(minutes=interview.duration_minutes)
    return InterviewFeedbackRequest(
        id=rid, organization_id=interview.organization_id, application_id=interview.application_id,
        hiring_goal_id=interview.hiring_goal_id, interview_id=interview.id, reviewer_name=person.name,
        reviewer_email=person.address, interview_type=interview.interview_type, token_hash=hash_token(link_token(settings, rid)),
        status="open", expires_at=max(now, ends) + LINK_LIFETIME, email_state="pending", automatic=True,
        created_by_user_id=interview.created_by_user_id, created_at=now, asked_at=asked_at,
    )


async def prepare(session_factory, settings, interview_id: UUID, *, provider) -> set[str]:
    """Send each interviewer their link now that a time is booked. Returns the
    addresses that have one. Nobody is asked for anything yet (`asked_at` is null)."""
    R = InterviewFeedbackRequest
    done: set[str] = set()
    async with session_factory() as session:
        # Locked, so a job delivered twice makes one link each.
        interview = (await session.execute(select(Interview).where(Interview.id == interview_id).with_for_update())).scalar_one_or_none()
        if interview is None or interview.status != "confirmed":
            return done
        have = {r.reviewer_email for r in (await session.execute(
            select(R).where(R.interview_id == interview.id, R.status != "cancelled"))).scalars()}
        fresh = []
        for person in await interviewers(session, interview):
            if person.address in have:
                done.add(person.address)
            elif person.address:
                have.add(person.address)
                r = _new_request(settings, interview, person, now=datetime.now(UTC), asked_at=None)
                session.add(r)
                fresh.append(r)
        await session.commit()
        for r in fresh:
            if await send_preparation(session, settings, provider, r, interview):
                done.add(r.reviewer_email)
        await session.commit()
    return done


async def _send(session, settings, provider, r: InterviewFeedbackRequest, *, reminder: bool) -> None:
    app = await session.get(CandidateApplication, r.application_id)
    cand = await session.get(Candidate, app.candidate_id)
    goal = await session.get(HiringGoal, r.hiring_goal_id)
    org = await session.get(Organization, r.organization_id)
    booked_by = await session.get(User, r.created_by_user_id)
    token = link_token(settings, r.id)
    r.token_hash = hash_token(token)
    link = f"{settings.app_url.rstrip('/')}/f/{token}"
    who = (cand.name if cand else None) or "the candidate"
    email = emails.feedback_request(
        app_url=settings.app_url, company=org.name, interviewer=r.reviewer_name, candidate=who, role=goal.title, link=link,
        kind=spoken(r.interview_type), reminder=reminder, days=None if reminder else LINK_LIFETIME.days)
    try:
        await provider.send_email(
            **email._asdict(), to_email=r.reviewer_email, idempotency_key=f"feedback-request:{r.id}:{'reminder' if reminder else 'first'}",
            from_name=org.name, reply_to=booked_by.email if booked_by else None,
        )
        r.email_state = "sent"
    except EmailNotSent as exc:
        logger.warning("feedback_request_not_sent request=%s reminder=%s: %s", r.id, reminder, exc)
        if not reminder:  # the first email did arrive; only the reminder didn't
            r.email_state = "failed"
    except EmailDeliveryUncertain:
        r.email_state = "uncertain"


async def _ask(session_factory, settings, provider, now: datetime) -> None:
    R = InterviewFeedbackRequest
    due = (
        select(Interview)
        .where(
            Interview.status.in_(("confirmed", "completed")), Interview.auto_feedback_request.is_(True),
            Interview.confirmed_start.is_not(None), _ends() <= now, _ends() >= now - LOOKBACK)
        .order_by(Interview.confirmed_start)
    )

    async def unasked(session, interviews: list[Interview]) -> dict[UUID, list[tuple[Person, InterviewFeedbackRequest | None]]]:
        """Who still has to be asked, with the link they were given when it was booked."""
        boards = await panels(session, [i.id for i in interviews])
        made = list((await session.execute(select(R).where(
            or_(R.interview_id.in_([i.id for i in interviews]),
                R.interview_id.is_(None) & R.application_id.in_([i.application_id for i in interviews])
                & (R.status == "open") & (R.expires_at > now))))).scalars())
        out = {}
        for i in interviews:
            todo = []
            for person in people_on(i, boards[i.id]):
                # Any earlier request, whatever became of it, means they were dealt with.
                mine = [r for r in made if r.reviewer_email == person.address
                        and (r.interview_id == i.id or (r.interview_id is None and r.application_id == i.application_id))]
                if person.address and all(r.automatic and r.status == "open" and r.asked_at is None for r in mine):
                    todo.append((person, mine[0] if mine else None))
            if todo:
                out[i.id] = todo
        return out

    async with session_factory() as session:
        waiting = list(await unasked(session, list((await session.execute(due)).scalars())))[:200]
    for iid in waiting:
        async with session_factory() as session:
            interview = (await session.execute(due.where(Interview.id == iid).with_for_update(skip_locked=True))).scalar_one_or_none()
            if interview is None or not await _wanted(session, interview, now):
                continue
            asked = []
            for person, r in (await unasked(session, [interview])).get(iid, []):
                if r is None:
                    r = _new_request(settings, interview, person, now=now, asked_at=now)
                    session.add(r)
                else:
                    r.asked_at, r.email_state, r.expires_at = now, "pending", now + LINK_LIFETIME
                asked.append(r)
                session.add(TimelineEvent(
                    organization_id=interview.organization_id, application_id=interview.application_id,
                    title="Feedback Requested", sort_key=int(now.timestamp()),
                    why=f"The {spoken(interview.interview_type)} ended, so I asked for feedback from {person.name} ({person.address}).",
                    event_data={"feedback_request_id": str(r.id), "interview_id": str(interview.id), "automatic": True},
                    actor="twin",
                ))
            await session.commit()  # recorded before any email: a crash can lose one, never send two
            for r in asked:
                await _send(session, settings, provider, r, reminder=False)
            await session.commit()


async def _follow_up(session_factory, settings, provider, now: datetime) -> None:
    """Try a failed first email again; send the one reminder."""
    R = InterviewFeedbackRequest
    async with session_factory() as session:
        ids = list((await session.execute(
            select(R.id).where(
                R.automatic.is_(True), R.status == "open", R.expires_at > now, R.asked_at.is_not(None),
                or_((R.email_state == "failed") & (R.asked_at >= now - LOOKBACK),
                    R.email_state.in_(("sent", "uncertain")) & R.nudged_at.is_(None)
                    & (R.asked_at <= now - timedelta(days=1))))
            .order_by(R.asked_at).limit(200))).scalars())
    for rid in ids:
        async with session_factory() as session:
            r = (await session.execute(select(R).where(R.id == rid).with_for_update(skip_locked=True))).scalar_one_or_none()
            if r is None or r.status != "open":
                continue
            retry = r.email_state == "failed"
            if not retry and (r.email_state not in ("sent", "uncertain") or r.nudged_at is not None or now < add_working_days(r.asked_at, 1)):
                continue
            interview = await session.get(Interview, r.interview_id) if r.interview_id else None
            if interview is None or interview.status not in ("confirmed", "completed") or not interview.auto_feedback_request \
                    or not await _wanted(session, interview, now, "ask_feedback" if retry else "nudge_feedback"):
                continue
            if retry:
                r.email_state = "pending"
            else:
                r.nudged_at = now
                session.add(TimelineEvent(
                    organization_id=r.organization_id, application_id=r.application_id, title="Feedback Reminder",
                    sort_key=int(now.timestamp()), why=f"I reminded {r.reviewer_name} ({r.reviewer_email}) about their feedback.",
                    event_data={"feedback_request_id": str(r.id), "automatic": True}, actor="twin"))
            await session.commit()
            await _send(session, settings, provider, r, reminder=not retry)
            await session.commit()


async def run(session_factory, settings, *, provider=None, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    provider = provider or ResendEmailProvider(settings)
    await _follow_up(session_factory, settings, provider, now)
    await _ask(session_factory, settings, provider, now)
