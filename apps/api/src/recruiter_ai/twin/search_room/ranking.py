"""Who is strongest, said from the record (recruiter simulation, 2026-12-11).

The Search Room used to let the model rank candidates from counts that called a
partly shown requirement "strong", so it named a candidate "strong across all
three" whose must-haves were only partly shown. Ordering and the evidence
states are now composed here, deterministically, from the stored judgments and
the Twin's lane (AI-9: explanations are composed from data). The model is never
asked to rank.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any, Protocol

# The Twin's lanes, best first. A recruiter's own decision is shown alongside.
# Lanes 1 and 3 use the Twin's-read words of D43 ("Strong match", "Not a match"):
# "not progressing" is the recruiter's decision, never the Twin's read.
# D95: lane 5 is the Twin's "still open"; "held" is someone the recruiter put on hold.
LANE_ORDER: dict[str | None, int] = {"1": 0, "4": 1, "2": 2, "5": 3, "held": 4, "3": 5, None: 6}
LANE_LABEL: dict[str | None, str] = {
    "1": "a strong match",
    "4": "needs your review",
    "2": "needs a question answered",
    "5": "still open",
    "held": "on hold",
    "3": "not a match",
    None: "not read yet",
}

_COUNTED = {"4": ("needs your review", "need your review"), "2": ("needs a question answered", "need a question answered"),
            "1": ("is a strong match", "are strong matches")}


def group(ev: Any) -> str | None:
    """Whose list they are in: their lane, or "held" when the recruiter put them on hold (D95)."""
    return "held" if ev.lane == "5" and getattr(ev, "decided_by", None) == "recruiter" else ev.lane


def counted(lane: str | None, n: int) -> str:
    """The lane as a verb phrase for n people: "are on hold", "need your review"."""
    if lane in _COUNTED:
        return _COUNTED[lane][0 if n == 1 else 1]
    return f"{'is' if n == 1 else 'are'} {LANE_LABEL.get(lane, 'in another group')}"


SHOWN = "supported"
PARTLY = ("partially_supported", "adjacent")
NOT_ESTABLISHED = ("unknown", "not_assessable")


def evidence_label(state: str | None) -> str:
    """Recruiter wording for a requirement state; never upgrades partial evidence."""
    if state == SHOWN:
        return "shown"
    if state in PARTLY:
        return "partly shown"
    if state == "absent":
        return "judged absent"
    if state == "contradicted":
        return "contradicted"
    return "not established"


class _Judgment(Protocol):
    requirement_name: str
    state: str
    importance: str
    reason: str | None
    evidence: list[Any]


class _Evaluation(Protocol):
    application_id: str
    candidate_name: str | None
    judgments: list
    lane: str | None


def must_haves(ev: _Evaluation) -> list[_Judgment]:
    return [j for j in ev.judgments if j.importance == "must_have"]


def preferred(ev: _Evaluation) -> list[_Judgment]:
    return [j for j in ev.judgments if j.importance != "must_have"]


def strength_key(ev: _Evaluation) -> tuple:
    """Who is strongest, the same order the Candidates list uses (web
    candidate-order.ts): people the evidence rules out come last, then whoever
    has the fewest must-haves missing, then the Twin's view. Sorting by the
    view first put someone with every must-have below someone with none.
    Preferred requirements only separate people level on all of that."""
    mh = must_haves(ev)
    group = 0 if ev.lane in ("1", "2", "4", "5") else 2 if ev.lane == "3" else 1
    shown = sum(1 for j in mh if j.state == SHOWN)
    partly = sum(1 for j in mh if j.state in PARTLY)
    against = sum(1 for j in mh if j.state in ("absent", "contradicted"))
    extra = [j.state for j in preferred(ev)]
    return (group, len(mh) - shown, LANE_ORDER.get(ev.lane, LANE_ORDER[None]), -partly, against,
            -sum(1 for s in extra if s == SHOWN), -sum(1 for s in extra if s in PARTLY))


def rank_key(ev: _Evaluation) -> tuple:
    return (*strength_key(ev), (ev.candidate_name or "").lower())


def rank(evaluations: Iterable[_Evaluation]) -> list[_Evaluation]:
    return sorted(evaluations, key=rank_key)


def _name(ev: _Evaluation) -> str:
    return (ev.candidate_name or "").strip() or "An unnamed candidate"


# The recruiter's own decision is named as theirs, never as the Twin's.
RECRUITER_LANE_LABEL: dict[str | None, str] = {
    "1": "shortlisted by you",
    "3": "not progressing, your decision",
    "5": "on hold, your decision",
    "4": "needs your review",
}


OUTCOME_LABEL = {
    "offer_made": "offer made", "offer_accepted": "accepted the offer", "offer_declined": "declined the offer",
    "withdrew": "withdrew", "hired": "hired",
}


def status_label(ev: _Evaluation) -> str:
    if (outcome := OUTCOME_LABEL.get(getattr(ev, "decided_action", None) or "")) is not None:
        return outcome
    if getattr(ev, "decided_by", None) == "recruiter" and ev.lane in RECRUITER_LANE_LABEL:
        return RECRUITER_LANE_LABEL[ev.lane]
    return LANE_LABEL.get(ev.lane, "not read yet")


def describe(ev: _Evaluation) -> str:
    """One faithful line: lane, then each must-have's state, grouped."""
    mh = must_haves(ev)
    groups: dict[str, list[str]] = {}
    for j in mh:
        groups.setdefault(evidence_label(j.state), []).append(j.requirement_name)
    order = ("shown", "partly shown", "not established", "judged absent", "contradicted")
    parts = [f"{label}: {', '.join(groups[label])}" for label in order if label in groups]
    if not parts:
        return f"{_name(ev)} ({status_label(ev)}). No must-haves assessed yet."
    detail = "; ".join(parts)
    return f"{_name(ev)} ({status_label(ev)}). Must-haves {detail}."


def compose_ranking(evaluations: list[_Evaluation], *, total: int, limit: int = 3) -> str:
    """The answer to "who is strongest?", composed only from stored data."""
    ranked = rank(evaluations)
    if not ranked:
        return "No one has been read against this role yet."
    recommended = [e for e in ranked if e.lane == "1"]
    lead = (
        f"{len(recommended)} of {total} {counted('1', len(recommended))}."
        if recommended
        else f"No one of {total} is a strong match yet."
    )
    lines = [lead, "Strongest first:"]
    for i, e in enumerate(ranked[:limit], start=1):
        also = [j.requirement_name for j in preferred(e) if j.state == SHOWN]
        lines.append(f"{i}. {describe(e)}" + (f" Nice-to-haves shown: {', '.join(also)}." if also else ""))
    # A list by name is not an order of strength: say when people are level.
    level = sum(1 for e in ranked[limit:] if strength_key(e) == strength_key(ranked[limit - 1])) if len(ranked) > limit else 0
    if level:
        lines.append(f"{level} more {'is' if level == 1 else 'are'} level with number {limit} on every requirement.")
    if len(ranked) > limit:
        lines.append(f"{len(ranked) - limit} more in the Candidates tab.")
    return "\n".join(lines)


def pool_breakdown(evaluations: Iterable[_Evaluation]) -> list[dict]:
    """Per must-have, how many evaluated candidates show it, partly show it,
    have it not established, or were judged against it. Whole pool, from the
    record; the model only ever sees these counts."""
    rows: dict[str, dict] = {}
    for ev in evaluations:
        for j in must_haves(ev):
            row = rows.setdefault(
                j.requirement_name,
                {"requirement": j.requirement_name, "shown": 0, "partly": 0, "not_established": 0, "against": 0},
            )
            if j.state == "supported":
                row["shown"] += 1
            elif j.state in ("partially_supported", "adjacent"):
                row["partly"] += 1
            elif j.state in ("absent", "contradicted"):
                row["against"] += 1
            else:
                row["not_established"] += 1
    return list(rows.values())


def biggest_gap(evaluations: Iterable[_Evaluation]) -> str | None:
    """The must-have fewest people show, in one sentence, from the counts."""
    read = [e for e in evaluations if e.lane]
    rows = [r for r in pool_breakdown(read) if r["shown"] < len(read)]
    if not rows:
        return None
    row = min(rows, key=lambda r: (r["shown"], -r["against"], r["requirement"]))
    rest = [f"{row[k]} {label}" for k, label in (
        ("partly", "partly show it"), ("not_established", "have resumes that don't say"), ("against", "were judged absent or contradicted")) if row[k]]
    return (f"The biggest gap is {row['requirement']}: {row['shown']} of the {len(read)} read show it"
            + (f"; of the others, {', '.join(rest)}" if rest else "") + ".")


def compose_pool_summary(evaluations: list[_Evaluation], *, total: int) -> str:
    """The pool at a glance, composed only from stored data."""
    evaluated = [e for e in evaluations if e.lane]
    if not evaluated:
        return f"None of the {total} candidates has been read against this role yet."
    lanes: dict[str | None, int] = {}
    for e in evaluated:
        lanes[group(e)] = lanes.get(group(e), 0) + 1
    lead = f"{len(evaluated)} of {total} read. " + "; ".join(
        f"{n} {counted(lane, n)}" for lane, n in sorted(lanes.items(), key=lambda kv: LANE_ORDER.get(kv[0], 9))
    ) + "."
    lines = [lead, "Must-haves across everyone read:"]
    for row in pool_breakdown(evaluated):
        parts = [f"{row['shown']} shown"]
        if row["partly"]:
            parts.append(f"{row['partly']} partly")
        if row["not_established"]:
            parts.append(f"{row['not_established']} not established")
        if row["against"]:
            parts.append(f"{row['against']} judged against")
        lines.append(f"- {row['requirement']}: " + ", ".join(parts))
    return "\n".join(lines)


# About people only: a role, an interview, a must-have or someone "open to relocating" can be still open too.
_STILL_OPEN = (
    r"\b(?:(?:who(?:'s)?|many|candidates?|people|applicants?|ones|any(?:one|body)|and|but)\s+(?:is\s+|are\s+)?|"
    + "".join(rf"(?<!\b{w} )" for w in (
        "what", "it", "that", "this", "role", "roles", "job", "jobs", "position", "positions", "opening", "openings", "search", "searches",
        "interview", "interviews", "question", "questions", "requirement", "requirements", "haves", "have", "offer", "offers"))
    + r"(?:is|are)\s+)still open\b(?! (?:to|for|about|on)\b)"
)

# "Who is on hold?" asks for a lane's people, not for a ranking.
LANE_PATTERNS: tuple[tuple[str | None, re.Pattern[str]], ...] = tuple(
    (lane, re.compile(p, re.I)) for lane, p in (
        ("held", r"\b(?:on hold|parked)\b"),
        ("5", _STILL_OPEN),
        ("3", r"\b(?:not progressing|rejected|declined|set aside|ruled out|weakest|not a (?:fit|match))\b"),
        ("4", r"\b(?:needs? (?:my|your|a) (?:review|decision)|to review|(?:await|wait)\w* (?:(?:for|on) )?(?:me|my review|my decision))\b"),
        ("2", r"\b(?:needs? (?:a )?(?:question|screening)\w*|questions? answered|waiting (?:for|on) an? answer)\b"),
        ("1", r"\b(?:shortlisted|(?:on|in) (?:the|my|our) shortlist)\b"),
        (None, r"\b(?:unread|(?:not|haven'?t|hasn'?t) (?:yet )?(?:been )?(?:read|processed)|still (?:being )?(?:read|process)\w*)\b"),
    )
)


YOURS_PATTERN = re.compile(
    r"\b(?:have|did|had)\s+(?:i|we)\s+(?:\w+ly\s+)?(?P<a>\w+)|\b(?:i|we)(?:'ve|\s+have)?\s+(?:already\s+)?(?P<b>rejected|declined|shortlisted|advanced|held|put)\b",
    re.IGNORECASE)
_YOUR_VERB = {"reject": "3", "declin": "3", "shortlist": "1", "advanc": "1", "held": "5", "hold": "5", "put": "5"}
YOURS_LABEL = {"1": "shortlisted by you", "3": "marked not progressing by you", "5": "put on hold by you"}


def yours_asked(query: str) -> str | None:
    """The lane of "who have I rejected?": the recruiter's own decisions."""
    m = YOURS_PATTERN.search(query or "")
    verb = (m.group("a") or m.group("b") or "").lower() if m else ""
    return next((lane for stem, lane in _YOUR_VERB.items() if verb.startswith(stem)), None)


_RANKS = re.compile(
    r"\b(?:strong\w*|best|top|rank\w*|recommend\w*|shortlist\w*|hire|fit|fits|good|great|qualif\w*|ready|promising|suitable|leading|"
    r"should (?:i|we) (?:interview|speak|talk|meet|call|prioriti[sz]e|start with|focus on|see)|stand ?out|closest|weak\w*|finalists?|front[- ]?runners?|all (?:the )?candidates|(?:list|show)(?: me)? (?:the |all )*(?:candidates|people|applicants|everyone))\b",
    re.IGNORECASE)


# "3 names to pitch", "two people to send the client": the strongest, with a reason each.
_TO_PITCH = re.compile(
    r"\b(?:names?|people|candidates?|profiles?|ones?|(?:who|whom)\b[^?]{0,20}?)\s+(?:to|i can|we can|should (?:i|we))\s+(?:pitch|put forward|present|submit)\b", re.I)


def asks_to_rank(query: str) -> bool:
    return bool(_RANKS.search(query or "") or _TO_PITCH.search(query or ""))


def asks_whom_to_pitch(query: str) -> bool:
    return bool(_TO_PITCH.search(query or ""))


def lane_asked(query: str) -> tuple[bool, str | None]:
    """(whether one lane was asked for, which)."""
    hits = [lane for lane, rx in LANE_PATTERNS if rx.search(query or "")]
    return (True, hits[0]) if len(hits) == 1 else (False, None)


def compose_lane(
    evaluations: list[_Evaluation], lane: str | None, *, total: int, limit: int = 10, label: str | None = None,
) -> str:
    n, label = len(evaluations), label or LANE_LABEL[lane]
    if not n:
        return f"None of the {total} candidates is in this group: {label}."
    said = f"{'is' if n == 1 else 'are'} {label}" if label != LANE_LABEL[lane] else counted(lane, n)
    lines = [f"{n} of {total} {'candidate' if total == 1 else 'candidates'} {said}."]
    lines += [f"- {describe(e)}" if e.judgments else f"- {_name(e)}" for e in evaluations[:limit]]
    if n > limit:
        lines.append(f"{n - limit} more in the Candidates tab.")
    return "\n".join(lines)


_WORD_N = {"two": 2, "three": 3, "four": 4, "five": 5, "ten": 10}


def top_n(query: str, default: int = 3) -> int:
    """How many were asked for ("top 5"), up to ten."""
    count = r"(\d{1,2}|two|three|four|five|ten)"
    m = re.search(rf"\b(?:top|best|strongest)\s+{count}\b", query or "", re.I) or (
        re.search(rf"\b{count}\s+(?:names|people|candidates|profiles)\b", query or "", re.I) if asks_whom_to_pitch(query) else None)
    if not m:
        return default
    n = _WORD_N.get(m.group(1).lower()) or int(m.group(1))
    return max(1, min(n, 10))
