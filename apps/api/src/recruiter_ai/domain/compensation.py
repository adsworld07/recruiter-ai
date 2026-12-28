"""Current pay, expected pay and notice period: what was stated, and where.

The stored keys keep their first names (current_ctc, expected_ctc); every label says pay.

Kept in the words used (a resume's line, a spreadsheet cell, the recruiter's
note) and never worked out. Nothing here reaches evidence, eligibility or a
lane: pay never affects whether someone matches a role.

    {"current_ctc": {"text": "18 LPA", "source": "resume", "quote": "Current CTC: 18 LPA", "start": 212}}
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select

if TYPE_CHECKING:
    from recruiter_ai.domain.models.candidate import Candidate

FIELDS: dict[str, str] = {
    "current_ctc": "Current pay",
    "expected_ctc": "Expected pay",
    "notice_period": "Notice period",
}
MAX_LENGTH = 80
SOURCE_LABELS = {
    "resume": "From the resume",
    "spreadsheet": "From the spreadsheet you imported",
    "recruiter": "Entered by your team",
}
# Set once a resume has been looked at, so it is looked at once.
# The number goes up when the reading improves, so people already read are read again.
READ = "resume_read_5"
# Pay a resume states without saying whether it is current or expected.
MENTIONED = "mentioned"

_PAY = r"(?:ctc|salary|compensation|package|remuneration)"
_KIND = r"(?:(?:annual|fixed|base|gross)\s+){0,2}"
# A currency before the figure, and one that may follow it ("95.000 €", "80k EUR").
_CURRENCY = r"(?:rs\.?|inr|₹|£|gbp|€|eur|\$|usd)"
_AFTER = r"(?:£|€|(?:gbp|eur|euros?|usd|inr|pounds?)\b)"
# 85,000 · 18.5 · 95.000 · 95 000 (a space only between groups of three digits)
_FIGURE = r"(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?!\d)|\d[\d,]*(?:\.\d{3})*(?:[.,]\d+)?)"
_ONE = rf"(?:{_CURRENCY}\s*)?{_FIGURE}(?:\s?k\b)?(?:\s?{_AFTER})?"
_AMOUNT = (
    rf"{_ONE}(?:\s*(?:-|–|to)\s*{_ONE})?"
    r"(?:\s*(?:lpa|lakhs?|lacs?|l|crores?|cr)\b)?"
    r"(?:\s*(?:p\.\s?a\.?|pa\b|p\.\s?m\.?|(?:per|an?)\s+(?:annum|year|month)\b|/\s?(?:year|yr|month)|annually))?"
)
_OPEN = r"negotiable|as per (?:company|industry|market) (?:standards?|norms?)|open to discuss(?:ion)?"
_LEAD = r"(?:\s*\([^)\n]{0,24}\))?\s*(?:(?:is|[:=\-–—|])\s*){0,2}"
_COUNTED = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eight": 8, "twelve": 12}
_COUNT = rf"(?:\d{{1,3}}|(?:{'|'.join(_COUNTED)})\b)"
_DAYS = rf"{_COUNT}\s*(?:(?:-|–|to)\s*{_COUNT}\s*)?(?:days?|weeks?|months?)"
# The start of a sentence, a line or a clause: "Expected 42 LPA", not "sales expected £42k".
_STARTS = r"(?:(?<![^\n.,;|•·(])|(?<=[\n.,;|•·(–—-][ \t]))"
_ENDS = (r"(?=[ \t]*(?:$|[\n.,;|•·()/+–—-]|(?:base|basic|fixed|gross|ote|plus|and|or|with|negotiable|package|salary|total|ctc)\b))")
# An amount that says it is money. A bare "40" never is.
_MONEY = (
    rf"(?:(?:{_CURRENCY}\s*)?{_FIGURE}(?:\s*(?:-|–|to)\s*{_FIGURE})?\s*(?:lpa|lakhs?|lacs?|l|crores?|cr)\b(?!-)"
    rf"|{_CURRENCY}\s*{_FIGURE}(?:\s?k\b)?(?:\s*(?:-|–|to)\s*{_ONE})?|{_FIGURE}(?:\s?k)?\s?{_AFTER})"
    r"(?:\s*(?:p\.\s?a\.?|pa\b|(?:per|an?)\s+(?:annum|year)\b|/\s?(?:year|yr)))?"
)
# "72k base": no currency, but the word after it says it is pay.
_BARE = rf"{_FIGURE}(?:\s?k)?(?:\s*(?:-|–|to)\s*{_FIGURE})?\s?k(?=\s+(?:base|basic|fixed|ote|{_PAY})\b(?!\s+(?:camp|of)\b))"
_ABOUT = rf"(?:(?:an?\s+)?(?:(?:base|basic|gross|fixed|total|annual|{_PAY})\s+){{0,3}}(?:(?:of|around|about|circa|at least|upwards of)\s+){{0,2}})"
_SERVING = r"(?:currently\s+)?serving\s+(?:my\s+|the\s+)?notice(?:\s+period)?[^\n|;.•]{0,50}"
_IMMEDIATE = r"immediate(?:ly)?(?:\s+(?:joiner|available|joining))?"

# Both figures in one plain sentence: "I'm on 29 LPA and would want 36". The second may leave its unit to the first.
_NOW_ON = rf"{_STARTS}(?:(?:(?:i\s+am|i['’]m)\s+)?(?:(?:now|currently)\s+)?(?:on|earning)|i\s+(?:currently\s+)?earn)\s+{_ABOUT}"
_AND_WANT = (r"\s*[,;]?\s*(?:(?:and|but)\s+)?(?:(?:(?:i\s+|i['’]d\s+|i\s+would\s+|would\s+)(?:need|want|expect|like|hope\s+for))"
             rf"|(?:(?:i\s+am|i['’]m)\s+)?(?:expecting|looking\s+for|seeking))\s+{_ABOUT}")

_RULES: dict[str, re.Pattern[str]] = {
    "current_ctc": re.compile(
        rf"\b(?:(?:current|present)\s+{_KIND}(?:{_PAY}|pay)|c\.?ctc){_LEAD}(?P<v>{_AMOUNT})"
        rf"|{_STARTS}(?:current|currently(?:\s+on)?){_LEAD}{_ABOUT}(?P<w>{_MONEY}){_ENDS}"
        rf"|{_NOW_ON}(?P<x>{_MONEY})(?={_AND_WANT}(?:{_MONEY}|{_FIGURE}){_ENDS})", re.I),
    "expected_ctc": re.compile(
        rf"\b(?:(?:expected|desired)\s+{_KIND}(?:{_PAY}|pay)|e\.?ctc|{_PAY}\s+expectations?){_LEAD}(?P<v>{_AMOUNT}|{_OPEN})"
        rf"|{_STARTS}(?:(?:(?:i\s+am|i['’]m)\s+)?(?:expected|expecting|looking\s+for|seeking)"
        rf"|(?:i|i['’]d|(?:i\s+)?would)\s+(?:need|want|expect|like|hope\s+for)){_LEAD}{_ABOUT}(?:(?P<w>{_MONEY}){_ENDS}|(?P<x>{_BARE}))"
        rf"|{_NOW_ON}{_MONEY}{_AND_WANT}(?P<y>{_MONEY}|{_FIGURE}){_ENDS}", re.I),
    "notice_period": re.compile(
        rf"\bnotice(?:\s+period)?{_LEAD}(?P<v>(?:{_DAYS}|{_SERVING}|{_IMMEDIATE}|nil|none)(?:\s*\(?\s*negotiable\s*\)?)?)"
        rf"|(?P<w>\b(?:{_SERVING}|immediate\s+joiner)\b)"
        rf"|{_STARTS}(?:(?:on|have)\s+)?(?P<x>{_DAYS})['’]?s?['’]?\s+notice(?:\s+period)?{_ENDS}"
        rf"|{_STARTS}(?:i\s+)?(?:can\s+(?:start|join)|available(?:\s+to\s+(?:start|join))?)\s+(?:in|within|after)\s+(?P<y>{_DAYS}){_ENDS}", re.I),
}
_PAY_WORD = rf"(?:base|basic|fixed|ote|on[- ]target\s+earnings|{_PAY})"
_SAID = rf"(?:{_PAY_WORD}{_LEAD}(?:of\s+)?{_MONEY}|{_MONEY}\s+{_PAY_WORD}\b)"
_MENTION = re.compile(rf"{_STARTS}{_SAID}(?:\s*(?:[,;/|+&]|and|plus)\s*{_SAID})*{_ENDS}", re.I)


def from_resume(text: str | None) -> dict[str, dict[str, Any]]:
    """Only what a line plainly labels. "CTC: 18 LPA" doesn't say whether it is
    current or expected, so it is left for the recruiter."""
    found: dict[str, dict[str, Any]] = {}
    text = text or ""
    for key, rule in _RULES.items():
        if (m := rule.search(text)) is None:
            continue
        value = next((v for v in m.groupdict().values() if v), "")
        end = m.start() + len(m.group(0).rstrip(" ,;"))
        found[key] = {"text": " ".join(value.split()).strip(" ,;")[:MAX_LENGTH], "source": "resume",
                      "quote": text[m.start():end], "start": m.start()}
    return found


def mentioned(text: str | None) -> dict[str, Any] | None:
    """Pay stated without saying whether it is current or expected ("Base £68k, OTE
    £136k"): kept in its own words, and never sorted into one or the other."""
    if (m := _MENTION.search(text or "")) is None:
        return None
    quote = m.group(0).rstrip(" ,;")
    return {"text": " ".join(quote.split())[:MAX_LENGTH], "source": "resume", "quote": quote, "start": m.start()}


# Looser than the rules above: a figure that is pay whoever it belongs to.
_IN_PASSING = [
    re.compile(rf"\b(?:c|e)?\.?{_PAY}\b[^\d\n|;.]{{0,20}}{_AMOUNT}", re.I),
    re.compile(rf"{_AMOUNT}\s*(?:\(?\s*(?:fixed|variable|in[- ]?hand|{_PAY})\b\)?)", re.I),
    re.compile(r"(?:(?:rs\.?|inr|₹)\s*)?\d[\d,]*(?:\.\d+)?(?:\s*(?:-|–|to)\s*\d[\d,]*(?:\.\d+)?)?\s*"
               r"(?:lpa\b|(?:lakhs?|lacs?|l)\s*(?:p\.\s?a\.?|pa\b|per\s+annum))", re.I),
    re.compile(rf"(?:(?:£|€|\$|gbp|eur|usd)\s*{_FIGURE}(?:\s?k\b)?(?:\s*(?:-|–|to)\s*{_ONE})?|{_FIGURE}(?:\s?k\b)?\s?{_AFTER})"
               r"\s*(?:p\.\s?a\.?|pa\b|per\s+annum)", re.I),
    re.compile(rf"\bnotice(?:\s+period)?{_LEAD}(?:{_DAYS}|{_IMMEDIATE}|nil|none)(?:\s*\(?\s*negotiable\s*\)?)?"
               r"|\b(?:currently\s+)?serving\s+(?:my\s+|the\s+)?notice(?:\s+period)?(?:[\s,]*(?:till|until|last)\b[^\n|;.,]{0,40})?"
               rf"|\bimmediate\s+joiner\b|\b{_DAYS}['’]?s?['’]?\s+notice\b"
               rf"|\b(?:can\s+(?:start|join)|available(?:\s+to\s+(?:start|join))?)\s+(?:in|within|after)\s+{_DAYS}", re.I),
    re.compile(rf"\b{_SAID}", re.I),
]
HIDDEN = "[hidden]"


def without_pay(text: str) -> str:
    """The same words with any pay or notice period hidden, for someone who wasn't given them."""
    for rule in (_RULES["expected_ctc"], _RULES["current_ctc"], *_IN_PASSING):  # the wanted figure first: it can lean on the other
        text = rule.sub(HIDDEN, text)
    return re.sub(r"(?:\[hidden\][\s,;|+&-]*){2,}", HIDDEN + " ", text).strip()


def stated_by(source: str, values: dict[str, str | None], *, user_id: UUID | None = None) -> dict[str, dict[str, Any]]:
    """Values typed by someone. An empty one is kept only from the recruiter, who may clear a field."""
    out: dict[str, dict[str, Any]] = {}
    for key, value in values.items():
        words = " ".join((value or "").split())[:MAX_LENGTH]
        if key in FIELDS and (words or source == "recruiter"):
            out[key] = {"text": words or None, "source": source, "at": datetime.now(UTC).isoformat(),
                        **({"by": str(user_id)} if user_id else {})}
    return out


def merge(existing: dict[str, Any] | None, incoming: dict[str, Any]) -> dict[str, Any]:
    """Fill what is missing; replace only what the same kind of source said before.
    What the recruiter wrote is only ever changed by the recruiter."""
    out = dict(existing or {})
    for key, value in incoming.items():
        if key not in FIELDS:
            out[key] = value
            continue
        held = out.get(key)
        if not held or value["source"] in ("recruiter", held["source"]):
            out[key] = value
    return out


def view(held: dict[str, Any] | None) -> dict[str, dict[str, Any] | None]:
    """Every field, for a screen. None: not stated. Pay that doesn't say which it
    is comes with them until someone has said."""
    out: dict[str, dict[str, Any] | None] = {}
    for key in FIELDS:
        v = (held or {}).get(key) or {}
        out[key] = {"text": v["text"], "source": v["source"], "source_label": SOURCE_LABELS[v["source"]],
                    "quote": v.get("quote")} if v.get("text") else None
    loose = (held or {}).get(MENTIONED)
    out[MENTIONED] = ({"text": loose["text"], "source": loose["source"], "source_label": SOURCE_LABELS[loose["source"]], "quote": loose["quote"]}
                      if loose and not out["current_ctc"] and not out["expected_ctc"] else None)
    return out


# --------------------------------------------------------------- comparing

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_NOT_RUPEES = re.compile(r"[$£€]|usd|gbp|(?<![a-z])eur|pounds?\b")


def lakhs(text: str | None) -> tuple[float, float] | None:
    """(low, high) a year in lakhs, or None when the words don't make it clear.
    Rupees only: another currency is never converted, so it is never compared."""
    low = (text or "").lower()
    if not low or _NOT_RUPEES.search(low):
        return None
    numbers = [float(n.replace(",", "")) for n in _NUMBER.findall(low)][:2]
    if not numbers:
        return None
    if re.search(r"\b(?:cr|crores?)\b|\d(?:cr|crores?)\b", low):
        unit = 100.0
    elif re.search(r"(?:\b|\d)(?:lpa|lakhs?|lacs?|l)\b", low):
        unit = 1.0
    elif re.search(r"(?:\b|\d)k\b", low):
        unit = 0.01
    elif min(numbers) >= 10_000:
        unit = 1 / 100_000
    else:
        return None  # "18" of what?
    if re.search(r"month|p\.\s?m\b", low):
        unit *= 12
    values = [round(n * unit, 2) for n in numbers]
    return min(values), max(values)


def days(text: str | None) -> int | None:
    """The longest notice the words allow, in days; None when they don't say."""
    low = (text or "").lower()
    if re.search(r"\bimmediate|^(?:nil|none|0)\b", low):
        return 0
    # Hinglish too: "60 din", "2 hafte", "3 mahine".
    low = re.sub(rf"\b({'|'.join(_COUNTED)})\b(?=\s*(?:-|–|to\b|day|week|month))", lambda n: str(_COUNTED[n.group(1)]), low)
    m = re.search(r"(\d{1,3})\s*(?:(?:-|–|to)\s*(\d{1,3})\s*)?\+?\s*(day|week|month|din|hafte|hafta|mahine|mahina)", low)
    if m is None:
        return None
    unit = {"din": "day", "hafte": "week", "hafta": "week", "mahine": "month", "mahina": "month"}.get(m.group(3), m.group(3))
    return int(m.group(2) or m.group(1)) * {"day": 1, "week": 7, "month": 30}[unit]


# ----------------------------------------------------------------- storing


def note_from_resume(candidate: Candidate, text: str | None) -> None:
    """The resume was read: keep what it states."""
    candidate.pay = merge(candidate.pay, {**from_resume(text), MENTIONED: mentioned(text), READ: True})


async def read_older_resumes(session_factory: Any, limit: int = 200) -> int:
    """Resumes read before these fields existed. Each person is looked at once."""
    from recruiter_ai.domain.models.candidate import Candidate
    from recruiter_ai.domain.models.evidence import ResumeArtifact

    async with session_factory() as session:
        people = list((await session.execute(
            select(Candidate).where(
                Candidate.pii_cleared_at.is_(None), ~Candidate.pay.has_key(READ),
                select(ResumeArtifact.id).where(
                    ResumeArtifact.candidate_id == Candidate.id, ResumeArtifact.parse_status == "success").exists())
            .order_by(Candidate.created_at.desc()).limit(limit).with_for_update(skip_locked=True))).scalars())
        for person in people:
            texts = (await session.execute(
                select(ResumeArtifact.extracted_text).where(
                    ResumeArtifact.candidate_id == person.id, ResumeArtifact.organization_id == person.organization_id,
                    ResumeArtifact.parse_status == "success").order_by(ResumeArtifact.created_at))).scalars().all()
            for text in texts:  # the newest has the last word
                note_from_resume(person, text)
        await session.commit()
    return len(people)
