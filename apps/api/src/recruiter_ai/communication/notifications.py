"""Recruiter notification emails (recruiter simulation, 2026-12-11).

The Settings page offered four email toggles that nothing read. These are the
emails behind them, sent to recruiters about their own workspace (never to
candidates):

- hourly digest, at most one email an hour and none when nothing happened:
  new applications through the job page (`email_candidate_applied`), people
  the Twin recommends (`email_promising_candidate`), and new items that need
  the recruiter (`email_attention_required`);
- weekly summary on Mondays (`email_weekly_summary`, off by default).

A cursor per member and kind records what they have been told. It moves only
after the provider accepts the email (or may have: an uncertain send is never
repeated), so nothing is announced twice and a failed send is retried. A
backlog is capped so an outage never turns into one enormous email.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.communication import layout
from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider
from recruiter_ai.communication.layout import Button, Email, Item, Items, Prose
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.recruiter_profile import RecruiterProfile
from recruiter_ai.domain.models.user import Membership, NotificationCursor, User
from recruiter_ai.domain import role_signals
from recruiter_ai.domain.next_step import became_yours, load_standings
from recruiter_ai.domain.repositories import TenantRepository

logger = logging.getLogger(__name__)

DIGEST = "digest"
WEEKLY = "weekly"
FIRST_DIGEST_LOOKBACK = timedelta(hours=1)
MAX_BACKLOG = timedelta(hours=24)
WEEK = timedelta(days=7)
DEFAULTS = {
    "email_candidate_applied": True,
    "email_promising_candidate": True,
    "email_attention_required": True,
    "email_weekly_summary": False,
}
# next-step kind (domain/next_step.py) -> (one, many)
NEEDS_WORDS: dict[str, tuple[str, str]] = {
    "screening_approval": ("screening question to approve", "screening questions to approve"),
    "function_review": ("background to review", "backgrounds to review"),
    "unknown_function": ("background to review", "backgrounds to review"),
    "unreadable_resume": ("resume that couldn't be read", "resumes that couldn't be read"),
    "screening_unanswered": ("candidate who hasn't replied", "candidates who haven't replied"),
    "possible_duplicate": ("possible duplicate", "possible duplicates"),
    "nothing_to_read": ("person with no resume yet", "people with no resume yet"),
    "processing_failed": ("resume I couldn't finish reading", "resumes I couldn't finish reading"),
    "must_haves_open": ("candidate with must-haves to review", "candidates with must-haves to review"),
    "screening_inconclusive": ("screening answer to review", "screening answers to review"),
    "interview_times": ("person who needs other interview times", "people who need other interview times"),
    "new_times": ("person who needs other interview times", "people who need other interview times"),
    "decide": ("candidate to decide on", "candidates to decide on"),
    "decide_after_interviews": ("candidate with interview feedback in", "candidates with interview feedback in"),
    "read_failed": ("resume I couldn't read", "resumes I couldn't read"),
    "add_resume": ("person with no resume yet", "people with no resume yet"),
    "message_failed": ("email that didn't send", "emails that didn't send"),
    "message_unconfirmed": ("email that may not have arrived", "emails that may not have arrived"),
    "message_bounced": ("email that bounced", "emails that bounced"),
    "no_reply": ("interview invitation with no answer", "interview invitations with no answer"),
    "offer_quiet": ("offer with no answer", "offers with no answer"),
    "feedback_late": ("interviewer who still owes feedback", "interviewers who still owe feedback"),
    "feedback_not_sent": ("feedback request that didn't send", "feedback requests that didn't send"),
    "reviewer_question": ("question from a hiring manager", "questions from hiring managers"),
    "client_no": ("answer from a hiring manager", "answers from hiring managers"),
    "client_yes": ("answer from a hiring manager", "answers from hiring managers"),
    "feedback_ask": ("interview to collect feedback on", "interviews to collect feedback on"),
}
# Steps the recruiter's own click has just created. Emailing them about it is noise.
OWN_DOING = {"schedule", "send_invitation", "record_time", "message_draft", "cancel_interview"}
CLIENT_ANSWER = NEEDS_WORDS["client_no"]
OTHER_ITEM = ("item that needs you", "items that need you")
WAITING_ITEM = ("item waiting for you", "items waiting for you")


@dataclass
class RoleNews:
    title: str
    hiring_goal_id: UUID
    applied: int = 0
    recommended: list[str] = field(default_factory=list)
    needs_you: Counter = field(default_factory=Counter)  # (one, many) -> count
    decided: int = 0
    warning: str | None = None

    def empty(self) -> bool:
        return not (self.applied or self.recommended or self.needs_you or self.decided or self.warning)


def preferences(profile: RecruiterProfile | None) -> dict[str, bool]:
    stored = ((profile.preferences or {}).get("notifications") or {}) if profile else {}
    return {k: bool(stored.get(k, v)) for k, v in DEFAULTS.items()}


async def _news(
    session, organization_id: UUID, since: datetime, until: datetime, prefs: dict[str, bool], *, weekly: bool,
    user_id: UUID | None = None,
) -> list[RoleNews]:
    goals = {
        g.id: g
        for g in (
            await session.execute(select(HiringGoal).where(HiringGoal.organization_id == organization_id))
        ).scalars()
    }
    news: dict[UUID, RoleNews] = {}
    if not weekly:
        # A role that has closed since asks for nothing more. The week in review still counts it.
        goals = {gid: g for gid, g in goals.items() if g.status not in ("closed", "achieved")}
    if not weekly and user_id is not None:
        # B-14: the digest follows the role's owner. No owner, or one who has
        # left or is paused: everyone hears, so no role's news is lost.
        here = set((await session.execute(
            select(Membership.user_id).join(User, User.id == Membership.user_id)
            .where(Membership.organization_id == organization_id, User.suspended_at.is_(None)))).scalars())
        goals = {gid: g for gid, g in goals.items() if g.owner_user_id == user_id or g.owner_user_id not in here}

    def role(goal_id: UUID) -> RoleNews | None:
        goal = goals.get(goal_id)
        if goal is None:
            return None
        return news.setdefault(goal_id, RoleNews(title=goal.title, hiring_goal_id=goal_id))

    if prefs["email_candidate_applied"] or weekly:
        rows = (
            await session.execute(
                select(CandidateApplication.hiring_goal_id).where(
                    CandidateApplication.organization_id == organization_id,
                    CandidateApplication.source == "public_application",
                    CandidateApplication.created_at > since,
                    CandidateApplication.created_at <= until,
                )
            )
        ).scalars()
        for goal_id in rows:
            if (r := role(goal_id)) is not None:
                r.applied += 1

    recommended_apps: set[UUID] = set()
    if prefs["email_promising_candidate"] or weekly:
        rows = (
            await session.execute(
                select(Decision.hiring_goal_id, Decision.application_id, Candidate.name)
                .join(CandidateApplication, CandidateApplication.id == Decision.application_id)
                .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
                .where(
                    Decision.organization_id == organization_id,
                    Decision.created_by == "twin",
                    Decision.lane == "1",
                    Decision.created_at > since,
                    Decision.created_at <= until,
                    # Still recommended now, and the person was not erased.
                    CandidateApplication.current_decision_id == Decision.id,
                    Candidate.pii_cleared_at.is_(None),
                )
            )
        ).all()
        for goal_id, app_id, name in rows:
            if app_id in recommended_apps:
                continue
            recommended_apps.add(app_id)
            if (r := role(goal_id)) is not None:
                r.recommended.append((name or "").strip() or "An unnamed candidate")

    if prefs["email_attention_required"] or weekly:
        # B-01: the same rule as Home and the role page, so the three never disagree.
        open_apps = (
            await session.execute(
                select(CandidateApplication)
                .join(HiringGoal, HiringGoal.id == CandidateApplication.hiring_goal_id)
                .where(
                    CandidateApplication.organization_id == organization_id,
                    HiringGoal.status.not_in(("closed", "achieved")),
                )
            )
        ).scalars().all()
        repo = TenantRepository(session, organization_id)
        standings = await load_standings(repo, list(open_apps), now=until)
        for app in open_apps:
            step = standings[app.id].step
            if step.who != "you" or (r := role(app.hiring_goal_id)) is None:
                continue
            if weekly:  # everything waiting now, not just what is new
                r.needs_you[WAITING_ITEM] += 1
                continue
            at = became_yours(step)
            if (step.kind in OWN_DOING and not step.client_replied) or at is None or not since < at <= until:
                continue
            if app.id in recommended_apps and step.kind == "decide":
                continue  # already named above
            r.needs_you[CLIENT_ANSWER if step.kind == "schedule" else NEEDS_WORDS.get(step.kind, OTHER_ITEM)] += 1

    if prefs["email_attention_required"] and not weekly:
        # B-18: said once, on the day a role's quiet week runs out.
        for gid, s in (await role_signals.for_roles(TenantRepository(session, organization_id), now=until)).items():
            if s.quiet_since is not None and since < s.quiet_since <= until and (r := role(gid)) is not None:
                r.warning = s.health["text"]

    if weekly:
        rows = (
            await session.execute(
                select(Decision.hiring_goal_id).where(
                    Decision.organization_id == organization_id,
                    # recruiter:<user id>; an undo ("recruiter-undo:") is not a decision.
                    Decision.created_by.like("recruiter:%"),
                    Decision.created_at > since,
                    Decision.created_at <= until,
                )
            )
        ).scalars()
        for goal_id in rows:
            if (r := role(goal_id)) is not None:
                r.decided += 1

    return [n for n in news.values() if not n.empty()]


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _role_lines(r: RoleNews, *, weekly: bool) -> list[str]:
    lines = []
    if r.applied:
        lines.append(f"{_count(r.applied, 'new application', 'new applications')} through your job page")
    if r.recommended:
        names = ", ".join(r.recommended[:5]) + (f" and {len(r.recommended) - 5} more" if len(r.recommended) > 5 else "")
        lines.append(f"{'Strong match' if len(r.recommended) == 1 else 'Strong matches'}: {names}")
    for (one, many), n in sorted(r.needs_you.items()):
        lines.append(_count(n, one, many))
    if r.warning:
        lines.append(r.warning)
    if weekly and r.decided:
        lines.append(f"{_count(r.decided, 'decision', 'decisions')} made by your team")
    return lines


def compose(*, app_url: str, organization_name: str, news: list[RoleNews], weekly: bool) -> Email:
    """The hourly update, or the week. Each role links to its page; one button opens what comes first."""
    base = app_url.rstrip("/")
    strong = sum(len(r.recommended) for r in news)
    needs = sum(sum(r.needs_you.values()) for r in news)
    if weekly:
        subject = f"Your week in {organization_name}"
    elif strong:
        subject = f"{_count(strong, 'strong match', 'strong matches')} from your assistant"
    elif needs:
        subject = f"{needs} new {'item needs' if needs == 1 else 'items need'} you in Recruiter AI"
    elif any(r.applied for r in news):
        subject = "New applications in Recruiter AI"
    else:
        subject = f"A quiet week for {news[0].title}" if len(news) == 1 else "Some roles have had a quiet week"
    items = [Item(r.title, f"{base}/goals/{r.hiring_goal_id}", _role_lines(r, weekly=weekly)) for r in news]
    first = items[0]
    return layout.compose(
        app_url=app_url, subject=subject, title=subject, preview=f"{first.title}: {', '.join(first.lines)}",
        parts=[
            Prose("Here's your week." if weekly else "Since the last update:"),
            Items(items),
            Button("Open the role", first.url) if len(items) == 1 else Button("Open Home", f"{base}/"),
        ],
        notes=["I recommend; you decide. Nothing is sent to candidates without your approval.",
               f"To change these emails, open Settings, then Notifications: {base}/settings"],
    )


async def _members(session) -> list[tuple[Membership, User, Organization, RecruiterProfile | None]]:
    rows = (
        await session.execute(
            select(Membership, User, Organization)
            .join(User, User.id == Membership.user_id)
            .join(Organization, Organization.id == Membership.organization_id)
            # D30: nobody paused by Recruiter AI, and no paused workspace, is emailed.
            .where(User.suspended_at.is_(None), Organization.suspended_at.is_(None))
        )
    ).all()
    profiles = {
        (p.user_id, p.organization_id): p for p in (await session.execute(select(RecruiterProfile))).scalars()
    }
    return [(m, u, o, profiles.get((u.id, o.id))) for m, u, o in rows]


async def run(
    session_factory, settings, *, kind: str = DIGEST, now: datetime | None = None, provider: Any = None
) -> dict[str, int]:
    """Send one round of `kind` emails. Safe to run concurrently with itself
    only in the sense that a cursor row is locked while its member is handled."""
    now = now or datetime.now(UTC)
    provider = provider or ResendEmailProvider(settings)
    weekly = kind == WEEKLY
    stats = Counter()
    async with session_factory() as session:
        members = await _members(session)
    for _membership, user, org, profile in members:
        prefs = preferences(profile)
        wanted = prefs["email_weekly_summary"] if weekly else any(
            prefs[k] for k in ("email_candidate_applied", "email_promising_candidate", "email_attention_required")
        )
        if not wanted:
            stats["off"] += 1
            continue
        async with session_factory() as session:
            cursor = (
                await session.execute(
                    select(NotificationCursor)
                    .where(
                        NotificationCursor.user_id == user.id,
                        NotificationCursor.organization_id == org.id,
                        NotificationCursor.kind == kind,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if weekly:
                if cursor and cursor.covered_until > now - timedelta(days=6):
                    stats["already_sent"] += 1
                    continue
                since = now - WEEK
            else:
                since = cursor.covered_until if cursor else now - FIRST_DIGEST_LOOKBACK
                since = max(since, now - MAX_BACKLOG)
            news = await _news(session, org.id, since, now, prefs, weekly=weekly, user_id=user.id)
            advance = True
            if news:
                email = compose(
                    app_url=settings.app_url, organization_name=org.name, news=news, weekly=weekly
                )
                try:
                    await provider.send_email(
                        **email._asdict(), to_email=user.email,
                        idempotency_key=f"{kind}:{user.id}:{org.id}:{now.isoformat()}",
                    )
                    stats["sent"] += 1
                except EmailDeliveryUncertain as exc:
                    # Maybe sent: never repeat it.
                    stats["uncertain"] += 1
                    logger.warning("notifications.uncertain user=%s kind=%s error=%s", user.id, kind, exc)
                except EmailNotSent as exc:
                    advance = False
                    stats["not_sent"] += 1
                    logger.warning("notifications.not_sent user=%s kind=%s error=%s", user.id, kind, exc)
            else:
                stats["nothing_new"] += 1
            if not advance and cursor is None and not weekly:
                # Remember where this window started, so the retry covers it.
                session.add(NotificationCursor(
                    user_id=user.id, organization_id=org.id, kind=kind, covered_until=since, last_sent_at=None,
                ))
                await session.commit()
            if advance:
                if cursor is None:
                    session.add(NotificationCursor(
                        user_id=user.id, organization_id=org.id, kind=kind, covered_until=now,
                        last_sent_at=now if news else None,
                    ))
                else:
                    cursor.covered_until = now
                    if news:
                        cursor.last_sent_at = now
                await session.commit()
    logger.info("notifications.run kind=%s %s", kind, dict(stats))
    return dict(stats)

