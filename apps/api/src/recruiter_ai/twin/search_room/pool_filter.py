"""Questions that combine conditions on the pool, answered from the record.

"Who came from Naukri and is recommended?", "which shortlisted candidates
haven't been contacted?", "who shows AWS but isn't on hold?". Each condition is
read by pattern, applied to every candidate, and named in the answer, so the
recruiter sees exactly what was asked of the record.

The whole question has to be understood. If any word is left over ("in
Mumbai"), `read` says so and the engine answers another way; a condition is
never dropped in silence (a browser check found "from Naukri" ignored).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication
from recruiter_ai.domain.models.journey import CandidateMessage, Interview, InterviewFeedback
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.twin.search_room import criteria, ranking
from recruiter_ai.twin.search_room.tools import load_pool, resume_texts_for_goal


@dataclass(frozen=True)
class Condition:
    kind: str            # lane | yours | requirement | source | contacted | interviewed | feedback | added | mention
    value: str | None = None
    want: bool = True


@dataclass(frozen=True)
class PoolFilter:
    conditions: tuple[Condition, ...]
    counting: bool = False
    leftover: tuple[str, ...] = field(default=())  # words no condition accounts for

    @property
    def answers(self) -> bool:
        """Whether this module should answer: everything was understood, and
        it is not a question an existing answer already covers on its own."""
        if self.leftover or all(c.kind == "requirement" and c.want for c in self.conditions):
            return False
        return (len(self.conditions) > 1 or self.conditions[0].kind in ("source", "added", "interviewed")
                or (self.counting and self.conditions[0].kind == "yours"))

    @property
    def partly_read(self) -> bool:
        return bool(self.leftover) and (
            len(self.conditions) > 1 or self.conditions[0].kind in ("source", "added", "interviewed", "contacted"))


_ABOUT_PEOPLE = re.compile(
    r"^\s*(?:(?:so|and|ok(?:ay)?|now|please)[, ]+)?(?:who\b|which\b|any(?:one|body)?\b|(?:list|show|give|name)\b|how many\b|"
    r"(?:is|are) there\b|do (?:we|i) have\b|(?:do|does|did|has|have|is|are|can) (?:any(?:one|body)?|someone)\b|candidates?\b|people\b|applicants?\b|(?:the )?(?:number|count) of\b|"
    r"(?:[\w-]+\s+){1,3}(?:candidates?|applicants?|people|profiles?)\b)", re.I)
_INSTRUCTION = re.compile(  # "shortlist the Naukri candidates" is a decision, not a question
    r"^\s*(?:please\s+)?(?:shortlist|reject|advance|hold|put|move|decline|drop|pass|add|e-?mail|invite|contact|remove|message|text|call|whatsapp|send|write|tell|let|schedule|book|compare|note|find|source|search|look|get|pull|fetch|bring|import)\b", re.I)
_SOURCE_NAMES = (
    r"(?P<{0}>linkedin(?: recruiter)?|naukri|indeed|github|greenhouse|referrals?|glassdoor|google jobs|"
    r"(?:the |our )?(?:public )?job page|(?:r[eé]sum[eé] |cv )?uploads?|spreadsheets?|csv)"
)
_SOURCE = re.compile(
    rf"\b(?:from|via|through|on|off)\s+{_SOURCE_NAMES.format('a')}\b|"
    rf"\b{_SOURCE_NAMES.format('b')}\s+(?=(?:candidates?|applicants?|people|profiles?|ones)\b)", re.I)
_ADDED = re.compile(
    r"\b(?:(?:applied|added|joined|arrived|came in|new)\s+)?(?:(?P<today>today)|(?:in|within|over)?\s*(?:the\s+)?(?:last|past)\s+"
    r"(?:(?P<n>\d{1,3})\s+)?(?P<unit>hours?|days?|weeks?|months?)|(?P<week>this week))\b", re.I)
_PLAIN: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("contacted", re.compile(r"\b(?:been )?(?:contacted|emailed|messaged|written to|reached out to|spoken (?:to|with)|talked to|heard from us)\b", re.I)),
    ("interviewed", re.compile(r"\b(?:(?:been|already) )?interviewed\b|\b(?:had|done|finished|completed) (?:an? |their |any )?interviews?\b", re.I)),
    ("feedback", re.compile(r"\b(?:interview(?:er)? )?feedback\b", re.I)),
)
# "recommended" on its own is a ranking question; next to another condition it
# is the lane.
_RECOMMENDED = re.compile(r"\b(?:recommended|shortlist(?:ed)?)\b(?: for the shortlist)?", re.I)
_NOT = re.compile(r"\b(?:\w+n['’]?t|not|without|no|never|neither|nor|missing|lack\w*|yet to be)\b", re.I)
# Words that carry no condition of their own.
_SMALL = set(
    "a an the of in on at to by for from with and but also who whom which what that is are was were be been being has have had do does did "
    "i we us me my our you your they them their he she it its there any anyone anybody some all every each one ones "
    "candidate candidates people person applicant applicants profile profiles application applications resume resumes résumé résumés cv cvs "  # vocab: input words
    "everyone everybody too together please this these those role search job pool pipeline so ok okay now please list show shows showing give name how many number count "
    "came come comes coming applied apply applying added sourced know knows experience experienced strong good skilled worked used using uses skills skill "
    "both already yet still currently far total only just then as well ever us shown partly "
    "top best strongest first ranked".split())
_TOP = re.compile(r"\b(?:top|best|strongest|first)\s+(?:\d{1,2}|two|three|four|five|ten)$", re.I)
_HAS = re.compile(r"\b(?:has|have|had|with|know|knows|used|uses|mention|mentions|worked (?:with|on|in|at|for)|experience (?:in|with|of))\s+(?:an? |the )?$", re.I)


def _write_out(query: str) -> str:
    return criteria.write_out(query).replace("’", "'")


def read(query: str, requirements: list[str]) -> PoolFilter | None:
    """The conditions in a question about the pool, or None when it is not one."""
    q = _write_out(query or "")
    if not _ABOUT_PEOPLE.match(q) or _INSTRUCTION.match(q) or re.search(r"\b(?:or|than|except|versus|vs|why|when|if)\b", q, re.I):
        return None
    found: list[tuple[int, int, Condition]] = []

    def take(m: re.Match[str] | None, kind: str, value: str | None = None) -> None:
        if m and not any(m.start() < e and s < m.end() for s, e, _ in found):
            found.append((m.start(), m.end(), Condition(kind, value)))

    for r in sorted(requirements, key=len, reverse=True):
        take(criteria.mention_pattern(r).search(q), "requirement", r)
    m = _SOURCE.search(q)
    if m:
        take(m, "source", re.sub(r"^(?:the|our|public)\s+", "", (m.group("a") or m.group("b")).lower()))
    m = _ADDED.search(q)
    if m:
        per = {"hour": 0, "day": 1, "week": 7, "month": 30}
        days: int | None
        if m.group("today"):
            days = 1
        elif m.group("week"):
            days = 7  # said as "the last 7 days": on a Monday "this week" would be almost empty
        elif m.group("unit").lower().startswith("hour"):
            days = 1 if int(m.group("n") or 24) == 24 else None
        else:
            days = int(m.group("n") or 1) * per[m.group("unit").lower().rstrip("s")]
        if days is not None:
            take(m, "added", str(days))
    yours = ranking.yours_asked(q)
    if yours:
        take(ranking.YOURS_PATTERN.search(q), "yours", yours)
    for lane, rx in ranking.LANE_PATTERNS:
        take(rx.search(q), "lane", lane or "unread")
    for kind, rx in _PLAIN:
        take(rx.search(q), kind)
    take(_RECOMMENDED.search(q), "lane", "1")
    if not found:
        return None
    found.sort(key=lambda x: x[0])

    # What is left once the conditions are taken out.
    rest, at = [], 0
    for s, e, _ in found:
        rest.append((at, q[at:s]))
        at = e
    rest.append((at, q[at:]))
    conditions = [c for *_, c in found]
    leftover: list[tuple[int, str]] = []
    for i, (start, text) in enumerate(rest):
        negations = list(_NOT.finditer(text))
        # A negation belongs to the next condition only.
        if negations and i < len(conditions):
            conditions[i] = replace(conditions[i], want=False)
        elif negations:
            leftover.append((start + negations[0].start(), negations[0].group(0)))
        bare = _NOT.sub(lambda m: " " * len(m.group(0)), text)
        leftover += [(start + w.start(), w.group(0)) for w in re.finditer(r"[^\W_][\w+#./'-]*", bare)
                     if w.group(0).lower().strip("./'") not in _SMALL and not _TOP.search(text[: w.end()])]
    # "Naukri candidates who know Java": a skill nobody was judged on is looked
    # up in the resumes.
    if leftover and len(leftover) <= 3 and not any(re.search(r"\d|^years?$", w, re.I) for _, w in leftover) and _HAS.search(q[: leftover[0][0]]):
        first, last = leftover[0], leftover[-1]
        phrase = q[first[0]: last[0] + len(last[1])].rstrip("?.! ")
        if len(phrase.split()) == len(leftover):
            conditions.append(Condition("mention", phrase.lower()))
            leftover = []
    return PoolFilter(
        tuple(conditions), counting=bool(re.match(r"\s*(?:\w+[, ]+)?(?:how many|(?:the )?(?:number|count) of)\b", q, re.I)),
        leftover=tuple(w for _, w in leftover))


def combined(previous: PoolFilter | None, this: PoolFilter) -> PoolFilter:
    """"Which of them came from Naukri?": the earlier conditions still hold."""
    if previous is None or previous.leftover:
        return this
    kinds = {(c.kind, c.value if c.kind == "requirement" else None) for c in this.conditions}
    kept = tuple(c for c in previous.conditions if (c.kind, c.value if c.kind == "requirement" else None) not in kinds)
    return replace(this, conditions=kept + this.conditions)


_SAID = {
    "contacted": ("contacted through Recruiter AI", "not contacted through Recruiter AI"),
    "interviewed": ("interviewed", "not interviewed"),
    "feedback": ("interview feedback submitted", "no interview feedback submitted"),
}


def label(c: Condition) -> str:
    if c.kind in _SAID:
        return _SAID[c.kind][0 if c.want else 1]
    if c.kind == "requirement":
        return f"{c.value} shown" if c.want else f"{c.value} not fully shown"
    if c.kind == "mention":
        return f'resume {"mentions" if c.want else "does not mention"} "{c.value}"'
    if c.kind == "source":
        name = _SOURCE_SAID.get(c.value or "", (c.value or "").title())
        return f"{'' if c.want else 'not '}from {name}"
    if c.kind == "added":
        text = "added in the last 24 hours" if c.value == "1" else f"added in the last {c.value} days"
        return text if c.want else f"not {text}"
    if c.kind == "yours":
        text = ranking.YOURS_LABEL[c.value or ""]
    elif c.value == "1":
        text = "a strong match or shortlisted"
    else:
        text = ranking.LANE_LABEL[None if c.value == "unread" else c.value]
    if c.want:
        return text
    if text.startswith("needs "):
        return f"doesn't need {text.removeprefix('needs ')}"
    if text == "not a match":
        return "not in Not a match"
    return text.removeprefix("not ") if text.startswith("not read") else f"not {text}"


_SOURCE_SAID = {"linkedin": "LinkedIn", "linkedin recruiter": "LinkedIn Recruiter", "github": "GitHub", "job page": "the job page",
                "csv": "a spreadsheet", "spreadsheet": "a spreadsheet", "spreadsheets": "a spreadsheet", "google jobs": "Google Jobs",
                "upload": "resume uploads", "uploads": "resume uploads", "referral": "a referral", "referrals": "a referral"}


def _source_matches(value: str, app) -> bool:
    from recruiter_ai.http.routes.distribution import source_label

    if value == "job page":
        return app.source == "public_application"
    if re.search(r"uploads?$", value):
        return app.source == "upload"
    if value in ("csv", "spreadsheet", "spreadsheets"):
        return app.source == "csv_import"
    return value.rstrip("s") in source_label(app.source, app.channel)[1].lower()


@dataclass
class Found:
    people: list
    total: int
    alone: list[tuple[Condition, int]]
    unread: int  # people no requirement could be matched on, because nobody has read them


async def apply(repo: TenantRepository, goal_id: UUID, f: PoolFilter, *, now: datetime | None = None) -> Found:
    now = now or datetime.now(UTC)
    pool = ranking.rank(await load_pool(repo, goal_id))
    apps = {str(a.id): a for a in await repo.list_applications_for_goal(goal_id)}
    kinds = {c.kind for c in f.conditions}
    s = repo.session

    async def ids(model, *conds) -> set[str]:
        return {str(x) for x in (await s.execute(repo.scoped(
            select(model.application_id).where(model.hiring_goal_id == goal_id, *conds), model.organization_id))).scalars()}

    contacted: set[str] = set()
    if "contacted" in kinds:  # the same record as the journey's "not contacted"
        contacted = await ids(CandidateMessage, CandidateMessage.status.in_(("sending", "sent")),
                              CandidateMessage.kind != "acknowledgement")  # an automatic receipt is not contact
        contacted |= await ids(Interview, Interview.status == "confirmed")
        contacted |= {str(x) for x in (await s.execute(
            select(Investigation.application_id)
            .join(InvestigationCommunication, InvestigationCommunication.investigation_id == Investigation.id)
            .where(Investigation.organization_id == repo.organization_id,
                   InvestigationCommunication.status.in_(("sending", "sent"))))).scalars()}
    interviewed = (await ids(Interview, Interview.status == "completed")
                   | await ids(Interview, Interview.status == "confirmed", Interview.confirmed_start <= now)) if "interviewed" in kinds else set()
    feedback = await ids(InterviewFeedback, InterviewFeedback.status == "submitted") if "feedback" in kinds else set()
    texts = await resume_texts_for_goal(repo, goal_id) if "mention" in kinds else {}

    def holds(e, c: Condition) -> bool | None:
        """None: the record cannot say (nobody has read this person yet)."""
        app = apps.get(e.application_id)
        if c.kind == "requirement":
            j = next((j for j in e.judgments if j.requirement_name == c.value), None)
            return None if j is None else ranking.evidence_label(j.state) == "shown"
        if c.kind == "lane":
            if c.value == "unread":
                return e.lane is None and not (app is not None and app.stage == "sourced")
            return ranking.group(e) == c.value
        if c.kind == "yours":
            return e.lane == c.value and e.decided_by == "recruiter"
        if c.kind == "source":
            return app is not None and _source_matches(c.value or "", app)
        if c.kind == "added":
            return app is not None and app.created_at >= now - timedelta(days=int(c.value or 1))
        if c.kind == "mention":
            text = texts.get(e.application_id)
            return None if not text else bool(criteria.mention_pattern(c.value or "").search(text))
        return e.application_id in {"contacted": contacted, "interviewed": interviewed, "feedback": feedback}[c.kind]

    def ok(e, c: Condition) -> bool:
        return holds(e, c) is c.want

    people = [e for e in pool if all(ok(e, c) for c in f.conditions)]
    unknown = sum(1 for e in pool if any(holds(e, c) is None for c in f.conditions)
                  and all(holds(e, c) in (None, c.want) for c in f.conditions))
    return Found(people, len(pool), [(c, sum(1 for e in pool if ok(e, c))) for c in f.conditions], unknown)


def compose(f: PoolFilter, found: Found, *, limit: int = 10) -> str:
    asked = "; ".join(label(c) for c in f.conditions)
    n, total = len(found.people), found.total
    unused = [f"I can't tell this part from the role's record: \"{' '.join(f.leftover)}\". For the rest:"] if f.leftover else []
    if not n:
        lines = [f"None of the {total} candidates match what you asked ({asked})."]
        if len(f.conditions) > 1:
            lines.append("On their own: " + "; ".join(f"{label(c)}, {k}" for c, k in found.alone) + ".")
    else:
        lines = [f"{n} of {total} candidates {'matches' if n == 1 else 'match'}: {asked}."]
        lines += [f"- {ranking.describe(e)}" if e.judgments else f"- {e.candidate_name or 'An unnamed candidate'} (not read yet)."
                  for e in found.people[:limit]]
        if n > limit:
            lines.append(f"and {n - limit} more, in the same order.")
    if found.unread:
        lines.append(f"{found.unread} more {'has' if found.unread == 1 else 'have'} no read or resume to check this against yet.")
    if any(c.kind == "mention" for c in f.conditions):
        lines.append("A mention in a resume is not a judgment: open a candidate to see what was assessed.")
    return "\n".join(unused + lines)
