"""The search's record as short, numbered facts (chat: open questions).

Recruiters ask about the job, the pipeline and the process in ways no fixed
list of handlers covers: "is this remote?", "where are applicants coming
from?", "has Priya been interviewed?". Every fact here is one sentence
composed from stored rows; `open_question.py` lets the model point at the ones
that answer, and nothing else. A fact that is not recorded is simply absent,
so the Twin can say so.

Free text written by interviewers and notes is never included (only that it
exists and the recommendation chosen), and neither are contact details.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from recruiter_ai.domain.interview_feedback import RECOMMENDATION_LABELS
from recruiter_ai.domain.interview_people import join_names, panels, people_on
from recruiter_ai.domain.interviews import format_slot
from recruiter_ai.domain.models.journey import CandidateMessage, Interview, InterviewFeedback, InterviewNote
from recruiter_ai.domain.models.hiring import Role
from recruiter_ai.domain.models.public_job import PublicJob
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.twin.search_room import ranking
from recruiter_ai.twin.search_room.tools import get_hiring_bar, load_pool

# One line per person up to this many; beyond it the facts say who is left out,
# so a part of the search is never presented as the whole.
MAX_PEOPLE = 150
MAX_TEXT_LINES = 60

_GOAL_STATUS = {
    "draft": "still being drafted",
    "job_drafted": "waiting for you to confirm the job",
    "job_confirmed": "confirmed; how candidates are read is being set up",
    "evaluation_generating": "confirmed; how candidates are read is being set up",
    "evaluation_drafted": "waiting for you to confirm how candidates are read",
    "evaluation_confirmed": "ready to publish",
    "published": "open",
    "paused": "paused",
    "achieved": "filled",
    "closed": "closed",
}
_IMPORTANCE = {"must_have": "a must-have", "preferred": "a nice-to-have", "nice_to_have": "a nice-to-have"}
_MESSAGE_KIND = {
    "rejection": "rejection email",
    "interview_invitation": "interview invitation",
    "interview_cancellation": "interview cancellation",
    "general": "email",
    "apply_invitation": "invitation to apply",
    "interview_confirmation": "interview confirmation",
    "interview_reminder": "interview reminder",
    "acknowledgement": "acknowledgement of their application",
}


@dataclass(frozen=True)
class Fact:
    id: str
    text: str
    person: str | None = None  # the one candidate this fact is about
    group: str = "job"         # job | how | requirements | candidates | process


def day(value: datetime | None) -> str:
    if value is None:
        return "an unknown date"
    return f"{value.day} {value.strftime('%B %Y')}"


def _ago(value: datetime, now: datetime) -> str:
    days = max(0, (now.date() - value.date()).days)
    return "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago"


def _lines(text: str | None) -> list[str]:
    """The job text in quotable pieces: one line or sentence each."""
    out: list[str] = []
    for line in (text or "").splitlines():
        line = line.strip(" \t•*-#")
        for piece in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line) if len(line) > 300 else [line]:
            if piece.strip():
                out.append(piece.strip()[:400])
    return out


def _source(source: str, channel: str | None) -> str:
    from recruiter_ai.http.routes.distribution import source_label

    # In words a sentence can carry: "Chrome extension · Naukri" was read as two sources.
    label = source_label(source, channel)[1]
    if label.startswith("Applied · "):
        return f"{label.removeprefix('Applied · ')}, applying on the job page"
    if label.startswith("Chrome extension · "):
        return f"{label.removeprefix('Chrome extension · ')}, added with the Chrome extension"
    return {"Resume upload": "resumes you uploaded", "Added by hand": "candidates added by hand",
            "Spreadsheet import": "a spreadsheet import", "Earlier candidates": "earlier candidates of yours"}.get(label, label)


async def build_facts(
    repo: TenantRepository, goal, *, about: list[str] | None = None, now: datetime | None = None,
) -> list[Fact]:
    """`about`: application ids the question names. For them the facts also
    say what has not happened, so "Has Meera been interviewed?" gets a "no"."""
    now = now or datetime.now(UTC)
    s = repo.session
    facts: list[Fact] = []

    def add(fid: str, text: str, *, person: str | None = None, group: str = "job") -> None:
        facts.append(Fact(fid, text, person, group))

    # ── The job ──────────────────────────────────────────────────────────
    role = (await s.execute(repo.scoped(select(Role).where(Role.hiring_goal_id == goal.id), Role.organization_id))).scalars().first()
    job = (await s.execute(repo.scoped(select(PublicJob).where(PublicJob.hiring_goal_id == goal.id), PublicJob.organization_id))).scalars().first()
    add("job.today", f"Today is {day(now)}.")
    add("job.title", f"The role is {goal.title}.")
    add("job.openings", f"This search is hiring {goal.target_hires} {'person' if goal.target_hires == 1 else 'people'}.")
    add("job.status", f"The search is {_GOAL_STATUS.get(goal.status, goal.status.replace('_', ' '))}.")
    add("job.opened", f"The search was created on {day(goal.created_at)} ({_ago(goal.created_at, now)}).")
    if goal.closed_at:
        add("job.closed", f"The search was closed on {day(goal.closed_at)}.")
    if role is not None and role.function_label:
        add("job.function", f"The function is {role.function_label}.")
    if role is not None and role.seniority:
        add("job.seniority", f"The seniority is {role.seniority}.")
    location = (job.location if job else None) or (role.location if role else None)
    if location:
        add("job.location", f"The location is {location}.")
    if job is not None:
        if job.work_mode:
            add("job.work_mode", f"The work mode is {job.work_mode.replace('_', ' ')}.")
        if job.employment_type:
            add("job.employment", f"The employment type is {job.employment_type.replace('_', ' ')}.")
        state = {"draft": "drafted but not published", "closed": "closed"}.get(job.status)
        add("job.page", f"The public job page is {state}." if state
            else f"The public job page is live, published on {day(job.published_at)}.")
    else:
        add("job.page", "No public job page has been created for this role.")
    text = _lines(job.public_description if job else None)
    brief = [x for x in _lines(goal.description_raw) if x not in text and x != goal.title]
    for i, line in enumerate((text + brief)[:MAX_TEXT_LINES], start=1):
        add(f"job.text.{i}", f'The job description says: "{line}"')

    # ── How deciding and contacting work here ────────────────────────────
    add("how.decide", "When you shortlist, hold or mark someone as not progressing, only your decision is recorded: the candidate is not told, "
        "and you can undo it from their page for 72 hours.", group="how")
    add("how.next", "After you shortlist someone, the next step is an interview: you propose times from their panel, and the invitation goes "
        "only after you approve it. Interviewers then submit feedback, and the hiring decision is yours.", group="how")
    add("how.reject", "After you mark someone as not progressing, a rejection email goes only if you approve its exact text.", group="how")

    # ── What good looks like ─────────────────────────────────────────────
    requirements = list(await repo.current_requirements(goal))
    for i, r in enumerate(requirements, start=1):
        detail = f" It means: {r.description}" if r.description and r.description.strip().lower() != r.name.strip().lower() else ""
        looked_for = f" Evidence looked for: {r.evidence_needed}" if r.evidence_needed else ""
        add(f"req.{i}", f"{r.name} is {_IMPORTANCE.get(r.importance, 'a requirement')}.{detail}{looked_for}", group="requirements")
    bar = await get_hiring_bar(repo, goal.id)
    if bar is not None and bar.narrative and bar.narrative.strip() != (goal.description_raw or "").strip():
        add("req.profile", f"The person you described: {bar.narrative.strip()[:1200]}", group="requirements")

    # ── The candidates ───────────────────────────────────────────────────
    apps = list(await repo.list_applications_for_goal(goal.id))
    by_app = {str(a.id): a for a in apps}
    pool = ranking.rank(await load_pool(repo, goal.id))
    total = len(pool)
    g = "candidates"
    add("pool.total", f"{total} {'candidate is' if total == 1 else 'candidates are'} in this role.", group=g)
    if total:
        held = {e.application_id for e in pool if e.application_id in by_app and by_app[e.application_id].stage == "sourced"}
        if held:
            # D32: added by the recruiter; nothing is read until they apply.
            add("pool.not_applied", f"{len(held)} of {total} {'was' if len(held) == 1 else 'were'} added by your team and "
                f"{'has' if len(held) == 1 else 'have'} not applied yet.", group=g)
        for lane, n in Counter(ranking.group(e) for e in pool if e.application_id not in held).items():
            add(f"pool.lane.{lane or 'unread'}", f"{n} of {total} {ranking.counted(lane, n)}.", group=g)
        dated = [by_app[e.application_id] for e in pool if e.application_id in by_app]
        for days, label in ((1, "24 hours"), (7, "7 days"), (30, "30 days")):
            n = sum(1 for a in dated if a.created_at >= now - timedelta(days=days))
            add(f"pool.added.{days}", f"{n} of {total} were added in the last {label}.", group=g)
        if dated:
            newest, oldest = max(a.created_at for a in dated), min(a.created_at for a in dated)
            add("pool.newest", f"The most recent candidate was added on {day(newest)} ({_ago(newest, now)}).", group=g)
            add("pool.oldest", f"The first candidate was added on {day(oldest)} ({_ago(oldest, now)}).", group=g)
        for i, (label, n) in enumerate(Counter(_source(a.source, a.channel) for a in dated).most_common(), start=1):
            add(f"pool.source.{i}", f"{n} of {total} came from {label}. "
                f"Of these, {sum(1 for e in pool if e.lane == '1' and e.application_id in by_app and _source(by_app[e.application_id].source, by_app[e.application_id].channel) == label)} "
                "are recommended or shortlisted.", group=g)
        for i, row in enumerate(ranking.pool_breakdown([e for e in pool if e.lane]), start=1):
            add(f"pool.req.{i}", f"{row['requirement']} among candidates read: shown by {row['shown']}, partly shown by {row['partly']}, "
                f"not established for {row['not_established']}, judged against for {row['against']}.", group=g)

    for i, e in enumerate(pool[:MAX_PEOPLE], start=1):
        app = by_app.get(e.application_id)
        line = ranking.describe(e) if e.lane or e.judgments else (
            f"{e.candidate_name or 'Unnamed candidate'} has not "
            + ("applied yet; they were added by your team." if app is not None and app.stage == "sourced" else "been read yet."))
        groups: dict[str, list[str]] = {}
        for j in e.judgments:
            if j.importance != "must_have":
                groups.setdefault(ranking.evidence_label(j.state), []).append(j.requirement_name)
        if groups:
            line += " Preferred " + "; ".join(f"{k}: {', '.join(v)}" for k, v in groups.items()) + "."
        if app is not None:
            line += f" Added on {day(app.created_at)}, from {_source(app.source, app.channel)}."
        add(f"person.{i}", line, person=e.candidate_name, group=g)
    if total > MAX_PEOPLE:
        add("person.rest", f"Only the first {MAX_PEOPLE} of {total} candidates are listed here one by one.", group=g)

    # ── The process ──────────────────────────────────────────────────────
    names = {e.application_id: e.candidate_name or "Unnamed candidate" for e in pool}
    people = {e.application_id: e.candidate_name for e in pool}
    g = "process"
    decided = [e for e in pool if e.decided_by == "recruiter"]
    add("decisions.yours", f"You have decided on {len(decided)} of {total} candidates yourself.", group=g)

    async def rows(model, *conds):
        return (await s.execute(repo.scoped(
            select(model).where(model.hiring_goal_id == goal.id, *conds).order_by(model.created_at), model.organization_id,
        ))).scalars().all()

    interviews = [i for i in await rows(Interview) if i.status != "cancelled" and str(i.application_id) in names]
    add("interviews.total", f"{len(interviews)} {'interview has' if len(interviews) == 1 else 'interviews have'} been set up on this role.", group=g)
    if interviews:
        over = [i for i in interviews if i.status == "completed" or (i.status == "confirmed" and i.confirmed_start and i.confirmed_start <= now)]
        add("interviews.done", f"{len(over)} of {len(interviews)} {'interview has' if len(interviews) == 1 else 'interviews have'} taken place"
            + (f": {', '.join(names[str(i.application_id)] for i in over)}." if over else "."), group=g)
    boards = await panels(s, [i.id for i in interviews])
    for n, i in enumerate(interviews, start=1):
        who = names[str(i.application_id)]
        if i.confirmed_start and i.status in ("confirmed", "completed"):
            past = i.confirmed_start <= now or i.status == "completed"
            when = format_slot(i.confirmed_start, i.timezone, i.duration_minutes)
            what = f"{'took place' if past else 'is confirmed for'} {when}"
        elif i.candidate_note:
            what = "needs new times: the candidate asked for others"
        else:
            what = "is proposed and has no confirmed time yet"
        add(f"interview.{n}", f"{who}: {i.interview_type} interview with {join_names([p.name for p in people_on(i, boards[i.id])])} {what}.",
            person=people[str(i.application_id)], group=g)

    feedback = [f for f in await rows(InterviewFeedback, InterviewFeedback.status == "submitted") if str(f.application_id) in names]
    add("feedback.total", f"{len(feedback)} interview feedback {'form has' if len(feedback) == 1 else 'forms have'} been submitted.", group=g)
    for n, f in enumerate(feedback, start=1):
        rec = RECOMMENDATION_LABELS.get(f.recommendation, "no recommendation")
        add(f"feedback.{n}", f"{names[str(f.application_id)]}: {f.interviewer_name} submitted feedback with the recommendation: {rec}.",
            person=people[str(f.application_id)], group=g)

    sent = [m for m in await rows(CandidateMessage, CandidateMessage.status == "sent") if str(m.application_id) in names]
    add("messages.total", f"{len(sent)} {'email has' if len(sent) == 1 else 'emails have'} been sent to candidates from this role.", group=g)
    for n, m in enumerate(sent, start=1):
        add(f"message.{n}", f"{names[str(m.application_id)]} was emailed an {_MESSAGE_KIND.get(m.kind, 'email')} on {day(m.sent_at)}.".replace("an rejection", "a rejection"),
            person=people[str(m.application_id)], group=g)

    app_ids = [a.id for a in apps]
    notes = Counter(
        str(x) for x in (await s.execute(repo.scoped(
            select(InterviewNote.application_id).where(InterviewNote.application_id.in_(app_ids)), InterviewNote.organization_id,
        ))).scalars()
    ) if app_ids else Counter()
    for n, (app_id, count) in enumerate(notes.items(), start=1):
        if app_id in names:
            add(f"notes.{n}", f"{names[app_id]} has {count} {'note' if count == 1 else 'notes'} on their page.", person=people[app_id], group=g)

    for n, app_id in enumerate(about or [], start=1):
        who = names.get(app_id)
        if who is None:
            continue
        for rows_, kind, line in (
            (interviews, "interview", "No interview has been set up for {}."),
            (feedback, "feedback", "No interview feedback has been submitted for {}."),
            (sent, "message", "{} has not been emailed from this role."),
        ):
            if not any(str(r.application_id) == app_id for r in rows_):
                add(f"none.{kind}.{n}", line.format(who), person=people[app_id], group=g)
        if app_id not in notes:
            add(f"none.notes.{n}", f"{who} has no notes on their page.", person=people[app_id], group=g)
    return facts
