"""AI-9: explanations grounded in data, not in fluent prose.

The recruiter-facing "why" for a Twin decision is composed deterministically
from what the pipeline actually established: the outcome, the eligibility
reason, which must-haves are supported, not yet established, or contradicted,
and how the candidate's function relates to the role. The model's own summary
is appended as a short, labelled note only when it passes deterministic
checks: it may not call an unestablished requirement missing, and it may not
argue for an outcome the deterministic decision did not reach. Otherwise it is
dropped, and the drop is recorded.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from recruiter_ai.intelligence.pronouns import neutral

EXPLANATION_VERSION = "expl-v1"
MAX_NOTE_CHARS = 400

_OUTCOME = {
    "1": "Recommended for the shortlist",
    "2": "Needs a question answered before a decision",
    # The Twin's view, not a decision: "not progressing" is the recruiter's word.
    "3": "Not a match on the evidence",
    "4": "Needs your review",
    # D95: "On hold" is the recruiter's decision, never the Twin's read.
    "5": "Still open",
}

_SUPPORTED = {"supported"}
_PARTIAL = {"partially_supported", "adjacent"}
_UNKNOWN = {"unknown", "not_assessable"}
_NEGATIVE = {"absent", "contradicted"}

# Wording that calls something missing. Matched anywhere in the note: the
# model paraphrases ("no K8s experience", "not mentioned, a red flag"), so a
# check keyed on the requirement's exact name let most of these through.
_LACK = re.compile(
    r"\b(lacks?|lacking|missing|without|absent|absence of|red flags?|gaps? in|"
    r"no (?:[\w.+#-]+ ){0,2}(?:experience|evidence|background|knowledge|sign|mention|indication|exposure|track record|history)|"
    r"not (?:mentioned|listed|shown|demonstrated|evident|present)|isn't (?:mentioned|listed|shown)|"
    r"(?:does|did) not (?:have|show|mention|demonstrate|list)|(?:doesn't|didn't) (?:have|show|mention|demonstrate|list)|"
    r"has not|hasn't|never (?:worked|used|held|led))\b",
    re.IGNORECASE,
)
_NEGATIVE_VERDICT = re.compile(
    r"\b(reject\w*|not (?:a |an )?(?:strong |good |great |clear |real )?(?:fit|match)|unqualified|not qualified|"
    r"under-?qualified|should not (?:be )?(?:advanced|considered|shortlisted|progressed)|(?:poor|weak|bad) (?:fit|match)|"
    r"not (?:suitable|recommended)|unsuitable|pass on)\b",
    re.IGNORECASE,
)
_POSITIVE_VERDICT = re.compile(
    r"\b((?:strong|solid|good|great|excellent|ideal|perfect|clear|top) (?:fit|match|candidate|hire|choice)|"
    r"recommend (?:advancing|hiring|moving forward|shortlisting)|(?:advance|move) (?:them |him |her )?(?:to|forward)|"
    r"should be (?:advanced|shortlisted|hired|interviewed|moved forward)|shortlist (?:them|him|her))\b",
    re.IGNORECASE,
)


# Audit notes the pipeline appends to a reason. They stay on record and are
# never read out to a recruiter.
_AUDIT_NOTE = re.compile(r"\s*\[(?:Downgraded from|Not held against the candidate:).*?\](?=\s|$)", re.DOTALL)
_REPEATED = re.compile(r"\s*Must-have requirement '[^']*' is (?:contradicted by evidence|absent from candidate profile)\.")
_VERDICT_WORD = re.compile(r"\b(?:in)?eligib(?:le|ility)\b", re.IGNORECASE)


# The Twin speaks for itself (partner-ready brief, A1b). Rows written before
# 2026-12-20 describe it in the third person; they are read out in the first
# person, so old and new history sound the same. Exact sentences first, then a
# few narrow rewrites; nothing stored is changed.
_LEGACY_WHY = {
    "The Twin reviewed the candidate's background.": "I read their background.",
    "The Twin reviewed the candidate against the confirmed requirements.": "I read them against the confirmed requirements.",
    "The Twin identified important unresolved details and planned a screening session.":
        "I found details the resume leaves unclear and planned one screening question.",
    "The Twin opened an investigation to resolve the uncertainty.": "I started screening to settle what the resume leaves unclear.",
    "The Twin prepared a targeted question to resolve the uncertainty.":
        "I drafted one question to settle it. Nothing is sent until you approve it.",
    "The Twin extracted verified evidence from the candidate's response.": "I took verified evidence from their answer.",
    "You added their resume. Recruiter AI is reading it now.": "You added their resume. I'm reading it now.",
    "The screening question will not be sent until a recruiter approves it.": "Nothing is sent until you approve it.",
}
_LEGACY_REWRITES = (
    (re.compile(r"\bThe Twin missed:"), "What I missed:"),
    (re.compile(r"\basked the Twin to re-assess\b"), "asked me to read them again"),
    (re.compile(r"\b[Tt]he Twin is\b"), "I'm"),
    (re.compile(r"\bRecruiter AI is reading\b"), "I'm reading"),
    (re.compile(r"\b[Yy]our Twin is\b"), "I'm"),
    (re.compile(r"\b[Tt]he Twin will\b"), "I'll"),
    (re.compile(r"\b[Yy]our Twin hasn't\b"), "I haven't"),
    (re.compile(r"\b[Tt]he Twin (?:does not|doesn't)\b"), "I don't"),
    (re.compile(r"\b[Tt]he Twin (?:could not|couldn't)\b"), "I couldn't"),
    (re.compile(r"\b[Tt]he Twin (?:cannot|can't)\b"), "I can't"),
    (re.compile(r"\b[Tt]he Twin was\b"), "I was"),
    (re.compile(r"\bThe Twin (prepared|reviewed|opened|identified|extracted|read|drafted|found|asked|sent)\b"), r"I \1"),
)


# D95: reads saved before 2026-12-25 call the Twin's own "Still open" "On hold".
# Only the Twin's fixed sentences match, never a reason the recruiter wrote.
_OLD_ON_HOLD = re.compile(
    r"(?<!\S)On hold\.(?= (?:Not met, going|Contradicted by the resume:|Judged absent:|Shown in |Partly shown:|Not established either way:|Background \(|The candidate's function ))"
    r"|(?<=[“])On hold(?=”)"
)


def first_person(text: str) -> str:
    """A stored sentence about the Twin, said by the Twin."""
    if text in _LEGACY_WHY:
        return _LEGACY_WHY[text]
    for pattern, repl in _LEGACY_REWRITES:
        text = pattern.sub(repl, text)
    return text


def readable(reason: str | None) -> str:
    """A stored reason as a recruiter should read it, however long ago it was written."""
    text = first_person(_AUDIT_NOTE.sub("", reason or "").strip())
    if text.startswith('{"event_type"'):  # older events stored their data here, not a sentence
        return "I read them against the confirmed requirements."
    text = text.replace("Not progressing on the evidence.", "Not a match on the evidence.")
    text = _OLD_ON_HOLD.sub(lambda m: m.group(0).replace("On hold", "Still open"), text)
    # "Contradicted by the resume" is how earlier readings were written.
    if any(p in text for p in ("Not met, going by the resume:", "Contradicted by the resume:", "Judged absent:")):
        text = _REPEATED.sub("", text)
    note_at = text.find("Twin's note:")
    if note_at >= 0 and _VERDICT_WORD.search(text[note_at:]):
        text = text[:note_at]
    return text.strip()


def credit_answers(text: str | None, from_answers: Collection[str]) -> str | None:
    """An older read that credited the resume with what only an answer showed, put right."""
    lead = "Shown in the resume: "
    if not text or lead not in text:
        return text
    before, rest = text.split(lead, 1)
    moved = []
    for name in from_answers:
        m = re.match(rf"((?:[^:]*, )?){re.escape(name)}(, |\.(?=\s|$))", rest)
        if not m:
            continue
        kept = m.group(1) if m.group(2) == ", " else (m.group(1).removesuffix(", ") + "." if m.group(1) else "")
        rest = kept + rest[m.end():]
        moved.append(name)
    if not moved:
        return text
    resume = "" if not rest or rest[0].isspace() else lead
    return f"{before}Shown in their answer: {', '.join(moved)}. {resume}{rest.lstrip()}".strip()


def outcome_label(lane: str) -> str:
    """The recruiter-facing name of a lane's outcome."""
    return _OUTCOME.get(lane, "Assessed")


@dataclass(frozen=True)
class Explanation:
    text: str
    note_kept: bool
    note_dropped_reason: str | None


def _names(items: list[str]) -> str:
    return ", ".join(items) if items else ""


def compose_explanation(
    *,
    lane: str,
    eligibility_reason: str,
    must_haves: list[tuple[str, str | None]],  # (requirement name, judged state or None)
    function_state: dict[str, Any],
    from_answers: Collection[str] = (),  # must-haves only the candidate's answers support
) -> str:
    supported = [n for n, s in must_haves if s in _SUPPORTED and n not in from_answers]
    answered = [n for n, s in must_haves if s in _SUPPORTED and n in from_answers]
    partial = [n for n, s in must_haves if s in _PARTIAL]
    unknown = [n for n, s in must_haves if s is None or s in _UNKNOWN]
    absent = [n for n, s in must_haves if s == "absent"]
    contradicted = [n for n, s in must_haves if s == "contradicted"]

    parts = [f"{_OUTCOME.get(lane, 'Assessed')}."]
    if contradicted:
        parts.append(f"Not met, going by the resume: {_names(contradicted)}.")
    if absent:
        parts.append(f"Judged absent: {_names(absent)}.")
    if supported:
        parts.append(f"Shown in the resume: {_names(supported)}.")
    if answered:
        parts.append(f"Shown in their answer: {_names(answered)}.")
    if partial:
        parts.append(f"Partly shown: {_names(partial)}.")
    if unknown:
        parts.append(f"Not established either way: {_names(unknown)}.")
    match = str(function_state.get("function_match") or "")
    cand, role = function_state.get("candidate_function"), function_state.get("target_function")
    if match == "known_mismatch":
        parts.append(f"Background ({cand}) differs from the role ({role}); that alone never rules anyone out.")
    elif match == "uncertain":
        parts.append(f"Background ({cand}) is close to but not the same as the role ({role or 'unspecified'}).")
    elif match == "unknown":
        parts.append("The candidate's function could not be established from verified job titles.")
    # Lanes 1, 2 and 4 are fully explained above; for "not progressing" and
    # "still open" the deterministic eligibility rule is the reason, so state it.
    # When the list above already names the must-have that failed, once is enough.
    if eligibility_reason and (lane in ("3", "5") or not must_haves) and not (contradicted or absent):
        parts.append(eligibility_reason.strip())
    return " ".join(p for p in parts if p)


def calls_missing(text: str | None, negative_names: list[str]) -> bool:
    """True when a sentence calls something missing, lacking or a red flag
    without naming a requirement that was actually judged absent or
    contradicted (``negative_names``)."""
    names = [n.strip().lower() for n in negative_names if n and n.strip()]
    for sentence in re.split(r"(?<=[.!?;])\s+", (text or "").strip()):
        if _LACK.search(sentence) and not any(name in sentence.lower() for name in names):
            return True
    return False


def check_note(
    note: str | None,
    *,
    lane: str,
    must_haves: list[tuple[str, str | None]],
) -> str | None:
    """Return why the model's note must be dropped, or None if it may be shown.

    The deterministic explanation above it carries every fact; the note may
    add colour but must never call something missing that was not judged
    absent or contradicted, nor argue for an outcome the decision did not reach.
    """
    text = (note or "").strip()
    if not text:
        return "empty"
    if len(text) > MAX_NOTE_CHARS:
        return "too long"
    if _VERDICT_WORD.search(text):
        return "calls someone eligible or ineligible; who goes forward is the recruiter's decision"
    negative_names = [n for n, s in must_haves if s in _NEGATIVE and n]
    if calls_missing(text, negative_names):
        low = text.lower()
        for name, state in must_haves:
            if state not in _NEGATIVE and name and name.strip().lower() in low:
                return f"calls '{name}' missing, but it is {state or 'not judged'}"
        return "calls something missing that was not judged absent or contradicted"
    negative = _NEGATIVE_VERDICT.search(text)
    if negative and lane != "3":
        return "argues against the candidate, which the decision did not reach"
    if not negative and _POSITIVE_VERDICT.search(text) and lane != "1":
        return "argues for advancing, which the decision did not reach"
    return None


def explain(
    *,
    lane: str,
    eligibility_reason: str,
    must_haves: list[tuple[str, str | None]],
    function_state: dict[str, Any],
    model_note: str | None,
    from_answers: Collection[str] = (),
) -> Explanation:
    text = compose_explanation(
        lane=lane, eligibility_reason=eligibility_reason, must_haves=must_haves, function_state=function_state,
        from_answers=from_answers,
    )
    dropped = check_note(model_note, lane=lane, must_haves=must_haves)
    if dropped is None:
        return Explanation(f"{text} Twin's note: {neutral(model_note.strip())}", True, None)
    return Explanation(text, False, dropped)
