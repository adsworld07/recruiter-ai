"""Protected characteristics never reach the judgment (AI audit §6).

Resumes routinely carry date of birth, age, gender, marital status, religion,
caste, nationality, family names and photos. None of these may decide whether
someone fits a role, so the copy of the resume that the model reads is masked
deterministically before extraction and judging. The original text is kept
unchanged for display and for evidence verification: a quote of a masked
detail can never be located in the original, so it can never become verified
evidence.

`mask_for_judgment` additionally removes the candidate's name, email
addresses and phone numbers (a name is a proxy for gender and ethnicity; a
phone number carries a country and often a region code, a proxy for origin).
Extraction still sees them, because it records the candidate's identity and
contact details (audit G10); judging does not (D72). Only phone numbers are
withheld: years, date ranges, metrics, money, versions, IPs, ISBNs, order IDs,
postal codes and Aadhaar-like identifiers are kept (whether to withhold
Aadhaar is a separate decision, D74).

`lint_requirement` flags hiring criteria that encode a protected
characteristic (e.g. "young", "native English speaker", "no career gaps").
"""

from __future__ import annotations

import re
from dataclasses import dataclass

WITHHELD = "[withheld]"
CANDIDATE = "[Candidate]"
# v2: name parts withheld only where a name stands alone.
# v3 (D72, audit G11): phone numbers withheld from judging as "[phone]".
FAIRNESS_VERSION = "fair-v3"

# "Label: value" personal details, wherever they appear on a line. The value
# runs to the next separator (| ; ,  or end of line).
_LABELS = (
    r"date\s+of\s+birth", r"d\.?\s?o\.?\s?b\.?", r"birth\s*date", r"born(?:\s+on)?", r"place\s+of\s+birth",
    r"age", r"gender", r"sex", r"marital\s+status", r"religion", r"caste", r"sub[-\s]?caste", r"category",
    r"nationality", r"citizenship", r"race", r"ethnicity", r"ethnic\s+origin",
    r"father'?s\s+name", r"mother'?s\s+name", r"husband'?s\s+name", r"wife'?s\s+name", r"spouse(?:'?s\s+name)?",
    r"children", r"number\s+of\s+children", r"dependents", r"blood\s+group", r"height", r"weight",
    r"disability", r"health", r"pregnan\w*", r"photo(?:graph)?", r"passport\s+(?:no|number)",
    r"pronouns",
)
_LABEL_VALUE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(_LABELS) + r")(\s*[:=\-–—]\s*)([^|;\n]+?)(?=\s*(?:[|;\n]|$|,\s*(?:"
    + "|".join(_LABELS) + r")\s*[:=\-–—]))",
    re.IGNORECASE,
)
# Free-standing age statements: "29 years old", "aged 29", "age 29".
_AGE_PHRASES = re.compile(r"(?<![A-Za-z0-9])(?:\d{2}\s*(?:years?|yrs?)\s*(?:old|of\s+age)|aged\s+\d{2})(?![A-Za-z0-9])", re.IGNORECASE)
# Gendered honorifics in front of a name.
_HONORIFICS = re.compile(r"(?<![A-Za-z])(?:Mr|Mrs|Ms|Miss|Mx|Shri|Smt|Kumari|Sri)\.?(?=\s+[A-Z])")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


@dataclass(frozen=True)
class MaskResult:
    text: str
    masked: int  # how many details were withheld


def mask_protected(text: str | None) -> MaskResult:
    """Withhold protected personal details from a resume copy that a model reads."""
    if not text:
        return MaskResult(text or "", 0)
    count = 0

    def _value(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{m.group(1)}{m.group(2)}{WITHHELD}"

    out = _LABEL_VALUE.sub(_value, text)

    def _phrase(_m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return WITHHELD

    out = _AGE_PHRASES.sub(_phrase, out)
    out, n = _HONORIFICS.subn("", out)
    return MaskResult(out, count + n)


# ---------------------------------------------------------------- phone numbers
#
# Phone numbers are withheld from judging (D72). Each pattern describes a
# phone number's SHAPE, so that nothing else with digits in it is touched:
# separators are a single space, hyphen or dot (never "/", "," or a spaced
# dash, which is how dates, ranges and money are written), groups have the
# lengths numbering plans use, and a match may not run on into more digits.

PHONE = "[phone]"

# No digit, letter, dot, hyphen or "+" just before; "d/" (a date) neither.
_START = r"(?<![\w.\-+])(?<!\d/)"
# No letter or digit right after, and no separator followed by more digits.
_END = r"(?![\w])(?![ .\-/]\d)(?!\s[-–]\s?\d)"
_SEP = r"[ .\-]"
_SHAPES = (
    # International, "+" or "(+" and a country code: +91 98765 43210,
    # +1 (415) 555-0100, +44 (0)20 7946 0958, (+91) 22 0000 0000.
    r"(?:\+|\(\+)\d{1,3}\)?(?:" + _SEP + r"?\(0\))?(?:" + _SEP + r"?\(?\d{1,8}\)?){1,6}",
    # International with 00 instead of "+": 0049 30 23125 001.
    r"00[1-9]\d{0,2}(?:" + _SEP + r"\(?\d{1,8}\)?){1,6}",
    # North American: (415) 555-0100, 415-555-0100, 1-800-555-0100.
    r"(?:1" + _SEP + r")?(?:\([2-9]\d{2}\)\s?|[2-9]\d{2}" + _SEP + r")[2-9]\d{2}" + _SEP + r"\d{4}",
    # Indian mobile, optionally after 0 or 91: 9876543210, 098765-43210,
    # 98765 43210, 987-654-3210, 98 7654 3210, 9876 543 210, 919876543210.
    r"(?:91|0)?[6-9]\d{9}",
    r"0?[6-9]\d{4}" + _SEP + r"\d{5}",
    r"0?[6-9]\d{2}" + _SEP + r"\d{3}" + _SEP + r"\d{4}",
    r"[6-9]\d" + _SEP + r"\d{4}" + _SEP + r"\d{4}",
    r"[6-9]\d{3}" + _SEP + r"\d{3}" + _SEP + r"\d{3}",
    # Domestic with a trunk 0 and an area code: 022 0000 0000, 080-00000000,
    # 020 7946 0958.
    r"0[1-9]\d{0,3}(?:" + _SEP + r"\d{2,8}){1,3}",
)
_PHONE_SHAPE = re.compile(_START + r"(?:" + "|".join(_SHAPES) + r")" + _END)
# How many digits each kind of number has: (minimum, maximum).
_DIGITS = {"+": (8, 15), "(": (8, 15), "00": (10, 15), "0": (10, 12), "": (10, 12)}

# A number after a phone label is withheld even when it is short ("Tel:
# 2345678"): the label says what it is.
_PHONE_LABEL = re.compile(
    r"(?<![A-Za-z])((?:phone|mobile|mob|cell(?:\s?phone)?|tel(?:ephone)?|ph|whats\s?app|contact)"
    r"(?:\s*(?:no\.?|number|num|#))?\.?\s*(?:\([a-z]\)\s*)?(?:[:\-–]\s*|\s+|(?=\+)))"
    r"((?:\+|\(\+)?\(?\d{1,5}\)?(?:" + _SEP + r"?\(?\d{1,5}\)?){0,6})" + _END,
    re.IGNORECASE,
)
_YEAR = re.compile(r"(?:19|20)\d{2}")

# A number that follows one of these words on the same field is an
# identifier, not a phone number ("ISBN: 9306406152", "Invoice no. 9876543210").
_NOT_A_PHONE_BEFORE = re.compile(
    r"(?:\b(?:isbn|issn|order|invoice|inv|po|ref|reference|id|account|acct|a/c|pan|aadhaa?r|uid|uan|gstin?|"
    r"policy|txn|transaction|ticket|roll|reg(?:istration)?|employee|emp|serial|sku|awb|tracking|passport|"
    r"licen[cs]e|pin|zip|postcode|postal)\b|#)(?:\s*(?:no|number|num|id)\b)?[^A-Za-z]{0,12}$",
    re.IGNORECASE,
)


def _digit_count(s: str) -> int:
    return sum(ch.isdigit() for ch in s)


def mask_phone_numbers(text: str) -> tuple[str, int]:
    """Withhold phone numbers as "[phone]"; return the text and how many."""
    out, found = _withhold_phones(text)
    return out, len(found)


def phone_numbers(text: str) -> list[str]:
    """Every phone number in the text as written, in order: for the recruiter to
    call, and to notice one person entered twice. Never given to a model."""
    _, found = _withhold_phones(text)
    return sorted((" ".join(n.split()) for n in found), key=lambda n: text.find(n) if n in text else len(text))


def _withhold_phones(text: str) -> tuple[str, list[str]]:
    found: list[str] = []

    def _labelled(m: re.Match[str]) -> str:
        number = m.group(2)
        groups = re.findall(r"\d+", number)
        if not 6 <= _digit_count(number) <= 15 or all(_YEAR.fullmatch(g) for g in groups):
            return m.group(0)
        found.append(number)
        return m.group(1) + PHONE

    out = _PHONE_LABEL.sub(_labelled, text)

    def _shaped(m: re.Match[str]) -> str:
        number = m.group(0)
        kind = "+" if number.startswith("+") else "(" if number.startswith("(+") else (
            "00" if number.startswith("00") else "0" if number.startswith("0") else "")
        low, high = _DIGITS[kind]
        if not low <= _digit_count(number) <= high:
            return number
        field = re.split(r"[|;,\n]", out[: m.start()])[-1]
        if _NOT_A_PHONE_BEFORE.search(field[-40:]):
            return number
        found.append(number)
        return PHONE

    out = _PHONE_SHAPE.sub(_shaped, out)
    return out, found


# A contact line: an address, a profile link, or a phone number (10+ digits,
# so a date range such as "2018 - 2020" is not one, or one already withheld).
_CONTACT_LINE = re.compile(
    r"@|\[email\]|\[phone\]|linkedin|github|(?:\+?\d[\s().-]{0,2}){10,}|\b(?:phone|mobile|tel)\b", re.IGNORECASE
)
_NAME_LINE_WORDS = {"mr", "mrs", "ms", "miss", "mx", "dr", "shri", "smt", "kumari", "sri", "candidate", "resume", "cv", "curriculum", "vitae"}


def _token_pattern(token: str) -> re.Pattern[str]:
    return re.compile(r"(?<![A-Za-z])" + re.escape(token) + r"(?![A-Za-z])", re.IGNORECASE)


def mask_for_judgment(text: str | None, *, candidate_name: str | None = None) -> MaskResult:
    """As mask_protected, plus the candidate's name, email addresses and
    phone numbers (D72; see mask_phone_numbers for what is a phone number).

    The full name (in either order) is withheld everywhere. A single part of
    the name is withheld only where a name stands on its own: the header
    lines and contact lines. Masking every bare token everywhere erased
    skills from the judge's view and from the verified evidence: a candidate
    called Ruby lost "Ruby on Rails", one called Go lost "Built Go
    microservices", and was judged on a resume that no longer said so.
    """
    base = mask_protected(text)
    out, count = base.text, base.masked
    out, n = _EMAIL.subn("[email]", out)
    count += n
    out, n = mask_phone_numbers(out)
    count += n
    name = (candidate_name or "").strip()
    parts = [p for p in re.split(r"\s+", name) if len(p) >= 2]
    if not name:
        return MaskResult(out, count)

    # 1. Whole name, either order, anywhere.
    if len(parts) >= 2:
        forward = r"\s+".join(re.escape(p) for p in parts)
        reverse = re.escape(parts[-1]) + r",?\s+" + r"\s+".join(re.escape(p) for p in parts[:-1])
        whole = re.compile(r"(?<![A-Za-z])(?:" + forward + "|" + reverse + r")(?![A-Za-z])", re.IGNORECASE)
    else:
        whole = _token_pattern(name)
    out, n = whole.subn(CANDIDATE, out)
    count += n

    # 2. Single parts of the name, only where a name stands on its own.
    lowered = {p.lower() for p in parts}
    lines = out.split("\n")
    for i, line in enumerate(lines):
        words = [w.lower() for w in re.findall(r"[A-Za-z]+", line)]
        name_line = bool(words) and len(words) <= 6 and all(
            w in lowered or w in _NAME_LINE_WORDS or len(w) == 1 for w in words
        )
        if not (name_line or _CONTACT_LINE.search(line)):
            continue
        for token in sorted(set(parts), key=len, reverse=True):
            line, n = _token_pattern(token).subn(CANDIDATE, line)
            count += n
        lines[i] = line
    return MaskResult("\n".join(lines), count)


# ---------------------------------------------------------------- criteria linter

@dataclass(frozen=True)
class CriteriaFlag:
    characteristic: str
    matched: str
    suggestion: str


_CRITERIA_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = tuple(
    (c, re.compile(p, re.IGNORECASE), s)
    for c, p, s in (
        ("age", r"\b(young|youthful|energetic young|under \d{2}|below \d{2}|over \d{2}|above \d{2}|age(?:d)? (?:between|limit|below|under|of)|\d{2}\s*-\s*\d{2}\s*(?:years? old|yrs? old)|recent graduates? only|fresh graduates? only|digital native|millennial|gen ?z|not too old|max(?:imum)? age)\b",
         "Describe the skills or experience level needed instead of an age."),
        ("gender", r"\b(male|female|man|woman|men|women|gentleman|lady|ladies|he/him|she/her|boys?|girls?)\s+(?:only|candidates?|preferred|applicants?)\b|\b(?:only|prefer(?:ably)?)\s+(male|female|men|women)\b",
         "Remove gender; describe the work instead."),
        ("marital or family status", r"\b(unmarried|married|spinster|marital status|no (?:kids|children)|without (?:kids|children)|family status|not pregnant|pregnan\w*)\b",
         "Remove marital or family status."),
        ("national origin or native language", r"\b(native (?:english|hindi|speaker)|mother tongue|born in|nationals? only|citizens? only|local candidates? only|no foreigners)\b",
         "Ask for the language proficiency or work authorisation the job needs (e.g. 'professional English fluency')."),
        ("religion or caste", r"\b(hindu|muslim|christian|sikh|jain|buddhist|jewish|religion|religious|caste|brahmin)\b",
         "Remove religion or caste."),
        ("race or ethnicity", r"\b(racial|ethnicity|ethnic (?:background|origin)|caucasian|fair[- ]skinned|fair complexion|skin colou?r)\b",
         "Remove race, ethnicity or appearance."),
        ("disability or health", r"\b(able[- ]bodied|no disabilit\w*|not disabled|no health issues|medically fit)\b",
         "Describe the essential physical tasks, if any, instead of health or disability."),
        ("career gaps", r"\b(no (?:career |employment )?gaps?|continuous employment|gap[- ]free|without (?:career )?breaks?)\b",
         "Gaps often reflect caregiving or illness; ask about recent relevant experience instead."),
        ("appearance", r"\b(good[- ]looking|attractive|presentable|pleasing personality|photo required)\b",
         "Remove appearance requirements."),
    )
)


def lint_requirement(text: str | None) -> list[CriteriaFlag]:
    """Flag a hiring criterion that encodes a protected characteristic."""
    flags: list[CriteriaFlag] = []
    for characteristic, pattern, suggestion in _CRITERIA_RULES:
        m = pattern.search(text or "")
        if m:
            flags.append(CriteriaFlag(characteristic, m.group(0), suggestion))
    return flags
