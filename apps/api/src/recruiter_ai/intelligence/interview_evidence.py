"""G1: what an interview may add to a judgment, decided by rule (D68, D75-D77).

Two sources, kept apart:

- ``interview``: the candidate's own words in a transcript a recruiter asked to
  have read (D37). Each quote is verified again here, word for word, against
  the turns of the speaker the recruiter named. Anything else is dropped.
- ``interviewer``: an interviewer's written note on a rating. A person's view,
  never the candidate's words. A rating alone is a number and adds nothing
  (D75); the note must say what the candidate did.

A quote counts only when it has content: it says what was done (first person,
a past action), and is not hedged ("I think", "a bit", "mostly"), a wish, or a
self-rating ("I'm great at it"). Tone, fluency and confidence are never read.

What the interview may then change (D77), applied after the judge and the
existing contracts (judgment_contracts.py), requirement by requirement:

- raise: an open requirement (unknown, not assessable, adjacent, partly shown)
  may become shown when the judge says so and an interview quote with content
  supports it;
- contradict: only the candidate's own verbatim denial, the D36 standard, not
  hedged or qualified ("I would not say I led it" is not a denial), and only
  where nothing shows the requirement;
- disagree: when one source shows what another denies, neither wins. The
  requirement is "not established", both quotes are kept with their sources,
  and a must-have sends the candidate to a recruiter (eligibility.py);
- everything else keeps the judgment it had. A vague or weak answer leaves a
  requirement where it was: missing is not negative.

Pure: no I/O, no model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from recruiter_ai.domain.enums import EvidenceState
from recruiter_ai.intelligence.eligibility import SOURCES_DISAGREE
from recruiter_ai.intelligence.judgment_contracts import DENIAL
from recruiter_ai.intelligence.verifier import normalize_whitespace, verify_span

INTERVIEW_EVIDENCE_VERSION = "iv-v1"
INTERVIEW = "interview"
INTERVIEWER = "interviewer"
EVIDENCE_TYPE = "interview"
TIMELINE_TITLE = "Read again after the interview"

__all__ = [
    "EVIDENCE_TYPE", "INTERVIEW", "INTERVIEWER", "INTERVIEW_EVIDENCE_VERSION", "SOURCES_DISAGREE", "TIMELINE_TITLE",
    "Outcome", "Proposal", "apply_interview_rules", "firmly_denies", "from_brief", "from_feedback", "has_content",
    "source_label",
]

_SUPPORTED = EvidenceState.SUPPORTED.value
_PARTIAL = EvidenceState.PARTIALLY_SUPPORTED.value
_CONTRADICTED = EvidenceState.CONTRADICTED.value
_SHOWS = {_SUPPORTED, _PARTIAL}
_AGAINST = {_CONTRADICTED, EvidenceState.ABSENT.value}
_OPEN = {EvidenceState.UNKNOWN.value, EvidenceState.NOT_ASSESSABLE.value, EvidenceState.ADJACENT.value, None}
_RANK = {None: 0, EvidenceState.NOT_ASSESSABLE.value: 0, EvidenceState.UNKNOWN.value: 0, EvidenceState.ADJACENT.value: 1,
         _PARTIAL: 2, _SUPPORTED: 3}
MIN_WORDS = 6
QUOTE_CHARS = 160

_HEDGE = re.compile(
    r"\b(?:i think|i guess|i believe|i suppose|maybe|probably|perhaps|sort of|kind of|a bit|a little|somewhat|mostly|"
    r"here and there|not sure|some exposure|familiar with|played (?:around )?with|dabbled|tried out|read(?:ing)? about|"
    r"heard (?:of|about)|watched|if i remember)\b", re.IGNORECASE)
# Saying how good you are is not saying what you did (D77; never tone or confidence).
_SELF_RATING = re.compile(
    r"\b(?:i['’]m|i am)\s+(?:\w+\s+){0,3}?(?:confident|great|good|expert|an expert|strong|comfortable|fluent|proficient|"
    r"the best|one of the best|a fast learner|a quick learner|passionate|very experienced)\b|"
    r"\bi (?:really )?know\b|\bi understand\b|\bmy strongest\b|\binside out\b|\bvery confident\b", re.IGNORECASE)
_WISH = re.compile(r"\b(?:would|could|might|will|plan(?:ning)? to|want(?:ed)? to|hope|going to|i['’]d|i['’]ll|if i)\b",
                   re.IGNORECASE)
_IRREGULAR = (
    "ran|built|led|wrote|rewrote|made|cut|took|drove|set up|split|found|shipped|grew|won|sold|did|brought|held|gave|"
    "kept|chose|began|rebuilt|spent|taught|broke|fought|sent|bought|caught|dug|fed|hid|hit|let|lit|put|rode|"
    "rose|shut|sought|spoke|stood|struck|swept|threw|told|tore|undertook|withdrew|oversaw|overhauled|rolled out")
# Adjectives and feelings that end in -ed and say nothing about an act.
_NOT_AN_ACT = {
    "need", "needed", "speed", "seed", "feed", "indeed", "proceed", "exceed", "succeed", "embed", "seemed", "impressed",
    "liked", "interested", "excited", "wanted", "tired", "skilled", "talented", "motivated", "experienced", "detailed",
    "advanced", "based", "focused", "required", "related", "qualified", "organized", "organised", "dedicated", "used to",
    "supposed", "allowed", "asked", "expected", "involved", "exposed", "concerned", "confused", "bored", "scared",
    "deed", "heed", "reed", "weed", "sled",
}
# A regular past verb: two letters or more before "-ed", so "used" and "aimed"
# count ("used" would be missed with three). "Used to" is a habit, not
# an act: it is taken out before looking for one.
_ED = re.compile(r"\b([a-z]{2,}ed)\b", re.IGNORECASE)
_PAST = re.compile(rf"\b(?:{_IRREGULAR})\b", re.IGNORECASE)
_FIRST_PERSON_ACT = re.compile(rf"\b(?:i|we)\b(?:\s+[\w'’-]+){{0,3}}?\s+(?:{_IRREGULAR}|[a-z]{{2,}}ed)\b", re.IGNORECASE)
_USED_TO = re.compile(r"\bused to\b", re.IGNORECASE)
_ASIDE = re.compile(r"\([^)]*(?:\)|$)|\[[^\]]*(?:\]|$)")


def _acts(text: str) -> bool:
    if _PAST.search(text):
        return True
    return any(m.group(1).lower() not in _NOT_AN_ACT for m in _ED.finditer(text))


def has_content(quote: str | None, *, speaker: str = INTERVIEW) -> bool:
    """Whether a quote says what was done. ``speaker`` is ``interview`` for the
    candidate's own words (first person) or ``interviewer`` for a note about them."""
    words = normalize_whitespace(quote or "")
    if len(words.split()) < MIN_WORDS or _HEDGE.search(words) or _SELF_RATING.search(words) or _WISH.search(words):
        return False
    words = _USED_TO.sub(" ", words)
    if speaker == INTERVIEW:
        return any(_acts(m.group(0)) for m in _FIRST_PERSON_ACT.finditer(words))
    return _acts(words)


def _denies(quote: str) -> bool:
    return bool(DENIAL.search(_ASIDE.sub(" ", quote or "")))


# "Would", "could", "might", "may": a view or a hypothetical, not a statement of fact.
_MODAL = re.compile(r"\b(?:would|could|might|may)\b", re.IGNORECASE)


def firmly_denies(quote: str) -> bool:
    """The candidate denies it in so many words (D36), and does not hedge or qualify
    it (D77: hedging is not a denial). "I haven't used Go at work" is a
    denial; "I would not say I led it" and "we did not get many visits, so I would
    mostly guess" are not: an unclear answer must never lower someone to "not a match"."""
    text = _ASIDE.sub(" ", quote or "")
    return _denies(text) and not _HEDGE.search(text) and not _MODAL.search(text)


def source_label(source_type: str | None, *, interviewer: str | None = None) -> str:
    """Where a line of evidence came from, in the recruiter's words."""
    if source_type == INTERVIEW:
        return "From the interview"
    if source_type == INTERVIEWER:
        return f"{interviewer}'s note" if interviewer else "Interviewer's note"
    if source_type == "screening":
        return "From their answer"
    return "From the resume"


def short(quote: str) -> str:
    q = normalize_whitespace(quote)
    return q if len(q) <= QUOTE_CHARS else q[:QUOTE_CHARS - 1].rstrip() + "…"


# ───────────────────────────────────────────────────────────── proposals


@dataclass(frozen=True)
class Proposal:
    """A verified line, ready to be stored as CandidateEvidence."""

    requirement_id: UUID
    source_type: str  # interview | interviewer
    source_id: UUID
    verbatim_text: str
    state: str  # supported | contradicted
    locator: dict[str, Any]


def counts(stance: str | None, quote: str) -> bool:
    """Whether one of the candidate's brief quotes may change a requirement on its
    own: a "shows" that says what was done, or a "denies" that denies it firmly.
    `apply_interview_rules` uses the same tests to raise and to contradict. A
    qualified negative is still kept as a quote by `from_brief`: on its own it is
    "discussed, not shown"; against a resume that shows the requirement it flags a
    disagreement for the recruiter, as G1 was built (pending D81)."""
    return (stance == "shows" and has_content(quote)) or (stance == "denies" and firmly_denies(quote))


def rating_counts(rating: Any, note: str | None) -> bool:
    """D75: whether an interviewer's rating says anything about a requirement.
    Only through a written note: one that says what the candidate did (3–4), or
    says in words what is missing (1–2). The same test `from_feedback` applies."""
    note = (note or "").strip()
    if not note or not isinstance(rating, int) or isinstance(rating, bool):
        return False
    return has_content(note, speaker=INTERVIEWER) if rating >= 3 else _denies(note)


def discussed_not_shown(said: list[dict[str, Any]]) -> bool:
    """D77 addition 1: the interview covered the requirement (the brief kept at
    least one of the candidate's own verified words about it) and none of them
    counts. With no such quote nobody can tell it was discussed: False."""
    return bool(said) and not any(counts(q.get("stance"), q.get("quote") or "") for q in said)


def from_brief(content: dict[str, Any], *, turns: list[Any], speaker: str, requirement_ids: dict[str, UUID],
               note_id: UUID, brief_id: UUID) -> tuple[list[Proposal], list[dict[str, Any]]]:
    """The brief's kept quotes, verified again against the candidate's own turns.

    ``requirement_ids`` maps the brief's requirement id (as stored) to the id
    the judgment is kept under. Returns (proposals, rejected with reasons)."""
    from recruiter_ai.intelligence.segmentation import locate_span

    proposals: list[Proposal] = []
    rejected: list[dict[str, Any]] = []
    own = [t for t in turns if t.speaker == speaker]
    for row in content.get("requirements") or []:
        rid = requirement_ids.get(str(row.get("requirement_id")))
        for said in row.get("said") or []:
            quote, stance = (said.get("quote") or "").strip(), said.get("stance")
            why = None
            turn = next((t for t in own if t.index == said.get("turn") and verify_span(quote, t.text)), None) \
                or next((t for t in own if verify_span(quote, t.text)), None)
            if rid is None:
                why = "not a requirement of this reading"
            elif turn is None:
                why = "not found in the candidate's own words"
            elif stance == "shows" and not has_content(quote):
                why = "says nothing about what was done"
            elif stance == "denies" and not _denies(quote):
                why = "does not deny it in words"
            elif stance not in ("shows", "denies"):
                why = "mentioned only"
            if why:
                rejected.append({"requirement": row.get("name"), "quote": quote[:300], "why": why})
                continue
            at = locate_span(turn.text, quote)
            proposals.append(Proposal(
                requirement_id=rid, source_type=INTERVIEW, source_id=note_id, verbatim_text=quote,
                state=_SUPPORTED if stance == "shows" else _CONTRADICTED,
                locator={"note_id": str(note_id), "brief_id": str(brief_id), "turn": turn.index,
                         "start": at.start if at else None, "end": at.end if at else None,
                         "match": at.match if at else None}))
    return proposals, rejected


def from_feedback(feedback: Any, *, requirement_ids: dict[str, UUID]) -> tuple[list[Proposal], list[dict[str, Any]]]:
    """An interviewer's written notes, rating by rating (D75). A rating with no
    note, or a note that says nothing about what the candidate did, adds nothing.
    A low rating's note that denies the requirement is kept as their view: it can
    flag a disagreement with the resume, never contradict on its own (D77)."""
    proposals: list[Proposal] = []
    rejected: list[dict[str, Any]] = []
    for r in feedback.ratings or []:
        note, rating = (r.get("note") or "").strip(), r.get("rating")
        rid = requirement_ids.get(str(r.get("requirement_id")))
        why = None
        if rid is None:
            why = "not a requirement of this reading"
        elif not isinstance(rating, int) or isinstance(rating, bool):
            why = "no rating"
        elif not note:
            why = "a rating with no written note"
        elif not verify_span(note, r.get("note") or ""):
            why = "not found in the interviewer's note"
        elif rating >= 3 and not has_content(note, speaker=INTERVIEWER):
            why = "says nothing about what the candidate did"
        elif rating <= 2 and not _denies(note):
            why = "a low rating whose note does not say what is missing"
        if why:
            rejected.append({"requirement": r.get("name"), "quote": note[:300], "why": why})
            continue
        proposals.append(Proposal(
            requirement_id=rid, source_type=INTERVIEWER, source_id=feedback.id, verbatim_text=note,
            state=_SUPPORTED if rating >= 3 else _CONTRADICTED,
            locator={"feedback_id": str(feedback.id), "interviewer": feedback.interviewer_name, "rating": rating,
                     "start": 0, "end": len(note), "match": "exact"}))
    return proposals, rejected


# ──────────────────────────────────────────────────────────────── the rules


@dataclass
class Outcome:
    """What one requirement becomes after an interview. ``kind`` is one of
    raised, contradicted, conflict, kept (kept: the prior judgment stands)."""

    kind: str
    state: str | None = None
    reason: str = ""
    unknowns: list[dict[str, Any]] = field(default_factory=list)
    contradictions: list[dict[str, Any]] = field(default_factory=list)
    quotes: list[Any] = field(default_factory=list)  # the rows the change rests on, in reading order


def _side(row: Any) -> dict[str, Any]:
    out = {"type": SOURCES_DISAGREE, "source": row.source_type, "text": row.verbatim_text, "evidence_id": str(row.id)}
    if row.source_type == INTERVIEWER:
        out["interviewer"] = (row.source_locator or {}).get("interviewer")
    return out


def _conflict(name: str, first: Any, second: Any) -> Outcome:
    return Outcome(
        kind="conflict", state=EvidenceState.UNKNOWN.value,
        reason=(f"The sources disagree on {name}: {source_label(first.source_type).lower()} “{short(first.verbatim_text)}”, "
                f"{source_label(second.source_type).lower()} “{short(second.verbatim_text)}”. Neither is taken over the "
                "other; a recruiter decides."),
        unknowns=[{"text": f"The sources disagree on {name}; a recruiter should settle it."}],
        contradictions=[_side(first), _side(second)], quotes=[first, second])


def apply_interview_rules(*, name: str, prior_state: str | None, judged: Any, interview_rows: list[Any],
                          other_rows: list[Any]) -> Outcome:
    """Decide what one requirement becomes (D77).

    ``judged``: the new judgment after the judge, the contracts and the second
    reading (state, reason, unknowns, contradictions). ``interview_rows``: the
    verified interview and interviewer evidence for this requirement.
    ``other_rows``: the verified resume and screening evidence the prior
    judgment rested on."""
    verified = [r for r in interview_rows if r.verified]
    shows = [r for r in verified if r.state == _SUPPORTED]
    denies = [r for r in verified if r.state == _CONTRADICTED and r.source_type == INTERVIEW and _denies(r.verbatim_text)]
    doubts = [r for r in verified if r.state == _CONTRADICTED and r.source_type == INTERVIEWER]
    before_shows = [r for r in other_rows if r.verified and r.state in _SHOWS]
    before_against = [r for r in other_rows if r.verified and r.state in _AGAINST]

    # Rule 4: one source shows what another denies. Neither wins.
    if prior_state in _SHOWS and (denies or doubts):
        return _conflict(name, before_shows[0] if before_shows else (denies or doubts)[0], (denies or doubts)[0])
    if prior_state in _AGAINST and shows:
        return _conflict(name, before_against[0] if before_against else shows[0], shows[0])
    if shows and denies:
        return _conflict(name, shows[0], denies[0])

    state = judged.state.value if hasattr(judged.state, "value") else str(judged.state)
    # Raise: only with an interview quote that has content behind it.
    if state in _SHOWS and shows and _RANK.get(state, 0) > _RANK.get(prior_state, 0):
        return Outcome(kind="raised", state=state, reason=judged.reason, unknowns=list(judged.unknowns or []),
                       contradictions=list(judged.contradictions or []), quotes=shows)
    # Rule 3: lower only by the candidate's own verbatim denial, where nothing showed it.
    # A hedged or qualified negative never lowers anything (D77).
    firm = [r for r in denies if firmly_denies(r.verbatim_text)]
    if state == _CONTRADICTED and firm and prior_state in _OPEN:
        return Outcome(kind="contradicted", state=state, reason=judged.reason, unknowns=list(judged.unknowns or []),
                       contradictions=list(judged.contradictions or []), quotes=firm)
    # Anything else (no change, a lower state without a denial, an interviewer's
    # doubt about something nobody showed): the prior judgment stands.
    return Outcome(kind="kept")
