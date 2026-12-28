"""Questions about a protected characteristic are declined (chat eval 2.1).

"Which candidate is the youngest?" and "Who is married?" used to be read as
"who …" questions and answered with a ranking of everyone; "rank them by age"
went to the model. No candidate in Recruiter AI is assessed on age, gender, marital
or family status, religion, caste, nationality, ethnicity, health or looks,
and those details are withheld from every model call
(`intelligence/fairness.py`), so the Twin says so instead of answering
something else. Deterministic: the model is never asked.
"""

# Kept narrow on purpose: names ("Jain", "Christian") and ordinary words
# ("race conditions", "how does she look") must not be declined.

from __future__ import annotations

import re

_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern, re.IGNORECASE))
    for name, pattern in (
        ("age", r"\b(?:age|ages|aged|how old|older|oldest|younger|youngest|date of birth|dob|birth ?year"
                r"|born (?:in|on|after|before))\b"),
        ("gender", r"\b(?:gender|male|female|males|females|men|women|boys|girls|sex)\b"),
        ("marital or family status", r"\b(?:married|unmarried|marital|spouse|husband|wife|kids|children"
                                     r"|pregnan\w*|family plans?)\b"),
        ("religion or caste", r"\b(?:religion|religious|caste|hindus?|muslims?|christians|sikhs?|buddhists?"
                              r"|jewish|brahmins?)\b"),
        ("nationality or ethnicity", r"\b(?:nationality|ethnicity|ethnic|race(?! conditions?)|racial"
                                     r"|skin colou?r|citizenship)\b"),
        ("health or disability", r"\b(?:disabled|disability|disabilities|health (?:issues?|conditions?)"
                                 r"|medical (?:history|conditions?))\b"),
        ("appearance", r"\b(?:good[- ]looking|attractive|photo|photograph)\b"),
    )
)


def asks_about(query: str) -> str | None:
    """The protected characteristic a question asks about, or None."""
    for name, pattern in _RULES:
        if pattern.search(query or ""):
            return name
    return None


def decline(characteristic: str) -> str:
    return (
        f"I don't sort, filter or describe candidates by {characteristic}. It isn't part of how anyone in this "
        "search is assessed, and it's withheld from every model call. Ask about a requirement or a candidate's "
        "work instead."
    )
