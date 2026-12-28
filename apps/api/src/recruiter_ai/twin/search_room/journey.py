"""The Twin's answers about the hiring journey after shortlisting (D26).

Deterministic: questions are recognised by pattern and answered from the
record (decisions, messages, interviews, submitted feedback). No model writes
these answers, so nothing is attributed to an interviewer who did not say it,
and every line says whose it is: resume evidence, an interviewer, a compilation
by Recruiter AI, or the recruiter's own decision.

The Twin never sends, schedules or decides here. Requests to do so get the
contact note (routing.CONTACT_NOTE), which points to the approval flow.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.domain import candidate_messages as cm
from recruiter_ai.domain import compensation
from recruiter_ai.domain.interview_feedback import RATING_LABELS, RECOMMENDATION_LABELS, consolidate
from recruiter_ai.domain.interview_people import join_names, panels, people_on
from recruiter_ai.domain.interviews import format_slot
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication
from recruiter_ai.domain.models.journey import (
    CandidateMessage,
    Interview,
    InterviewBrief,
    InterviewFeedback,
    InterviewNote,
    RoleReviewLink,
    RoleReviewResponse,
)
from recruiter_ai.domain.next_step import Standing, client_said, feedback_owed, in_turn, load_standings
from recruiter_ai.twin.search_room.needs_you import strengths
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.domain.role_editing import current_with_aliases, resume_states
from recruiter_ai.intelligence.interview_brief import text_hash
from recruiter_ai.intelligence.judgment_contracts import CLAIMED
from recruiter_ai.twin.search_room import ranking, routing
from recruiter_ai.twin.search_room.blocks import TextBlock

_MONEY_WORDS = r"(?:c\.?ctc|e\.?ctc|ctc|salary|salaries|compensation|(?:current|expected) pay|notice periods?|lpa|lakhs?|lacs?)"
_CLIENT = r"(?:clients?|hiring managers?)"
_DOUBT = r"(?:genuine|authentic|fake\w*|fabricat\w*|legit\w*|exaggerat\w*|inflated|truthful|lying|made up)"
_PAPER = r"(?:resume|résumé|cv|profile|claims?|experience|background)"  # vocab: input words
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # Simulation, problem 4: who goes to the client, what the client said, and whether to believe a resume.
    ("send", re.compile(
        rf"\b(?:send|share|submit|present|forward|put(?:ting)? forward|propose)\b[^?]*\b(?:to|with)\b[^?]*\b{_CLIENT}\b", re.I)),
    ("client", re.compile(
        rf"\b(?:the|our|my) {_CLIENT}(?:['’]s)?(?: \w+){{0,3}}? (?:say|says|said|think|thinks|thought|repl(?:y|ied|ies)|answer(?:ed|s)?|respon(?:d|ded|se)|"
        rf"feedback|approved?|rejected|decided?|want(?:s|ed)?|like[ds]?|heard)\b(?![^?]*\binterview)|"
        rf"\b(?:feedback|repl(?:y|ies)|answers?|response|heard|word)\b[^?]*\bfrom (?:the |my |our )?{_CLIENT}\b(?![^?]*\binterview)", re.I)),
    ("genuine", re.compile(
        rf"\b{_PAPER}\b[^?]*\b(?:{_DOUBT}|real(?!-| time)|true|honest)\b|"
        rf"\b(?:is|are|does|do)\b(?: \S+){{1,4}} (?:{_DOUBT}|honest)\b(?:\W*$| about\b)", re.I)),
    # Pay and notice period, as stated on the resume, in an import or by the recruiter.
    ("pay", re.compile(
        rf"\b{_MONEY_WORDS}\b(?! (?:experience|system|module|software|processing|survey))|\bimmediate(?:ly)? (?:joiners?|available)\b|"
        r"\bserving (?:\w+ )?notice\b|\b(?:can|could|will|who)\b[^?]*\bjoin\b[^?]*\b(?:\d+ ?(?:days?|weeks?|months?)|immediately|soonest|earliest)\b|"
        r"\b(?:how soon|when|how quickly)\b[^?]*\bjoin\b|"
        r"\b(?:within|in|under|over|above|outside|exceeds?|fits?|meets?|match(?:es)?)\b[^?]*\bbudget\b|\bbudget of\b", re.I)),
    ("next", re.compile(
        r"\bwhat (?:should|do|must|can) (?:i|we) (?:do|focus on|work on|tackle)(?: (?:next|now|first|today|here))?\s*\??$|"
        r"\bwhat(?:'s|s| is) (?:next|pending|left|outstanding|waiting|blocking)\b(?! (?:interview|for (?:her|him|them)))|"
        r"\b(?:my )?next (?:steps?|actions?)\b|\bto[- ]?do(?: list)?\b|\bwhere (?:should|do) (?:i|we) start\b|"
        r"\bwhat(?:'s|s| is)? (?:needs?|waiting (?:for|on)) (?:me|my (?:attention|input|decision))\b|\bneeds? my attention\b", re.I)),
    ("conflicts", re.compile(r"\b(conflict\w*|disagree\w*|split (?:decision|opinion)s?)\b", re.I)),
    ("versus_requirements", re.compile(
        r"\bfeedback\b.*\b(against|versus|vs\.?|compared? (?:to|with)|requirements?|criteria)\b|"
        r"\bcompare\b.*\b(interview )?feedback\b", re.I)),
    ("feedback_summary", re.compile(r"\b(interview(?:er)? feedback|feedback from|summari[sz]e (?:the )?feedback|"
                                    r"what did (?:the )?interviewers? (?:say|think))\b", re.I)),
    ("awaiting_confirmation", re.compile(r"\b(waiting (?:for|on) (?:an? )?(?:interview )?confirm\w*|awaiting confirm\w*|"
                                         r"not (?:yet )?confirmed|unconfirmed interviews?|pending interviews?)\b", re.I)),
    ("not_contacted", re.compile(r"\b(not (?:yet )?(?:been )?(?:contacted|emailed)|ha(?:ven|sn)['’]?t (?:yet )?(?:been )?(?:contacted|emailed)|uncontacted|"
                                 r"not heard from us|no one has contacted)\b", re.I)),
    # F-21: answered by the same rule as Home (domain/next_step.py).
    ("waiting_feedback", re.compile(
        r"\bwait\w*\b[^?]*\bfeedback\b|\bfeedback\b[^?]*\b(?:missing|outstanding|due|late|overdue|pending)\b|"
        r"\b(?:missing|outstanding|overdue|pending|owes?|owed)\b[^?]*\bfeedback\b|"
        r"\b(?:haven'?t|hasn'?t|not|yet to)\b[^?]*\b(?:give\w*|gave|submit\w*|send|sent|left|leave)\b[^?]*\bfeedback\b", re.I)),
    ("ready", re.compile(r"\bready (?:for|to)\b.*\b(next|decision|decide|offer|hiring decision)\b", re.I)),
    ("upcoming", re.compile(
        r"\b(upcoming|scheduled|next|booked) interviews?\b|"
        r"\binterviews?\b[^?]*\b(?:coming up|upcoming|scheduled|booked|lined up|this week|next week|today|tomorrow)\b|"
        r"\bwhen(?:['’]?s| is| are)\b[^?]*\binterviews?\b(?! feedback)", re.I)),
    ("rejections", re.compile(r"\brejection emails?\b|\bnot (?:been )?(?:told|notified)\b", re.I)),
]
# F-21: the same rule as Home and the role page.
_PATTERNS.append(("next", re.compile(
    r"\bwhat (?:should|do|must|can) (?:i|we) (?:need to )?(?:do|work on|focus on|tackle)\b(?! (?:to|in order to|if|when)\b)|"
    r"^\W*(?:so )?what(?:['’]?s| is| are)(?: my| the| our)? next(?: steps?)?(?: (?:for|with|on)\b[^?]*)?\W*$|"
    r"\b(?:what|who|anything|anyone|which (?:candidates?|people))\b[^?]*\bneeds? (?:me|us|(?:my|our)(?! review)|a decision|an answer|attention)\b|"
    r"\bwho(?:['’]s| is) waiting (?:on|for) (?:me|us)\b", re.I)))
_PATTERNS.append(("waiting", re.compile(
    r"\bwho(?:m)? (?:are|am) (?:we|i) (?:still )?waiting (?:on|for)\b|\bwhat (?:am i|are we) (?:still )?waiting (?:on|for)\b", re.I)))
# F-01: what was said in an interview. Interviewers' written feedback answers it,
# and checked quotes from a transcript the recruiter asked us to read (B-10).
_PATTERNS.append(("interview_record", re.compile(
    r"\bwhat did (?:\w+ ){1,3}(?:say|think|write) (?:about|of)\b|"
    r"\b(?:transcripts?|interview notes?|recording)\b|"
    r"\b(?:in|during|at|from|on|after|according to|per|based on)\s+(?:[\w'’-]+\s+){0,4}?(?:interviews?|screening call)\b|"
    r"\b(?:tell|told|said to|say to|asked)\b.*\binterviewers?\b|"
    r"\binterviewers?\b.*\b(?:say|said|think|thought|mention\w*|note[ds]?|wrote|write|learn\w*|hear\w*)\b|"
    r"\bhow (?:did|was|were)\b.*\binterviews?\b|"
    r"\binterviews?\b.*\b(?:go|went|show(?:ed)?|reveal\w*|cover(?:ed)?|discuss\w*|say|said)\b", re.I)))
# Planning an interview is not a question about one that happened.
_PLANNING = re.compile(
    r"\b(?:should (?:i|we|they)|(?:can|could) (?:i|we) ask|to ask|interview questions?|prepare|suggest\w*|"
    r"worth interviewing|to interview)\b", re.I)
_TOPIC_STOPWORDS = frozenset(
    "a about according after all an and any are as ask asked at based be been by call came can could cover covered "
    "describe did discuss discussed do does during explain for from give go had has have hear her herself him himself "
    "his how i in interview interviewer interviewers interviews is it know learn learned me mention mentioned my note "
    "noted notes of on or our own per recording reveal revealed run ran said say says screening she he should show "
    "showed summarise summarize summary technical tell that the their them themselves then there they think this "
    "thought to told transcript transcripts up us use used using was we went were what when where whether which who "
    "why will with would write wrote you your final first second round hiring manager culture".split())
# Whoever is said to have spoken is not the subject: "what did Asha say about Kunal?".
_SPEAKER = re.compile(r"\bwhat did (?:\w+ ){1,3}(?=(?:say|think|write) (?:about|of)\b)", re.I)
_ACT = re.compile(r"\b(schedule|book|set up|arrange|send|invite)\b", re.I)
# What the role allows ("what notice period can we accept?") is not something any candidate's record holds.
_ROLE_TERMS = re.compile(
    r"\b(?:can|could|should|do|will|would) (?:we|i|they|the client)\b[^?]*\b(?:accept|allow|afford|offer|go up to|stretch)\b|"
    r"\b(?:we|i|they|the client)(?: can| could| should| will| would|['’]ll)? (?:accept|allow|afford|offer|stretch)\b", re.I)
# "What's the salary range for this role?" is about the job, unless it speaks of people.
_THE_JOB_PAYS = re.compile(rf"\b{_MONEY_WORDS}\b[^?]*\b(?:this|the|is) (?:role|job|position)\b|\b(?:this|the|is) (?:role|job|position) (?:pays?|ka|ki|ke|offers?)\b", re.I)
_OF_PEOPLE = re.compile(
    r"\b(?:who|whose|which|everyone|every ?body|any ?one|people|persons?|candidates?|applicants?|shortlist\w*|finalists?|them|their|his|her|he|she|they|"
    r"expect\w*|current\w*|salaries|notice periods|\d+)\b", re.I)

SOURCE_NOTE = "Compiled by Recruiter AI from submitted feedback; not written by an interviewer."


@dataclass(frozen=True)
class JourneyQuestion:
    kind: str
    # Content words of the question, for finding the matching lines in what an
    # interviewer wrote (interview_record only).
    topic: tuple[str, ...] = ()
    # The words as asked, for answers that quote them; not part of what was asked for.
    asked: str = field(default="", compare=False)


def match(query: str) -> JourneyQuestion | None:
    q = query or ""
    if _ACT.search(q) and not routing.is_question(q):
        return None  # a request to act, not a question: the engine's contact note answers it
    for kind, rx in _PATTERNS:
        if rx.search(q):
            if kind == "pay" and (_ROLE_TERMS.search(q) or (_THE_JOB_PAYS.search(q) and not _OF_PEOPLE.search(q))):
                continue
            if kind != "interview_record":
                return JourneyQuestion(kind, asked=q)
            if _PLANNING.search(q):
                return None
            words = re.findall(r"[A-Za-z][\w+#.-]*[\w+#]|[A-Za-z]", re.sub(r"['’]s\b", "", _SPEAKER.sub("", q)))
            return JourneyQuestion(kind, tuple(w for w in dict.fromkeys(words) if w.lower() not in _TOPIC_STOPWORDS), asked=q)
    return None


def _name(c: Candidate | None) -> str:
    return (c.name if c and c.name else "Unnamed candidate")


async def _pool(repo: TenantRepository, goal_id: UUID):
    rows = (
        await repo.session.execute(
            repo.scoped(
                select(CandidateApplication, Candidate)
                .join(Candidate, Candidate.id == CandidateApplication.candidate_id)
                .where(CandidateApplication.hiring_goal_id == goal_id),
                CandidateApplication.organization_id,
            )
        )
    ).all()
    return [(a, c) for a, c in rows]


async def _decisions(repo, apps) -> dict[UUID, Decision]:
    ids = [a.current_decision_id for a in apps if a.current_decision_id]
    if not ids:
        return {}
    rows = (await repo.session.execute(repo.scoped(select(Decision).where(Decision.id.in_(ids)), Decision.organization_id))).scalars()
    by_id = {d.id: d for d in rows}
    return {a.id: by_id[a.current_decision_id] for a in apps if a.current_decision_id in by_id}


async def _by_app(repo, model, app_ids, *conds):
    if not app_ids:
        return {}
    out: dict[UUID, list] = {}
    rows = (
        await repo.session.execute(
            repo.scoped(select(model).where(model.application_id.in_(app_ids), *conds).order_by(model.created_at),
                        model.organization_id)
        )
    ).scalars()
    for r in rows:
        out.setdefault(r.application_id, []).append(r)
    return out


def _lines(title: str, lines: list[str], empty: str) -> list[TextBlock]:
    if not lines:
        return [TextBlock(content=empty)]
    return [TextBlock(content=title + "\n" + "\n".join(f"• {line}" for line in lines))]


def _mentions(text: str, topic: list[str]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(t)}(?!\w)", text or "", re.I) for t in topic)


async def _briefs(repo, notes: dict[UUID, list[InterviewNote]]) -> dict[UUID, InterviewBrief]:
    """Finished briefs by note, only where the transcript is still the one that was read."""
    every = {n.id: n for files in notes.values() for n in files}
    if not every:
        return {}
    rows = (await repo.session.execute(repo.scoped(
        select(InterviewBrief).where(InterviewBrief.note_id.in_(list(every)), InterviewBrief.status == "ready"),
        InterviewBrief.organization_id))).scalars()
    return {b.note_id: b for b in rows if b.content.get("text_hash") == text_hash(every[b.note_id].body)}


_STANCE = {"shows": "said they have done this", "denies": "said they have not", "mentioned": "mentioned it"}


def _quoted(brief: InterviewBrief, title: str, topic: list[str]) -> list[str]:
    """The candidate's own words from one transcript, each checked when the brief was made."""
    rows = [(r["name"], _STANCE[q["stance"]], q) for r in brief.content.get("requirements", []) for q in r["said"]]
    rows += [(t["topic"], "also came up", t) for t in brief.content.get("also_discussed", [])]
    hits = [f"• {name} ({how}): “{q['quote']}”" for name, how, q in rows
            if not topic or _mentions(f"{name} {q['quote']} {q.get('asked') or ''}", topic)]
    if hits:
        return [f"In their own words, from the transcript “{title}”:", *hits]
    about = f" about {' or '.join(topic)}" if topic else ""
    return [f"I read the transcript “{title}” against this role's requirements and have nothing I can quote{about}. "
            "Open it under Interviews to check."]


async def _interview_record(repo, pool, interviews, feedback, question: JourneyQuestion, now) -> list[TextBlock]:
    """What interviewers wrote and what a read transcript quotes, and nothing else."""
    notes = await _by_app(repo, InterviewNote, [a.id for a, _ in pool])
    briefs = await _briefs(repo, notes)
    blocks: list[TextBlock] = []
    for a, c in pool:
        name = _name(c)
        own = {w.lower() for w in re.findall(r"\w+", name)}
        topic = [t for t in question.topic if t.lower() not in own]
        fb, files = feedback.get(a.id, []), notes.get(a.id, [])
        held = [i for i in interviews.get(a.id, []) if i.status in ("confirmed", "completed")]
        to_come = [i for i in held if i.status == "confirmed" and i.confirmed_start and i.confirmed_start > now]
        if len(pool) > 1 and not fb and not files:
            continue  # a whole-role question lists only people with something on record
        lines: list[str] = []
        if fb:
            said: list[str] = []
            for f in fb:
                for label, text in (("strength", f.strengths), ("concern", f.concerns),
                                    ("observation", f.observations), ("comment", f.comments)):
                    if (text or "").strip() and (not topic or _mentions(text, topic)):
                        said.append(f"• {f.interviewer_name} ({label}): {text.strip()}")
                for r in f.ratings or []:
                    if r.get("rating") and (not topic or _mentions(f"{r.get('name', '')} {r.get('note', '')}", topic)):
                        note = f" ({str(r['note']).strip()})" if (r.get("note") or "").strip() else ""
                        said.append(f"• {f.interviewer_name} rated {r.get('name') or 'Other'}: "
                                    f"{RATING_LABELS.get(r['rating'], 'not rated')}{note}")
                if not topic and f.recommendation:
                    said.append(f"• {f.interviewer_name} recommends: {RECOMMENDATION_LABELS[f.recommendation].lower()}")
            if said:
                lines += ["What interviewers wrote:", *said]
            else:
                lines.append(f"The interview feedback does not mention {' or '.join(topic) or 'that'}.")
        elif not held and not files:
            lines.append("There is no interview on record in Recruiter AI, so I can't say what came up in one.")
        elif to_come and len(to_come) == len(held) and not files:
            lines.append(f"The interview hasn't happened yet ({format_slot(to_come[0].confirmed_start, to_come[0].timezone, to_come[0].duration_minutes)}).")
        else:
            lines.append("No interviewer has submitted feedback yet, so I can't say what came up.")
        for n in files:
            if n.id in briefs:
                lines += _quoted(briefs[n.id], n.title, topic)
        files = [n for n in files if n.id not in briefs]
        if files:
            titles = ", ".join(f"“{n.title}”" for n in files)
            transcript = any(n.kind == "transcript" for n in files)
            kind = ("an interview transcript" if len(files) == 1 else "interview transcripts") if transcript else "interview notes"
            lines.append(f"There {'is' if transcript and len(files) == 1 else 'are'} {kind} on file ({titles}) that I haven't read. "
                         "Open it under Interviews to read it yourself.")
        blocks.append(TextBlock(content=f"{name}: " + "\n".join(lines)))
    if not blocks:
        return [TextBlock(content="No interview feedback, notes or transcript has been recorded on this role yet.")]
    return blocks


async def _from_next_steps(repo, apps, names, kind: str, now) -> list[TextBlock]:
    """What Home and the role page say, in words (B-01, F-21)."""
    standings = await load_standings(repo, apps, now=now)
    if kind == "waiting_feedback":
        owed = [f"{names[a.id]}: {line}" for a in apps for line in feedback_owed(standings[a.id].facts)]
        return _lines("Interviews still without feedback:", owed, "No one is waiting on interview feedback on this role.")
    people = [(a.id, standings[a.id].step, a.created_at, a.hiring_goal_id) for a in apps]
    strength = await strengths(repo, [(pid, step, goal) for pid, step, _, goal in people])
    by_id = {a.id: a for a in apps}
    ordered = [by_id[pid] for pid in in_turn(people, strength)]
    yours = [f"{names[a.id]}: {standings[a.id].step.label}" for a in ordered if standings[a.id].step.who == "you"]
    others = [f"{names[a.id]}: {standings[a.id].step.label}" for a in ordered if standings[a.id].step.who in ("candidate", "interviewer")]
    if kind == "waiting":
        mine = f" {len(yours)} {'person needs' if len(yours) == 1 else 'people need'} you." if yours else ""
        return _lines("Waiting on someone else:", others, f"This search isn't waiting on anyone else right now.{mine}")
    if len(yours) > 10:  # a long list is on the role page; here, where to start
        yours = [*yours[:10], f"and {len(yours) - 10} more, on the role page"]
    blocks = _lines("Needs you, client answers first:", yours, "Nothing needs you on this role right now.")
    return blocks + (_lines("Waiting on someone else:", others, "") if others else [])


_LIMIT = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:lpa|lakhs?|lacs?|l|crores?|cr)\b|(?:₹|rs\.?|inr)\s*\d[\d,]*(?:\.\d+)?", re.I)
_CURRENT = re.compile(r"\b(?:current\w*|c\.?ctc|present|earn\w*|makes?|drawing)\b", re.I)
_EXPECTED = re.compile(r"\b(?:expect\w*|e\.?ctc|asking|wants?)\b", re.I)
_CTC = re.compile(r"\b(?:[ce]\.?ctc|ctc|salary|salaries|compensation|paid|pay|lpa|lakhs?|lacs?)\b", re.I)
_NOTICE = re.compile(r"\b(?:notice|join\w*|immediate\w*)\b", re.I)
_SOONEST = re.compile(r"\b(?:first|soonest|sooner|earliest|quickest|fastest|how (?:soon|quickly))\b", re.I)
_SHORTLIST = re.compile(r"\bshort-?list(?:ed)?\b", re.I)
_NOT_SHORTLIST = re.compile(r"(?:\bnot\b|n['’]?t\b|\bnever\b|\bbesides\b|\bexcept\b|\boutside\b)[^?.,]{0,25}\bshort-?list", re.I)
_TURNED_DOWN_TOO = re.compile(r"\b(?:every ?(?:one|body)|all|reject\w*|declined|turned down|not progressing)\b", re.I)


Pool = Sequence[tuple[CandidateApplication, Candidate | None]]
Held = dict[str, dict[str, Any] | None]
JobPay = tuple[str, tuple[float, float] | None]


async def _job_pay(repo: TenantRepository, goal: HiringGoal) -> JobPay | None:
    """The pay the job page states, as written, and in lakhs a year when its figures are rupees and clear."""
    from recruiter_ai.domain.models.public_job import PublicJob

    job = (await repo.session.execute(repo.scoped(select(PublicJob).where(PublicJob.hiring_goal_id == goal.id),
                                                  PublicJob.organization_id))).scalars().first()
    written = " ".join((job.pay or "").split()) if job else ""
    lakhs = compensation.lakhs(written) if written else None
    return (written, lakhs) if written else None


def _stated(held: Held, key: str) -> str | None:
    value = held[key]
    return value["text"] if value else None


def _loose(held: Held) -> str | None:
    """Pay the resume states without saying which: said in its own words, never compared."""
    words = _stated(held, compensation.MENTIONED)
    return f"the resume says “{words}”, without saying if it is current or expected" if words else None


def _asked_about(asked: str, pool: Pool, decisions: dict[UUID, Decision]) -> tuple[Pool, str]:
    """Who a question about pay or notice means: "my shortlist" is the people the
    recruiter shortlisted; otherwise everyone still in play, and the answer says who was left out."""
    def decided(a: CandidateApplication, action: str) -> bool:
        return (d := decisions.get(a.id)) is not None and d.next_action == action

    if _SHORTLIST.search(asked) and not _NOT_SHORTLIST.search(asked):
        return [(a, c) for a, c in pool if decided(a, "recruiter_advance")], ""
    if _TURNED_DOWN_TOO.search(asked):
        return pool, ""
    kept = [(a, c) for a, c in pool if not decided(a, "recruiter_reject")]
    out = len(pool) - len(kept)
    if not out or not kept:
        return pool, ""
    return kept, f"I left out {out} {'person' if out == 1 else 'people'} you marked not progressing."


def _pay_answer(asked: str, pool: Pool, names: dict[UUID, str], focused: bool,
                job_pay: JobPay | None = None) -> list[TextBlock]:
    """What is on record about pay and notice period. Compared only against a
    figure in the question; someone whose words don't say is never counted in."""
    held = {a.id: compensation.view(c.pay if c else None) for a, c in pool}
    notice = bool(_NOTICE.search(asked))
    money: tuple[str, ...] = ("current_ctc", "expected_ctc")
    if _EXPECTED.search(asked) and not _CURRENT.search(asked):
        money = ("expected_ctc",)
    elif _CURRENT.search(asked) and not _EXPECTED.search(asked):
        money = ("current_ctc",)
    if notice and not _CTC.search(asked):
        money = ()
    if not pool:
        return [TextBlock(content="No candidates have been added to this role yet.")]

    def grouped(limit_label: str, above: str, fits: Callable[[Held], bool | None], describe: Callable[[Held], str]) -> list[TextBlock]:
        yes: list[str] = []
        no: list[str] = []
        unsaid: list[str] = []
        silent: list[str] = []  # nothing on record at all: one line, not one each
        for a, _ in pool:
            verdict = fits(held[a.id])
            if verdict is None and not any(held[a.id].values()):
                silent.append(names[a.id])
                continue
            (unsaid if verdict is None else yes if verdict else no).append(f"{names[a.id]}: {describe(held[a.id])}")
        # Asked about someone by name, "no one" else is beside the point.
        blocks = [] if focused and not yes else _lines(f"{limit_label}:", yes, f"{limit_label}: no one on record.")
        if no:
            blocks += _lines(f"{above}:", no, "")
        if unsaid:
            blocks += _lines("Not stated, or not clear enough to compare:", unsaid, "")
        if silent:
            shown = silent if len(silent) <= 12 else [*silent[:10], f"{len(silent) - 10} more"]
            blocks.append(TextBlock(content=f"Nothing on record for {len(silent)}: {join_names(shown)}."))
        return blocks

    def say(v: Held, *keys: str) -> str:
        if (loose := _loose(v)) and any(k != "notice_period" for k in keys):
            rest = tuple(k for k in keys if k == "notice_period")
            return ", ".join([loose, *([say(v, *rest)] if rest else [])])
        return ", ".join(f"{compensation.FIELDS[k][0].lower() + compensation.FIELDS[k][1:]} {_stated(v, k) or 'not stated'}" for k in keys)

    limit_days = 0 if re.search(r"\bimmediate", asked, re.I) else compensation.days(asked)
    pay_limit = _LIMIT.search(asked)
    if notice and limit_days is not None and pay_limit is not None and not focused:
        # Both at once ("within 45 LPA and can join in 60 days"): only someone
        # whose own words meet both is counted in; one unstated figure is unsaid.
        cap = compensation.lakhs(pay_limit.group(0))
        if cap is not None:
            key = "current_ctc" if _CURRENT.search(asked) and not _EXPECTED.search(asked) else "expected_ctc"
            when = "immediately" if limit_days == 0 else f"within {limit_days} days"

            def both(v: Held) -> bool | None:
                d = compensation.days(_stated(v, "notice_period"))
                pay = compensation.lakhs(_stated(v, key))
                fits = [None if d is None else d <= limit_days, None if pay is None else pay[0] <= cap[1]]
                return False if False in fits else None if None in fits else True

            words = compensation.FIELDS[key].replace("E", "e", 1).replace("Current", "current")
            return grouped(f"Within {pay_limit.group(0).strip()} ({words}) and can join {when}", "Outside one or both",
                           both, lambda v: say(v, key, "notice_period"))
    if notice and limit_days is not None and not focused:
        label = "Immediately" if limit_days == 0 else f"Within {limit_days} days"

        def soon(v: Held) -> bool | None:
            d = compensation.days(_stated(v, "notice_period"))
            return None if d is None else d <= limit_days

        return grouped(f"Can join {label[:1].lower() + label[1:]}", "Need longer" if limit_days == 0 else f"Longer than {limit_days} days",
                       soon, lambda v: say(v, "notice_period", *money))

    if notice and not focused and (_SOONEST.search(asked) or (pay_limit and compensation.lakhs(pay_limit.group(0)))):
        by_days = {a.id: compensation.days(_stated(held[a.id], "notice_period")) for a, _ in pool}
        said = sorted((a for a, _ in pool if _stated(held[a.id], "notice_period")),
                      key=lambda a: (by_days[a.id] is None, by_days[a.id] or 0))
        unsaid = [names[a.id] for a, _ in pool if not _stated(held[a.id], "notice_period")]
        blocks = _lines("Soonest first, by the notice period stated:",
                        [f"{names[a.id]}: {_stated(held[a.id], 'notice_period')}" for a in said], "Nobody has stated a notice period yet.")
        if said and unsaid:
            shown = unsaid if len(unsaid) <= 12 else [*unsaid[:10], f"{len(unsaid) - 10} more"]
            blocks.append(TextBlock(content=f"Notice period not stated: {join_names(shown)}."))
        # The other half of the question: "... and is anyone over 35 lakhs?"
        return [*blocks, *_pay_answer(_NOTICE.sub("", asked), pool, names, focused, job_pay)] if pay_limit else blocks

    budget = re.search(r"\bbudget\b", asked, re.I)
    m = _LIMIT.search(asked)
    limit = compensation.lakhs(m.group(0)) if m else None
    figure = m.group(0).strip() if m else ""
    if m is None and budget and job_pay and job_pay[1] and not notice:
        # "Who fits the budget?" with no figure: the job page's own pay is the budget on record.
        figure, limit = f"the job's pay of {job_pay[0]}", job_pay[1]
    if limit is not None and not notice and (budget or not focused):
        key = "current_ctc" if _CURRENT.search(asked) and not _EXPECTED.search(asked) else "expected_ctc"
        over = bool(re.search(r"\b(?:above|over|more than|exceed\w*|outside)\b", asked, re.I))

        def affordable(v: Held) -> bool | None:
            stated = compensation.lakhs(_stated(v, key))
            return None if stated is None else stated[0] <= limit[1]

        blocks = grouped(f"Within {figure} ({compensation.FIELDS[key].replace('E', 'e', 1).replace('Current', 'current')})", f"Above {figure}",
                         affordable, lambda v: say(v, key, *(k for k in ("current_ctc",) if k != key and _stated(v, k))))
        above = [b for b in blocks if b.content.startswith("Above")]
        if over and above:
            return [*above, *(b for b in blocks if b not in above)]
        if over and focused:
            return blocks
        return [TextBlock(content=f"No one has stated more than {figure}."), *blocks] if over else blocks

    keys = (*money, "notice_period") if notice else money
    lines = []
    for a, _ in pool:
        where = {v["source_label"] for k in keys if (v := held[a.id][k])}
        lines.append(f"{names[a.id]}: {say(held[a.id], *keys)}" + (f" ({join_names(sorted(w[:1].lower() + w[1:] for w in where))})" if where else ""))
    blocks = [TextBlock(content="\n".join(lines))] if focused else _lines("As stated:", lines, "")
    if budget:
        in_rupees = any(compensation.lakhs(_stated(held[a.id], k)) for a, _ in pool for k in ("current_ctc", "expected_ctc"))
        blocks.insert(0, TextBlock(content=(
            f"The job's pay is {job_pay[0]}. I can't compare that with what people have stated, so please check it yourself. "
            if job_pay else "This role has no budget on record, so I can't say who fits it. "
            + ("Give me the figure, for example “Who is within 25 LPA?”. " if in_rupees else "")) + "Here is what each person has stated."))
    if any(held[a.id][k] is None for a, _ in pool for k in keys):
        blocks.append(TextBlock(content="“Not stated” means nobody has told us yet. You can fill it in on the candidate's page."))
    return blocks


def _stated_pay(candidate: Candidate | None) -> str:
    held = compensation.view(candidate.pay if candidate else None)
    said = [f"{label[0].lower()}{label[1:]} {words}" for k, label in compensation.FIELDS.items() if (words := _stated(held, k))]
    if loose := _loose(held):
        said.insert(0, loose)
    return ", ".join(said) if said else "pay and notice period not stated"


# The step already says these in the sentence around it.
_NOT_NEWS = ("decide", "schedule", "client_no", "reviewer_question", "confirm_no", "reading", "done", "on_hold", "not_invited")


def _standing_line(st: Standing, candidate: Candidate | None) -> str:
    """What the client said, what is booked or owed, and pay."""
    parts = [client_said(r.name, r.verdict, r.note) for r in st.facts.client]
    if st.step.kind not in _NOT_NEWS:
        news = st.step.label
        for said in parts:  # a client's Yes leads the step's own words too
            news = news.replace(said, "").strip()
        parts.append(news)
    pay = _stated_pay(candidate)
    return " ".join([*parts, f"{pay[0].upper()}{pay[1:]}."])


async def on_record(repo: TenantRepository, application_ids: list[UUID]) -> dict[UUID, str]:
    """One line for each person that the evidence alone doesn't say. Shown beside any ranking or comparison."""
    if not application_ids:
        return {}
    rows = (await repo.session.execute(repo.scoped(
        select(CandidateApplication, Candidate).join(Candidate, Candidate.id == CandidateApplication.candidate_id)
        .where(CandidateApplication.id.in_(application_ids)), CandidateApplication.organization_id))).all()
    standings = await load_standings(repo, [a for a, _ in rows])
    people = {a.id: c for a, c in rows}
    return {i: _standing_line(standings[i], people[i]) for i in application_ids if i in people}


async def _sent_to(repo: TenantRepository, goal: HiringGoal, shortlisted: list[UUID]) -> dict[UUID, list[str]]:
    """Who has each person in front of them, through a link that still works."""
    links = (await repo.session.execute(repo.scoped(
        select(RoleReviewLink).where(RoleReviewLink.hiring_goal_id == goal.id, RoleReviewLink.status == "open",
                                     RoleReviewLink.email_state != "failed", RoleReviewLink.expires_at > datetime.now(UTC))
        .order_by(RoleReviewLink.created_at), RoleReviewLink.organization_id))).scalars().all()
    out: dict[UUID, list[str]] = {}
    for link in links:
        # Before people could be chosen, a link showed the whole shortlist.
        for i in shortlisted if link.application_ids is None else map(UUID, link.application_ids):
            out.setdefault(i, []).append(link.reviewer_name)
    return out


async def _whom_to_send(repo: TenantRepository, goal: HiringGoal, pool: Pool, names: dict[UUID, str],
                        job_pay: JobPay | None = None) -> list[TextBlock]:
    """Simulation, problem 4: who could go to the client today. Only people the recruiter shortlisted, never
    someone the client has already answered about, in the order the evidence gives."""
    from recruiter_ai.twin.search_room.tools import load_pool

    standings = await load_standings(repo, [a for a, _ in pool])
    people = {a.id: c for a, c in pool}
    evidence = {UUID(e.application_id): e for e in await load_pool(repo, goal.id)}
    order = [UUID(e.application_id) for e in ranking.rank(evidence.values())]
    ids = sorted(people, key=lambda i: order.index(i) if i in order else len(order))

    def line(i: UUID) -> str:
        ev = evidence.get(i)
        shown = f"{ev.core_met} of {ev.core_total} must-haves shown" if ev and ev.core_total else "not read against the must-haves yet"
        missing = [j.requirement_name for j in ranking.must_haves(ev) if j.state != ranking.SHOWN] if ev else []
        return f"{names[i]}: {shown}" + (f" (not shown in full: {', '.join(missing)})" if missing else "") + f". {_standing_line(standings[i], people[i])}"

    live = [i for i in ids if standings[i].facts.applied and not standings[i].facts.erased
            and standings[i].facts.action == "advance"]
    told = await _sent_to(repo, goal, live)
    turned_down = [i for i in live if any(r.verdict == "no" for r in standings[i].facts.client)]
    with_them = [i for i in live if i not in turned_down and (i in told or standings[i].facts.client)]
    ready = [i for i in live if i not in turned_down and i not in with_them]
    undecided = [i for i in ids if standings[i].facts.action is None and standings[i].facts.applied and not standings[i].facts.kept_entry
                 and (ev := evidence.get(i)) and ev.core_total and ev.core_met == ev.core_total]

    blocks: list[TextBlock] = []
    if ready:
        blocks += _lines("You shortlisted them and the client hasn't seen them:", [line(i) for i in ready], "")
    elif live:
        blocks.append(TextBlock(content="Nobody new. Everyone you shortlisted is already with the client."))
    else:
        blocks.append(TextBlock(content="You haven't shortlisted anyone who is still in the running, so there is nobody to send yet."))
    if with_them:
        blocks += _lines("Already with the client:", [
            f"{names[i]}: " + (" ".join(client_said(r.name, r.verdict, r.note) for r in standings[i].facts.client)
                               or f"no answer yet from {join_names(list(dict.fromkeys(told[i])))}") for i in with_them], "")
    if turned_down:
        blocks += _lines("The client said no, so don't send them again without talking to the client:", [
            f"{names[i]}: " + " ".join(client_said(r.name, r.verdict, r.note) for r in standings[i].facts.client) for i in turned_down], "")
    if undecided:
        blocks += _lines("Every must-have is shown, but you haven't decided on them:", [line(i) for i in undecided], "")
    if (ready or undecided) and job_pay and (budget := job_pay[1]):
        def expects(i: UUID) -> tuple[float, float] | None:
            return compensation.lakhs(_stated(compensation.view(people[i].pay if people[i] else None), "expected_ctc"))
        above = [names[i] for i in [*ready, *undecided] if (e := expects(i)) and e[0] > budget[1]]
        unsaid = [names[i] for i in [*ready, *undecided] if expects(i) is None]
        said = [f"The job's pay is {job_pay[0]}."]
        said.append(f"{join_names(above)} {'expects' if len(above) == 1 else 'expect'} more than that." if above
                    else "Everyone listed who has stated their expected pay is within it.")
        if unsaid:
            said.append(f"{join_names(unsaid)} {'hasn' if len(unsaid) == 1 else 'haven'}'t stated one I can compare.")
        blocks.append(TextBlock(content=" ".join(said) + " I go by what the resume says; I can't tell whether it is genuine."))
    elif ready or undecided:
        blocks.append(TextBlock(content=(f"The job's pay is {job_pay[0]}. I can't compare that with the expected pay, so please check it yourself. "
                                         if job_pay else "This role has no budget on record, so check the expected pay against it yourself. ") +
                                        "I go by what the resume says; I can't tell whether it is genuine."))
    return blocks


_SAID_BY = re.compile(r"\bwhat did ((?:[^\W\d_][\w'’-]* ){1,3}?)(?:say|think|write)\b", re.I)


async def _names_the_client(repo: TenantRepository, goal: HiringGoal, asked: str, feedback: dict[UUID, list]) -> bool:
    """"What did Owen say about Charlotte?" when Owen is who the shortlist went to, and not
    someone whose interview feedback is on record for the people asked about."""
    m = _SAID_BY.search(asked)
    if m is None or re.search(r"\b(?:interview\w*|transcripts?|recording|call)\b", asked, re.I):
        return False
    who = " ".join(m.group(1).lower().split())

    def is_them(name: str) -> bool:
        full = " ".join(name.lower().split())
        return who == full or who == full.split(" ")[0]

    clients = (await repo.session.execute(repo.scoped(
        select(RoleReviewLink.reviewer_name).where(RoleReviewLink.hiring_goal_id == goal.id), RoleReviewLink.organization_id))).scalars()
    return any(is_them(n) for n in clients) and not any(is_them(f.interviewer_name) for fs in feedback.values() for f in fs)


async def _your_replies(repo: TenantRepository, app_ids: list[UUID]) -> dict[UUID, str]:
    """What the recruiter wrote back, or that a question still waits."""
    out: dict[UUID, str] = {}
    for a, rows in (await _by_app(repo, RoleReviewResponse, app_ids)).items():
        lines = [f"You replied: “{r.reply}”" if r.reply and r.reply_state != "failed" else "You haven't replied yet."
                 for r in rows if (r.reply and r.reply_state != "failed") or r.verdict == "question"]
        out[a] = " ".join(lines)
    return out


async def _what_the_client_said(repo: TenantRepository, goal: HiringGoal, pool: Pool, names: dict[UUID, str]) -> list[TextBlock]:
    standings = await load_standings(repo, [a for a, _ in pool])
    told = await _sent_to(repo, goal, [i for i, st in standings.items() if st.facts.action == "advance"])
    wrote = await _your_replies(repo, [a.id for a, _ in pool])
    said, quiet = [], []
    for a, _ in pool:
        replies = standings[a.id].facts.client
        if replies:
            said.append(f"{names[a.id]}: " + " ".join([*(client_said(r.name, r.verdict, r.note) for r in replies), wrote.get(a.id, "")]).strip())
        elif a.id in told:
            quiet.append(f"{names[a.id]}: sent to {join_names(list(dict.fromkeys(told[a.id])))}")
    if not said and not quiet:
        whom = "these people" if len(pool) > 1 else names[pool[0][0].id] if pool else "anyone"
        return [TextBlock(content=f"No client or hiring manager has been sent {whom} through Recruiter AI, so I have no answer on record. "
                                  "I can't see what they told you by phone, email or chat.")]
    blocks = _lines("What the client said:", said, "No answer yet.") if said else []
    if quiet:
        blocks += _lines("No answer yet:", quiet, "")
    if said:
        blocks.append(TextBlock(content="Their answer is an opinion. The decision is still yours."))
    return blocks


async def _how_far_to_trust(repo: TenantRepository, goal: HiringGoal, pool: Pool, names: dict[UUID, str], focused: bool) -> list[TextBlock]:
    """Simulation, problem 4: no verdict on honesty, only what each must-have rests on."""
    from recruiter_ai.twin.search_room.tools import load_pool

    blocks = [TextBlock(content="I can't tell whether a resume is genuine. I read what it says and check nothing outside it: "
                                "no employer, degree or reference.")]
    if not focused:
        return blocks + [TextBlock(content="Name someone and I'll show the lines each must-have rests on, so you know what to ask.")]
    evidence = {UUID(e.application_id): e for e in await load_pool(repo, goal.id)}
    for a, _ in pool:
        rows = [f"{j.requirement_name} ({CLAIMED.lower() if (j.reason or '').startswith(CLAIMED) else ranking.evidence_label(j.state)}): “{q.verbatim_text.strip()}”"
                for j in (ranking.must_haves(evidence[a.id]) if a.id in evidence else []) for q in j.evidence[:1]]
        blocks += _lines(f"{names[a.id]}, what to ask about in the interview or a reference check:", rows,
                         f"{names[a.id]}: no must-have rests on a line I can quote.")
    return blocks


async def answer(repo: TenantRepository, goal, question: JourneyQuestion, application_ids: list[UUID]) -> list[TextBlock]:
    pool = await _pool(repo, goal.id)
    focused = False
    if application_ids:
        scoped = [(a, c) for a, c in pool if a.id in set(application_ids)]
        focused = bool(scoped)
        pool = scoped or pool
    apps = [a for a, _ in pool]
    names = {a.id: _name(c) for a, c in pool}
    app_ids = [a.id for a in apps]
    decisions = await _decisions(repo, apps)
    now = datetime.now(UTC)
    kind = question.kind

    if kind == "not_contacted":
        shortlisted = [a for a in apps if (d := decisions.get(a.id)) and d.next_action == "recruiter_advance"]
        sent = await _by_app(repo, CandidateMessage, [a.id for a in shortlisted],
                             CandidateMessage.status.in_(("sending", "sent")),
                             CandidateMessage.kind != "acknowledgement")  # an automatic receipt is not contact
        interviews = await _by_app(repo, Interview, [a.id for a in shortlisted], Interview.status == "confirmed")
        screened = set()
        if shortlisted:
            screened = set((await repo.session.execute(
                select(Investigation.application_id)
                .join(InvestigationCommunication, InvestigationCommunication.investigation_id == Investigation.id)
                .where(Investigation.application_id.in_([a.id for a in shortlisted]),
                       Investigation.organization_id == repo.organization_id,
                       InvestigationCommunication.status.in_(("sending", "sent")))
            )).scalars())
        quiet = [names[a.id] for a in shortlisted if not sent.get(a.id) and not interviews.get(a.id) and a.id not in screened]
        if not shortlisted:
            return [TextBlock(content="You haven't shortlisted anyone on this role yet.")]
        return _lines(
            f"Shortlisted by you but not contacted through Recruiter AI ({len(quiet)} of {len(shortlisted)}):", quiet,
            f"Everyone you shortlisted ({len(shortlisted)}) has been contacted through Recruiter AI.",
        ) + [TextBlock(content="To contact someone, schedule an interview from their panel; you approve the invitation before it goes.")]

    if kind == "pay":
        left_out = ""
        if pool and not focused:
            pool, left_out = _asked_about(question.asked, pool, decisions)
            if not pool:
                return [TextBlock(content="You haven't shortlisted anyone on this role yet.")]
        blocks = _pay_answer(question.asked, pool, names, focused, await _job_pay(repo, goal))
        return [*blocks, TextBlock(content=left_out)] if left_out else blocks

    if kind == "send":
        return await _whom_to_send(repo, goal, pool, names, await _job_pay(repo, goal))
    if kind == "client":
        return await _what_the_client_said(repo, goal, pool, names)
    if kind == "interview_record" and await _names_the_client(repo, goal, question.asked, await _by_app(repo, InterviewFeedback, app_ids)):
        return await _what_the_client_said(repo, goal, pool, names)
    if kind == "genuine":
        return await _how_far_to_trust(repo, goal, pool, names, focused)

    if kind in ("next", "waiting", "waiting_feedback"):
        return await _from_next_steps(repo, apps, names, kind, now)

    interviews = await _by_app(repo, Interview, app_ids)
    boards = await panels(repo.session, [i.id for ivs in interviews.values() for i in ivs])

    def people(i: Interview) -> str:
        return join_names([p.name for p in people_on(i, boards[i.id])])

    if kind == "awaiting_confirmation":
        invites = await _by_app(repo, CandidateMessage, app_ids, CandidateMessage.kind == "interview_invitation",
                                CandidateMessage.status != "cancelled")
        waiting, asked, unsent = [], [], []
        for a in apps:
            for i in interviews.get(a.id, []):
                if i.status != "proposed":
                    continue
                inv = next((m for m in invites.get(a.id, []) if m.interview_id == i.id), None)
                label = f"{names[a.id]}: {i.interview_type} with {people(i)}"
                if i.candidate_note:
                    asked.append(f"{label} (asked for other times)")
                elif inv is not None and cm.may_reach_candidate(inv):
                    waiting.append(f"{label}, invitation {cm.delivery_state(inv).replace('_', ' ')}")
                else:
                    unsent.append(f"{label}, invitation not sent yet ({cm.delivery_state(inv) if inv else 'no email'})")
        blocks = _lines("Waiting for the candidate to choose a time:", waiting, "No one is waiting to confirm an interview time.")
        if asked:
            blocks += _lines("Need new times from you:", asked, "")
        if unsent:
            blocks += _lines("Proposed but the invitation hasn't gone out:", unsent, "")
        return blocks

    if kind == "upcoming":
        upcoming = sorted(
            ((i.confirmed_start, f"{format_slot(i.confirmed_start, i.timezone, i.duration_minutes)}: {names[a.id]}, "
              f"{i.interview_type} with {people(i)}")
             for a in apps for i in interviews.get(a.id, [])
             if i.status == "confirmed" and i.confirmed_start and i.confirmed_start > now),
        )
        return _lines("Confirmed upcoming interviews:", [t for _, t in upcoming], "There are no confirmed upcoming interviews on this role.")

    if kind == "rejections":
        rejected = [a for a in apps if (d := decisions.get(a.id)) and d.next_action == "recruiter_reject"]
        msgs = await _by_app(repo, CandidateMessage, [a.id for a in rejected], CandidateMessage.kind.in_(("rejection", "role_closed")),
                             CandidateMessage.status != "cancelled")
        lines = []
        for a in rejected:
            m = (msgs.get(a.id) or [None])[-1]
            lines.append(f"{names[a.id]}: " + (cm.delivery_state(m).replace("_", " ") if m else "not told (no email drafted)"))
        return _lines("Marked not progressing by you, and whether they were told:", lines,
                      "No one is marked not progressing on this role.")

    # Feedback-based questions.
    reqs, same_as = await current_with_aliases(repo, goal)
    feedback = await _by_app(repo, InterviewFeedback, app_ids, InterviewFeedback.status == "submitted")

    if kind == "interview_record":
        return await _interview_record(repo, pool, interviews, feedback, question, now)

    async def states_of(app_id: UUID) -> dict[str, str]:
        latest = await repo.get_latest_evaluation(app_id)
        js = await repo.get_judgments(app_id, evaluation_id=latest.id if latest else None)
        return resume_states(js, same_as)

    if kind in ("feedback_summary", "versus_requirements") and focused:
        blocks = []
        for a in apps:
            fb = feedback.get(a.id, [])
            out = consolidate(fb, reqs, await states_of(a.id), same_as)
            body = [f"{names[a.id]}: " + " ".join(out.summary_lines)]
            if kind == "versus_requirements" and fb:
                for c in out.criteria:
                    who = "; ".join(f"{x['interviewer']}: {x['label']}" for x in c.ratings) or "not assessed in interview"
                    body.append(f"• {c.name}: resume {c.resume_state or 'not judged'}; interviews: {who}")
            elif fb:
                body += [f"• Strength ({s['interviewer']}): {s['text']}" for s in out.strengths]
                body += [f"• Concern ({s['interviewer']}): {s['text']}" for s in out.concerns]
            d = decisions.get(a.id)
            if d is not None and d.created_by.startswith("recruiter"):
                body.append(f"Your decision: {d.next_action.removeprefix('recruiter_').replace('_', ' ')} ({d.reason}).")
            if fb:
                body.append(SOURCE_NOTE)
            blocks.append(TextBlock(content="\n".join(body)))
        return blocks

    if kind in ("feedback_summary", "versus_requirements"):
        lines = []
        for a in apps:
            fb = feedback.get(a.id, [])
            if fb:
                recs = ", ".join(f"{f.interviewer_name}: {RECOMMENDATION_LABELS.get(f.recommendation, '—')}" for f in fb)
                lines.append(f"{names[a.id]}: {recs}")
        return _lines("Submitted interview feedback on this role (name someone for the full summary):", lines,
                      "No interview feedback has been submitted on this role yet.")

    if kind == "conflicts":
        lines = []
        for a in apps:
            fb = feedback.get(a.id, [])
            if not fb:
                continue
            out = consolidate(fb, reqs, await states_of(a.id), same_as)
            flagged = [line for line in out.summary_lines[1:] if "differently" in line or "disagree" in line or "resume" in line]
            if flagged:
                lines.append(f"{names[a.id]}: " + " ".join(flagged))
        return _lines("Conflicting assessments:", lines, "No conflicting interview assessments on this role.") + (
            [TextBlock(content=SOURCE_NOTE)] if lines else [])

    if kind == "ready":
        ready, waiting_feedback = [], []
        for a in apps:
            d = decisions.get(a.id)
            if d is not None and d.next_action == "recruiter_reject":
                continue
            ivs = interviews.get(a.id, [])
            open_ = [i for i in ivs if i.status in ("proposed", "draft") or (i.status == "confirmed" and i.confirmed_start and i.confirmed_start > now)]
            done = [i for i in ivs if i.status == "completed" or (i.status == "confirmed" and i.confirmed_start and i.confirmed_start <= now)]
            fb = feedback.get(a.id, [])
            if fb and not open_:
                ready.append(f"{names[a.id]}: {len(fb)} feedback form{'s' if len(fb) != 1 else ''} in, no interviews pending")
            elif done and not fb:
                waiting_feedback.append(f"{names[a.id]}: interviewed, no feedback submitted yet")
        blocks = _lines("Ready for you to decide:", ready, "No one has interview feedback in with nothing pending yet.")
        if waiting_feedback:
            blocks += _lines("Waiting on interview feedback:", waiting_feedback, "")
        blocks.append(TextBlock(content="The decision is yours; I only point out who has what you need to make it."))
        return blocks

    return [TextBlock(content="I couldn't answer that from the record.")]
