"""Where a candidate is, who it waits on, and what is next (B-01).

`next_step(facts)` is pure and rule-based: no model, no I/O. It is derived each
time it is read, so it cannot go stale. `load_facts` gathers the facts for any
number of people in a fixed number of queries. Home, the role page, the digest
email and the Twin all use this; nothing else decides what "needs you" means.

`who`: "you" (the recruiter must act) | "candidate" | "interviewer" | "twin" |
"nobody" (nothing is owed right now).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select

from recruiter_ai.communication.bounces import is_bounced
from recruiter_ai.domain.duplicates import KEPT, PAST_DECIDING, STANDING
from recruiter_ai.domain.interviews import overtaken, spoken

CANDIDATE_REPLY_DAYS = 3
FEEDBACK_WORKING_DAYS = 1
OFFER_REPLY_DAYS = 5

PHASES = {
    "not_applied": "Not yet applied",
    "new": "New",
    "shortlisted": "Shortlisted",
    "interviewing": "Interviewing",
    "deciding": "Deciding",
    "offer": "Offer",
    "hired": "Hired",
    "on_hold": "On hold",
    "not_progressing": "Not progressing",
    "offer_declined": "Offer declined",
    "withdrew": "Withdrew",
}
ENDED_PHASES = {"reject": "not_progressing", "offer_declined": "offer_declined", "withdrew": "withdrew"}

# Open questions the Twin or a candidate raised, in the recruiter's words: (what, action).
# Where the Twin is the one who acted, it says so in the first person, as it does on Home and in chat.
ATTENTION_LABELS: dict[str, tuple[str, str]] = {
    "screening_approval": ("I drafted a screening question. It needs your approval.", "Review question"),
    "function_review": ("Their background differs from the role or is unclear.", "Decide"),
    # G1 (D77): the resume and the interview disagree on a must-have; neither was taken over the other.
    "sources_disagree": ("The resume and the interview disagree. Your call.", "Decide"),
    "unknown_function": ("Their background differs from the role or is unclear.", "Decide"),
    "unreadable_resume": ("Their resume couldn't be read.", "Check resume"),
    "screening_unanswered": ("They haven't replied to the screening question.", "Decide"),
    "possible_duplicate": ("They may be the same person as another candidate.", "Check"),
    "nothing_to_read": ("There is nothing to read yet.", "Add resume"),
    "must_haves_open": ("Some must-haves aren't established from the resume.", "Decide"),
    "screening_inconclusive": ("A must-have is still open after their answer.", "Decide"),
    "processing_failed": ("I couldn't finish reading their resume.", "Open"),
    "interview_times": ("They need other interview times.", "Offer times"),
}


@dataclass(frozen=True)
class Attention:
    kind: str
    title: str | None
    at: datetime | None
    held: str | None = None  # F2: why a file was not opened, in one sentence for the recruiter


@dataclass(frozen=True)
class MessageFacts:
    """The one candidate email that needs the recruiter: a draft, or a send that failed."""

    what: str
    state: str  # draft | not_sent | approved_not_sent | unconfirmed | bounced
    at: datetime | None


@dataclass(frozen=True)
class InterviewFacts:
    id: str
    status: str
    interview_type: str
    interviewer: str
    interviewer_email: str | None
    start: datetime | None
    end: datetime | None
    when: str | None
    last_slot: datetime | None
    candidate_note: str | None
    invitation: str | None  # candidate_messages.delivery_state, None when there is no email
    invitation_at: datetime | None
    created_at: datetime | None
    feedback_in: bool
    # "sent" | "failed" | "will_send" | None: nobody has asked, and nobody will.
    asked: str | None = "sent"
    # B-17: on a panel, who still owes feedback ("Dev and Mina"). None: the interviewer.
    owing: str | None = None
    confirmed_at: datetime | None = None
    # New times for an interview that still stands until they are sent.
    replaces: str | None = None
    # When the candidate said none of the offered times work.
    replied_at: datetime | None = None


@dataclass(frozen=True)
class ClientReply:
    """The latest thing one client or hiring manager said about this person. An opinion."""

    name: str
    verdict: str  # yes | no | question
    note: str
    at: datetime
    settled: bool = False  # the recruiter read it and is going ahead as planned


@dataclass(frozen=True)
class Facts:
    now: datetime
    created_at: datetime | None = None
    role_open: bool = True
    applied: bool = True
    invitation: str | None = None  # not applied only
    action: str | None = None  # the recruiter's standing decision
    action_at: datetime | None = None
    twin_lane: str | None = None
    read_at: datetime | None = None
    after_interview: bool = False  # G1: the Twin's read was made again after an interview
    after_answer: bool = False  # it includes their answer to the screening question
    earlier_list: bool = False  # what the role looks for has changed since that read
    reading: bool = False
    read_failed: bool = False
    has_resume: bool = False
    awaiting_answer: bool = False
    attention: Attention | None = None
    message: MessageFacts | None = None
    interviews: list[InterviewFacts] = field(default_factory=list)
    loose_feedback: int = 0
    last_feedback_at: datetime | None = None
    has_email: bool = False
    told: bool = False
    # Another entry for the same person on this role goes on, or is the one to tell.
    told_elsewhere: bool = False
    # The furthest the recruiter has taken another entry for the same person on this role.
    kept_entry: str | None = None
    erased: bool = False
    client: tuple[ClientReply, ...] = ()


@dataclass(frozen=True)
class Step:
    phase: str
    phase_label: str
    who: str
    kind: str
    label: str
    action: str | None = None
    since: datetime | None = None
    # Someone outside has answered and is waiting on the recruiter: a client, or a
    # candidate who can't make any of the offered times. First in "Needs you".
    client_replied: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase, "phase_label": self.phase_label, "who": self.who, "kind": self.kind,
            "label": self.label, "action": self.action, "since": self.since.isoformat() if self.since else None,
            "client_replied": self.client_replied,
        }


def add_working_days(start: datetime, days: int) -> datetime:
    """`days` working days (Monday to Friday) after `start`."""
    out = start
    while days > 0:
        out += timedelta(days=1)
        if out.weekday() < 5:
            days -= 1
    return out


def _live(f: Facts) -> list[InterviewFacts]:
    """One entry for each interview. While new times wait to be sent, they and the
    interview they would replace are one: the new times, unless they were overtaken."""
    live = [i for i in f.interviews if i.status in ("draft", "proposed", "confirmed", "completed")]
    by_id = {i.id: i for i in live}
    drop: set[str] = set()
    for new in live:
        old = by_id.get(new.replaces or "")
        if old is None or new.status not in ("draft", "proposed"):
            continue
        late = new.created_at is not None and overtaken(
            created_at=new.created_at, status=old.status, confirmed_at=old.confirmed_at, start=old.start, now=f.now)
        drop.add(new.id if late else old.id)
    return [i for i in live if i.id not in drop]


def _held(i: InterviewFacts, now: datetime) -> bool:
    return i.status == "completed" or (i.status == "confirmed" and i.end is not None and i.end <= now)


def _still_open(i: InterviewFacts, now: datetime) -> bool:
    return i.status in ("draft", "proposed", "confirmed") and not _held(i, now)


def phase_of(f: Facts) -> str:
    if f.action in ENDED_PHASES:
        return ENDED_PHASES[f.action]
    if f.action == "hired":
        return "hired"
    if f.action in ("offer_made", "offer_accepted"):
        return "offer"
    if not f.applied:
        return "not_applied"
    if f.action == "hold":
        return "on_hold"
    live = _live(f)
    if live:
        done = all(_held(i, f.now) and i.feedback_in for i in live)
        return "deciding" if done else "interviewing"
    if f.loose_feedback:
        return "deciding"
    return "shortlisted" if f.action == "advance" else "new"


def _cannot_make(i: InterviewFacts) -> bool:
    """They said none of the times we offered work."""
    return i.status == "proposed" and bool(i.candidate_note)


def _new_times_drafted(f: Facts) -> bool:
    """New times are written for someone who couldn't make the earlier ones: the
    step is to send them, not to offer times again."""
    by_id = {i.id: i for i in f.interviews}
    return any(i.status == "draft" and (old := by_id.get(i.replaces or "")) is not None and _cannot_make(old) for i in _live(f))


def _interview_step(i: InterviewFacts, f: Facts) -> tuple[str, str, str, str | None, datetime | None]:
    """(who, kind, label, action, since) for one interview."""
    name = spoken(i.interview_type)
    if i.status == "draft" and i.replaces:
        old = next((o for o in f.interviews if o.id == i.replaces), None)
        if old is not None and old.status in ("proposed", "confirmed") and not _held(old, f.now):
            stands = ("They can't make the earlier ones." if _cannot_make(old)
                      else f"The interview on {old.when} still stands." if old.when else "The earlier times still stand.")
            return "you", "send_invitation", f"New times for the {name} haven't been sent. {stands}", "Send new times", i.created_at
    if i.status == "draft":
        if i.invitation is None:
            return "you", "record_time", f"No time is recorded for the {name} yet.", "Record time", i.created_at
        return "you", "send_invitation", f"The {name} invitation hasn't been sent.", "Send invitation", i.created_at
    if i.status == "proposed":
        if i.candidate_note:
            return "you", "new_times", "None of the times you offered work for them.", "Offer times", i.replied_at or i.invitation_at
        if i.last_slot is not None and i.last_slot <= f.now:
            return "you", "new_times", "Every time you offered has passed without an answer.", "Offer times", i.last_slot
        sent = i.invitation_at
        if sent is not None and f.now - sent >= timedelta(days=CANDIDATE_REPLY_DAYS):
            return "you", "no_reply", f"No answer to the {name} invitation yet.", "Follow up", sent
        return "candidate", "choose_time", f"Choosing a time for the {name}.", None, sent
    if not _held(i, f.now):
        return "nobody", "interview_booked", f"{name[:1].upper()}{name[1:]} with {i.interviewer}: {i.when}.", None, i.start
    if not i.feedback_in:
        ended = i.end or i.start or f.now
        them = i.owing or i.interviewer
        if i.asked is None:
            return "you", "feedback_ask", f"{them} {'haven' if ' and ' in (i.owing or '') else 'hasn'}'t been asked for feedback.", "Get feedback", ended
        if i.asked == "failed":
            return "you", "feedback_not_sent", f"The feedback request to {them} didn't send.", "Get feedback", ended
        if f.now >= add_working_days(ended, FEEDBACK_WORKING_DAYS + 1):
            return "you", "feedback_late", f"Still no feedback from {them}.", "Get feedback", ended
        return "interviewer", "feedback_due", f"Waiting for feedback from {them}.", None, ended
    return "nobody", "done", "Feedback is in.", None, f.last_feedback_at


def feedback_owed(f: Facts) -> list[str]:
    """One line for each interview that has happened and has no feedback yet."""
    if f.erased or f.action in ENDED_PHASES or f.action == "hired":
        return []
    return [_interview_step(i, f)[2] for i in _live(f) if _held(i, f.now) and not i.feedback_in]


def became_yours(step: Step) -> datetime | None:
    """When a step started needing the recruiter. Usually when it began; for
    something that went unanswered, when the wait ran out."""
    if step.since is None:
        return None
    if step.kind == "no_reply":
        return step.since + timedelta(days=CANDIDATE_REPLY_DAYS)
    if step.kind == "offer_quiet":
        return step.since + timedelta(days=OFFER_REPLY_DAYS)
    if step.kind == "feedback_late":
        return add_working_days(step.since, FEEDBACK_WORKING_DAYS + 1)
    return step.since


_URGENCY = {"you": 0, "interviewer": 1, "candidate": 2, "nobody": 3}


def turn(step: Step, fallback: datetime) -> tuple[int, bool, datetime]:
    """The order to show steps in: the recruiter's own first, and among those a
    client's answer before everything else; then whoever has waited longest."""
    return _URGENCY.get(step.who, 4), not step.client_replied, step.since or fallback


def in_turn(people: list[tuple[Any, Step, datetime, Any]], strength: dict[Any, tuple] | None = None) -> list[Any]:
    """One order for "Needs you" (D42): the recruiter's own steps first, a client's
    answer before the rest, then people waiting for the same kind of step on the
    same role together, the group that has waited longest first. Inside a group,
    the candidate list's own order (D52): strongest first (`strength`, keyed like
    the ids), then whoever was added first (the fallback time, when the
    application was created), then the id, so the box, the list and Home always
    agree and two equal people never swap places between visits. A step that
    isn't the recruiter's keeps `turn`, then the same last word.

    `people` is (id, step, fallback time, role id); returns the ids in order."""
    strength = strength or {}
    keys = {pid: turn(step, fallback) for pid, step, fallback, _ in people}

    def group(step: Step, role: Any) -> tuple:
        return (str(role), step.kind, step.client_replied) if step.who == "you" else ()

    oldest: dict[tuple, datetime] = {}
    for pid, step, _, role in people:
        g = group(step, role)
        if g:
            oldest[g] = min(oldest.get(g, keys[pid][2]), keys[pid][2])

    def key(item: tuple[Any, Step, datetime, Any]) -> tuple:
        pid, step, added, role = item
        urgency, not_client, since = keys[pid]
        g = group(step, role)
        if not g:
            return (urgency, not_client, since, "", "", (), since, added, str(pid))
        return (urgency, not_client, oldest[g], g[0], g[1], strength.get(pid, (9,)), added, str(pid))

    return [pid for pid, *_ in sorted(people, key=key)]


def _shortened(words: str, most: int = 140) -> str:
    return words if len(words) <= most else words[: most - 1].rstrip() + "…"


def _sentence(words: str) -> str:
    return words if words.endswith("”") else words.rstrip(".") + "."


def client_said(name: str, verdict: str, note: str) -> str:
    """One client's answer in a sentence."""
    said = " ".join((note or "").split())
    if verdict == "question":
        return f"{name} asked: “{_shortened(said)}”"
    return f"{name} said {verdict}" + (f": “{_shortened(said)}”" if said else ".")


def standing_no(f: Facts) -> list[ClientReply]:
    """A client's No that the recruiter hasn't answered with a decision of their own:
    deciding again, arranging an interview after it, or keeping them anyway."""
    return _unanswered(f, "no")


def _unanswered(f: Facts, verdict: str) -> list[ClientReply]:
    went_ahead = [i.created_at for i in _live(f) if i.created_at] + ([f.action_at] if f.action_at else [])
    return [r for r in f.client if r.verdict == verdict and not r.settled and all(at < r.at for at in went_ahead)]


def _uninvited(f: Facts) -> bool:
    """Every interview is an invitation still waiting for approval, so nobody has been invited."""
    return all(i.status == "draft" and i.invitation is not None and i.replaces is None for i in _live(f))


def _before(a: datetime | None, b: datetime | None) -> bool:
    return a is not None and b is not None and a <= b


def next_step(f: Facts) -> Step:
    phase = phase_of(f)
    # Where they are said to stand. A drafted invitation is the recruiter's next
    # step, and not yet an interview the candidate knows about.
    shown = phase
    if phase == "interviewing" and _uninvited(f):
        shown = "shortlisted" if f.action == "advance" else "new"

    def step(who: str, kind: str, label: str, action: str | None = None, since: datetime | None = None) -> Step:
        return Step(shown, PHASES[shown], who, kind, label, action, since)

    if f.erased:
        return step("nobody", "erased", "This person's data was erased.")
    # An email the recruiter believes went out, and didn't, outranks everything.
    if f.message is not None:
        what, since = f.message.what, f.message.at
        if f.message.state == "draft":
            return step("you", "message_draft", f"The {what} is drafted but not sent.", "Review email", since)
        if f.message.state == "unconfirmed":
            return step("you", "message_unconfirmed", f"It isn't known whether the {what} was delivered.", "Check", since)
        if f.message.state == "bounced":
            return step("you", "message_bounced", f"The {what} bounced, so they never got it. Check their email address.",
                        "Check address", since)
        return step("you", "message_failed", f"The {what} was not sent.", "Try again", since)

    if phase == "not_applied":
        if f.invitation == "draft":
            return step("you", "message_draft", "The invitation to apply is drafted but not sent.", "Review email")
        if f.invitation in ("not_sent", "approved_not_sent", "unconfirmed"):
            return step("you", "message_failed", "The invitation to apply may not have been sent.", "Try again")
        if f.invitation in ("sent", "queued", "sending"):
            return step("candidate", "invited", "Invited to apply. Nothing is read until they do.")
        return step("nobody", "not_invited", "Not invited to apply yet.")

    if phase in ENDED_PHASES.values() or phase == "hired" or not f.role_open:
        # A hire ends the search for them too: a booked interview would still
        # send its reminder and hold the interviewer's time.
        if any(i.status in ("proposed", "confirmed") and _still_open(i, f.now) for i in f.interviews):
            label = "Hired. An interview is still booked for them." if phase == "hired" else "An interview is still open for them."
            return step("you", "cancel_interview", label, "Cancel interview", f.action_at)
    asked = f.attention if f.attention is not None and f.attention.kind == "reviewer_question" else None
    if not f.role_open and phase not in ENDED_PHASES.values():
        if asked:  # closing the role did not answer the client
            return step("you", "reviewer_question", _sentence(asked.title or "The client asked a question"), "Reply", asked.at)
        return step("nobody", "role_closed", "Hired." if phase == "hired" else "This role is closed."
                    + (" They haven't been told." if _untold(f) else ""))
    if phase in ENDED_PHASES.values():
        if f.attention is not None and f.attention.kind == "screening_approval":
            return step("you", "screening_approval", "A screening question is still waiting for approval.", "Decline question", f.attention.at)
        if _untold(f):
            return step("nobody", "not_told", "They haven't been told yet.", since=f.action_at)
        return step("nobody", "done", f"{PHASES[phase]}.", since=f.action_at)
    if phase == "hired":
        return step("nobody", "done", "Hired.", since=f.action_at)
    if phase == "offer":
        if f.action == "offer_accepted":
            return step("nobody", "joining", "Accepted the offer. Mark them as hired when they join.", since=f.action_at)
        if f.action_at is not None and f.now - f.action_at >= timedelta(days=OFFER_REPLY_DAYS):
            return step("you", "offer_quiet", "No answer to the offer yet.", "Follow up", f.action_at)
        return step("candidate", "offer_answer", "Considering the offer.", since=f.action_at)

    if phase in ("shortlisted", "interviewing", "deciding") and not asked and (no := standing_no(f)):
        label = " ".join(client_said(r.name, r.verdict, r.note) for r in no)
        return Step(shown, PHASES[shown], "you", "client_no", label, "Decide", max(r.at for r in no), client_replied=True)
    if phase == "shortlisted" and f.attention is not None and f.attention.kind == "screening_approval" and not f.interviews:
        # D57: once the recruiter has shortlisted someone, the interview is the
        # next step; the question the Twin drafted earlier is still named, and
        # still waits on the Screening tab to be sent or declined.
        return step("you", "schedule", "Shortlisted. No interview arranged yet. My screening question for them is still unsent.",
                    "Schedule interview", f.action_at)
    if phase == "on_hold" and f.attention is not None and f.attention.kind == "screening_approval" and _before(f.attention.at, f.action_at):
        # They put this person on hold knowing about the question: it waits with them.
        return step("nobody", "on_hold", "On hold. My screening question for them is still unsent.", since=f.action_at)
    if f.action is None and f.kept_entry and not asked and not f.reading and not f.awaiting_answer and not f.interviews:
        # The recruiter chose their other entry. Asking this one a question, or
        # whether to shortlist it, would treat one person as two.
        return step("you", "possible_duplicate",
                    f"Probably the same person as another entry here, who is {STANDING[f.kept_entry]}. Check, then close this one.",
                    "Check", f.read_at or f.created_at)
    if f.attention is not None and not (f.attention.kind == "interview_times" and _new_times_drafted(f)):
        label, action = ATTENTION_LABELS.get(
            f.attention.kind, (_sentence(f.attention.title or "Needs your decision"), "Reply" if asked else "Open"))
        if f.attention.kind == "unreadable_resume" and f.attention.held:
            label = f.attention.held
        return Step(shown, PHASES[shown], "you", f.attention.kind, label, action, f.attention.at,
                    client_replied=asked is not None or f.attention.kind == "interview_times")
    if phase == "on_hold":
        return step("nobody", "on_hold", "On hold.", since=f.action_at)
    if phase == "deciding":
        return step("you", "decide_after_interviews", "Interview feedback is in. Make an offer, arrange another interview, or decide.",
                    "Decide", f.last_feedback_at)
    if phase == "interviewing":
        steps = [_interview_step(i, f) for i in _live(f) if not (_held(i, f.now) and i.feedback_in)]
        first = min(steps, key=lambda s: _URGENCY[s[0]])
        if first[0] != "you" and (yes := _unanswered(f, "yes")):
            # The client answered after the interview was arranged ("make the offer"):
            # the recruiter decides whether the interview is still needed.
            said = " ".join(client_said(r.name, r.verdict, r.note) for r in yes)
            return Step(shown, PHASES[shown], "you", "client_yes", f"{said} {first[2]}", "Decide", max(r.at for r in yes), client_replied=True)
        answered = first[1] in ("new_times", "send_invitation") and (_new_times_drafted(f) or any(_cannot_make(i) for i in _live(f)))
        return Step(shown, PHASES[shown], *first, client_replied=answered)
    if phase == "shortlisted" and (yes := [r for r in f.client if r.verdict == "yes"]):
        said = " ".join(client_said(r.name, r.verdict, r.note) for r in yes)
        return Step(shown, PHASES[shown], "you", "schedule", f"{said} No interview arranged yet.", "Schedule interview",
                    max(r.at for r in yes), client_replied=True)
    if phase == "shortlisted":
        return step("you", "schedule", "Shortlisted. No interview arranged yet.", "Schedule interview", f.action_at)

    # New: the Twin's read, then the recruiter's decision. Someone added from a
    # spreadsheet or a profile has no resume: what was read is their profile.
    read = "resume" if f.has_resume else "profile"
    if f.reading:
        return step("twin", "reading", f"I'm reading their {read}.", since=f.created_at)
    if f.awaiting_answer:
        return step("candidate", "answer_question", "Answering a screening question.", since=f.read_at)
    if f.read_failed:
        return step("you", "read_failed", "I couldn't read their resume.", "Open", f.created_at)
    if f.twin_lane == "1":
        if f.earlier_list:
            return step("you", "decide", "Met every must-have on your earlier list. Read them again, or decide.", "Decide", f.read_at)
        if f.after_interview:
            return step("you", "decide", "Meets every must-have, read again after the interview. Shortlist?", "Decide", f.read_at)
        if f.after_answer:
            return step("you", "decide", "Meets every must-have, with their answer to my question. Shortlist?", "Decide", f.read_at)
        return step("you", "decide", "Meets every must-have. Shortlist?", "Decide", f.read_at)
    if f.twin_lane == "3":
        return step("nobody", "confirm_no", "I don't see a match on the evidence. The decision is yours.", since=f.read_at)
    if f.twin_lane in ("2", "4", "5"):
        if f.after_interview:
            return step("you", "decide", f"The {read} and the interview leave something open. Your call.", "Decide", f.read_at)
        if f.after_answer:
            return step("you", "decide", f"The {read} and their answer leave something open. Your call.", "Decide", f.read_at)
        return step("you", "decide", f"The {read} leaves something open. Your call.", "Decide", f.read_at)
    if not f.has_resume:
        return step("you", "add_resume", "There is nothing to read yet.", "Add resume", f.created_at)
    return step("twin", "reading", "I'm reading their resume.", since=f.created_at)


# Nobody has finally decided: when the role closes, these people are owed an answer.
UNDECIDED = (None, "advance", "hold")

LOOSE_END_LABELS = {
    "undecided": ("person has no final decision", "people have no final decision"),
    "not_told": ("person marked not progressing hasn't been told", "people marked not progressing haven't been told"),
    "interview_open": ("interview is still open", "interviews are still open"),
    "client_question": ("question from the client has no reply", "questions from the client have no reply"),
    "offer_open": ("offer has no answer", "offers have no answer"),
    "question_open": ("screening question is still open", "screening questions are still open"),
    "message_open": ("email is drafted or didn't send", "emails are drafted or didn't send"),
}


def _untold(f: Facts) -> bool:
    """Their process is over and they haven't heard: rejected, or the role closed around them."""
    return f.has_email and not f.told and not f.told_elsewhere and (f.action == "reject" or (not f.role_open and f.applied and f.action in UNDECIDED))


def loose_ends(f: Facts) -> list[str]:
    """What closing the role would leave hanging for this person. Someone who
    was only found or invited, and never applied, is owed nothing."""
    ends: list[str] = []
    if f.erased:
        return ends
    if not f.applied:
        return ["message_open"] if f.message is not None else ends
    if f.action in UNDECIDED and f.kept_entry not in PAST_DECIDING:
        ends.append("undecided")
    if f.action == "offer_made":
        ends.append("offer_open")
    if _untold(f):
        ends.append("not_told")
    if f.attention is not None and f.attention.kind == "reviewer_question":
        ends.append("client_question")
    if any(i.status in ("proposed", "confirmed") and _still_open(i, f.now) for i in f.interviews):
        ends.append("interview_open")
    if f.awaiting_answer or (f.attention is not None and f.attention.kind == "screening_approval"):
        ends.append("question_open")
    if f.message is not None:
        ends.append("message_open")
    return ends


# ---------------------------------------------------------------- loading


ACTION_LABELS = {
    "advance": "Shortlisted", "hold": "On hold", "reject": "Not progressing", "offer_made": "Offer made",
    "offer_accepted": "Offer accepted", "offer_declined": "Offer declined", "withdrew": "Withdrew", "hired": "Hired",
}
_NEEDS_A_PERSON = ("not_sent", "approved_not_sent", "unconfirmed", "bounced")
_OPEN_JOB = ("queued", "running", "retry_wait")


@dataclass(frozen=True)
class Standing:
    """One application as every screen should show it."""

    facts: Facts
    step: Step
    twin_lane: str | None
    twin_judgment: str | None
    recruiter_decision: dict[str, Any] | None

    def as_fields(self) -> dict[str, Any]:
        return {
            "next_step": self.step.as_dict(), "twin_lane": self.twin_lane, "twin_judgment": self.twin_judgment,
            "recruiter_decision": self.recruiter_decision,
        }


def _aware(v: datetime | None) -> datetime | None:
    return v if v is None or v.tzinfo else v.replace(tzinfo=UTC)


def _asked(interview, email: str, requests: list[Any], now: datetime) -> str | None:
    """Whether this interviewer has been, or is about to be, asked for feedback.
    A link sent to prepare with (asked_at is null) asks for nothing yet."""
    mine = [r for r in requests if r.asked_at is not None and _aware(r.expires_at) > now and r.reviewer_email == email
            and (r.interview_id == interview.id or r.interview_id is None)]
    if mine:
        return "failed" if all(r.email_state == "failed" for r in mine) else "sent"
    start = _aware(interview.confirmed_start)
    if interview.auto_feedback_request and email and start:
        # The sweep runs every few minutes; an hour without a request means none is coming.
        if now < start + timedelta(minutes=interview.duration_minutes, hours=1):
            return "will_send"
    return None


def _feedback_state(interview, people: list[Any], feedback: list[Any], requests: list[Any], now: datetime) -> tuple[list[str], str | None]:
    """(names of those who still owe feedback, how asking them stands: the worst case)."""
    start = _aware(interview.confirmed_start)
    # Feedback written without naming the interview counts for one that had started by then.
    given = [x for x in feedback if x.interview_id == interview.id
             or (x.interview_id is None and start and _aware(x.submitted_at or x.created_at) >= start)]
    if len(people) == 1:
        owing = [] if given else people
    else:
        owing = [p for p in people if not any(p.wrote(x) for x in given)]
    # Someone else asked on the interviewer's behalf still counts as asked.
    states = [_asked(interview, p.address, requests, now) for p in owing]
    if len(people) == 1 and states == [None] and (others := [r for r in requests if r.interview_id == interview.id and r.asked_at]):
        states = [_asked(interview, others[-1].reviewer_email, requests, now)]
    worst = next((x for x in (None, "failed", "will_send", "sent") if x in states), "sent")
    return [p.name for p in owing], worst


async def load_standings(repo, apps: list[Any], *, now: datetime | None = None) -> dict[UUID, Standing]:
    """Facts and next step for these applications, in a fixed number of queries."""
    from recruiter_ai.domain import candidate_messages as cm
    from recruiter_ai.domain.duplicates import other_entries
    from recruiter_ai.domain.interview_people import join_names, panels, people_on
    from recruiter_ai.domain.interviews import format_slot, slot_starts
    from recruiter_ai.domain.models.attention import AttentionItem
    from recruiter_ai.domain.models.candidate import Candidate, CandidateProcessingJob
    from recruiter_ai.domain.models.evidence import Decision, ResumeArtifact
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication
    from recruiter_ai.domain.models.journey import (
        CandidateMessage,
        Interview,
        InterviewFeedback,
        InterviewFeedbackRequest,
        RoleReviewLink,
        RoleReviewResponse,
    )
    from recruiter_ai.domain.models.twin_run import TwinRun
    from recruiter_ai.domain.models.user import User
    from recruiter_ai.domain.recruiter_decisions import actor_of, standing_action

    now = now or datetime.now(UTC)
    if not apps:
        return {}
    session, org = repo.session, repo.organization_id
    ids = [a.id for a in apps]

    async def rows(stmt) -> list[Any]:
        return list((await session.execute(stmt)).all())

    async def grouped(model, *conditions) -> dict[UUID, list[Any]]:
        out: dict[UUID, list[Any]] = {}
        stmt = select(model).where(model.organization_id == org, model.application_id.in_(ids), *conditions)
        for r in (await session.execute(stmt.order_by(model.created_at))).scalars():
            out.setdefault(r.application_id, []).append(r)
        return out

    goals = {g: (status, version) for g, status, version in await rows(
        select(HiringGoal.id, HiringGoal.status, HiringGoal.requirements_version).where(
            HiringGoal.organization_id == org, HiringGoal.id.in_({a.hiring_goal_id for a in apps})))}
    open_goals = {g for g, (status, _) in goals.items() if status not in ("closed", "achieved")}
    people = {
        cid: (email, cleared) for cid, email, cleared in await rows(
            select(Candidate.id, Candidate.email, Candidate.pii_cleared_at).where(
                Candidate.organization_id == org, Candidate.id.in_({a.candidate_id for a in apps})))
    }
    twin = {
        d.application_id: d for d in (await session.execute(
            select(Decision).where(Decision.organization_id == org, Decision.application_id.in_(ids), Decision.created_by == "twin")
            .order_by(Decision.application_id, Decision.created_at.desc()).distinct(Decision.application_id))).scalars()
    }
    # Which version of the requirements each read was made against, where the run recorded it.
    read_against = {
        run_id: int(version) for run_id, version in await rows(
            select(TwinRun.id, TwinRun.context_snapshot["requirements_version"].astext)
            .where(TwinRun.organization_id == org, TwinRun.id.in_([d.twin_run_id for d in twin.values() if d.twin_run_id])))
        if version
    }
    current = {
        d.id: d for d in (await session.execute(
            select(Decision).where(Decision.organization_id == org, Decision.id.in_(
                [a.current_decision_id for a in apps if a.current_decision_id])))).scalars()
    }
    actors = {UUID(a) for d in current.values() if (a := actor_of(d))}
    names = {u: (n or e) for u, n, e in await rows(select(User.id, User.name, User.email).where(User.id.in_(actors)))}
    jobs: dict[UUID, str] = {
        app_id: str(status) for app_id, status in await rows(
            select(CandidateProcessingJob.application_id, CandidateProcessingJob.status)
            .where(CandidateProcessingJob.organization_id == org, CandidateProcessingJob.application_id.in_(ids))
            .order_by(CandidateProcessingJob.application_id, CandidateProcessingJob.created_at.desc())
            .distinct(CandidateProcessingJob.application_id))
    }
    with_resume = {a for (a,) in await rows(
        select(ResumeArtifact.application_id).where(ResumeArtifact.organization_id == org, ResumeArtifact.application_id.in_(ids)).distinct())}
    attention = await grouped(AttentionItem, AttentionItem.status == "open")
    messages = await grouped(CandidateMessage, CandidateMessage.status != "cancelled")
    interviews = await grouped(Interview)
    boards = await panels(session, [i.id for group in interviews.values() for i in group])
    feedback = await grouped(InterviewFeedback, InterviewFeedback.status == "submitted")
    asks = await grouped(InterviewFeedbackRequest, InterviewFeedbackRequest.status == "open")
    said: dict[UUID, dict[str, ClientReply]] = {}  # the latest from each client, whichever link they used
    for r, name, email in await rows(
        select(RoleReviewResponse, RoleReviewLink.reviewer_name, RoleReviewLink.reviewer_email)
        .join(RoleReviewLink, RoleReviewLink.id == RoleReviewResponse.link_id)
        .where(RoleReviewResponse.organization_id == org, RoleReviewResponse.application_id.in_(ids))
        .order_by(RoleReviewResponse.updated_at)):
        said.setdefault(r.application_id, {})[email] = ClientReply(
            name, r.verdict, r.note, _aware(r.updated_at) or r.updated_at,
            # Writing back answers a Yes. A No still needs a decision.
            r.settled_at is not None or (r.verdict == "yes" and r.replied_at is not None and r.reply_state != "failed"))
    questions: dict[UUID, Any] = {}
    for app_id, comm in await rows(
        select(Investigation.application_id, InvestigationCommunication)
        .join(InvestigationCommunication, InvestigationCommunication.investigation_id == Investigation.id)
        .where(Investigation.organization_id == org, Investigation.application_id.in_(ids), Investigation.status == "waiting")
        .order_by(InvestigationCommunication.created_at)):
        questions[app_id] = comm

    answered: dict[UUID, datetime] = {
        app_id: at for app_id, at in await rows(
            select(Investigation.application_id, func.max(Investigation.completed_at))
            .where(Investigation.organization_id == org, Investigation.application_id.in_(ids), Investigation.status == "completed")
            .group_by(Investigation.application_id)) if at}

    twins = await other_entries(session, org, apps)
    out: dict[UUID, Standing] = {}
    for a in apps:
        email, cleared = people.get(a.candidate_id, (None, None))
        standing = current.get(a.current_decision_id) if a.current_decision_id else None
        action = standing_action(standing)
        view = twin.get(a.id)
        fb = feedback.get(a.id, [])
        mine = messages.get(a.id, [])
        action_at = _aware(standing.created_at) if action and standing else None

        by_interview = {m.interview_id: m for m in mine if m.kind == "interview_invitation"}
        loose = [_aware(x.submitted_at or x.created_at) for x in fb if not x.interview_id]
        ivs: list[InterviewFacts] = []
        for i in interviews.get(a.id, []):
            start = _aware(i.confirmed_start)
            starts = slot_starts(i)
            invite = by_interview.get(i.id)
            people_here = people_on(i, boards[i.id])
            owing, asked = _feedback_state(i, people_here, fb, asks.get(a.id, []), now)
            ivs.append(InterviewFacts(
                id=str(i.id), status=i.status, interview_type=i.interview_type,
                interviewer=join_names([p.name for p in people_here]),
                interviewer_email=i.interviewer_email, start=start,
                end=start + timedelta(minutes=i.duration_minutes) if start else None,
                when=format_slot(start, i.timezone) if start else None, last_slot=max(starts) if starts else None,
                candidate_note=i.candidate_note, invitation=cm.delivery_state(invite, now) if invite else None,
                invitation_at=_aware((invite.sent_at or invite.approved_at) if invite else None), created_at=_aware(i.created_at),
                feedback_in=not owing, asked=asked, owing=join_names(owing) if owing else None,
                confirmed_at=_aware(i.confirmed_at), replaces=str(i.previous_interview_id) if i.previous_interview_id else None,
                replied_at=_aware(i.updated_at) if i.candidate_note else None,
            ))

        waiting_msg = None
        for m in mine:
            state = cm.delivery_state(m, now)
            if m.kind == "apply_invitation" or (state == "draft" and m.kind in ("interview_invitation", *cm.FOLLOWUPS)):
                continue  # shown by the invitation and interview steps; an unapproved extra is no task
            if state == "draft" or state in _NEEDS_A_PERSON:
                found = MessageFacts(cm.KIND_WORDS.get(m.kind, "email"), state, _aware(m.updated_at))
                # A failed send matters more than a draft.
                if waiting_msg is None or waiting_msg.state == "draft":
                    waiting_msg = found
        comm = questions.get(a.id)
        if comm is not None and waiting_msg is None:
            since = _aware(comm.approved_at or comm.created_at)
            stale = since is not None and now - since > cm.IN_FLIGHT_WINDOW
            if comm.status == "failed" and is_bounced(comm.error_detail):
                waiting_msg = MessageFacts("screening question", "bounced", since)
            elif comm.status == "failed" or (comm.status == "approved" and stale):
                waiting_msg = MessageFacts("screening question", "not_sent", since)
            elif comm.status == "sending" and stale:
                waiting_msg = MessageFacts("screening question", "unconfirmed", since)

        item = max(attention.get(a.id, []), default=None,
                   key=lambda x: (bool((x.context or {}).get("kind")), x.created_at, str(x.id)))
        apply_invite = next((m for m in reversed(mine) if m.kind == "apply_invitation"), None)
        applied = a.stage != "sourced"
        facts = Facts(
            now=now, created_at=_aware(a.created_at), role_open=a.hiring_goal_id in open_goals, applied=applied,
            invitation=None if applied else (cm.delivery_state(apply_invite, now) if apply_invite else "not_invited"),
            action=action, action_at=action_at, twin_lane=view.lane if view else None,
            read_at=_aware(view.created_at) if view else None,
            after_interview=bool(view and view.supersedes_decision_id),
            earlier_list=bool(view and a.hiring_goal_id in goals and read_against.get(
                view.twin_run_id, goals[a.hiring_goal_id][1]) != goals[a.hiring_goal_id][1]),
            after_answer=bool(view and a.id in answered and answered[a.id] <= view.created_at), reading=jobs.get(a.id) in _OPEN_JOB,
            read_failed=jobs.get(a.id) == "failed", has_resume=a.id in with_resume,
            awaiting_answer=comm is not None and comm.status in ("sent", "sending", "approved"),
            attention=Attention(
                str((item.context or {}).get("kind") or item.reason), str((item.context or {}).get("title") or item.reason),
                _aware(item.created_at), (item.context or {}).get("held")) if item else None,
            message=waiting_msg, interviews=ivs, loose_feedback=len(loose),
            last_feedback_at=max((_aware(x.submitted_at or x.created_at) for x in fb), default=None),
            has_email=bool((email or "").strip()),
            told=any(cm.may_reach_candidate(m) and (m.kind in ("rejection", "role_closed") or (
                m.kind == "general" and action_at is not None and _aware(m.created_at) >= action_at)) for m in mine),
            told_elsewhere=any(e.going_on or e.first for e in twins.get(a.id, [])),
            kept_entry=max((e.action for e in twins.get(a.id, []) if e.action in KEPT), key=KEPT.index, default=None),
            erased=cleared is not None, client=tuple(said.get(a.id, {}).values()),
        )
        by = actor_of(standing) if standing else None
        out[a.id] = Standing(
            facts=facts, step=next_step(facts), twin_lane=view.lane if view else None,
            twin_judgment=view.decision_type if view else None,
            recruiter_decision={
                "action": action, "label": ACTION_LABELS[action], "reason": standing.reason, "at": action_at.isoformat(),
                "by": names.get(UUID(by)) if by else None,
            } if action and standing and action_at else None,
        )
    return out
