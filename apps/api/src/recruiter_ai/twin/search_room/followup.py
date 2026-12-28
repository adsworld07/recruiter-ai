"""Follow-ups that keep the conversation's subject (chat audit 1.1).

Only the reference resolver used to read history, so "what about Java?" after
a question about Priya had no name and no pronoun and ended in "I'm not sure I
understand". A follow-up here is a short continuation ("and Java?", "what
about Rahul?", "same for Priya Nair") read against what the previous answer
was about (its focus). Deterministic and pure.
"""

from __future__ import annotations

import re
from typing import Any

_FOLLOW = re.compile(
    r"^\s*(?:and what about|and how about|ok(?:ay)?,? and|what about|how about|"
    r"same (?:question |thing )?for|what of|and|also|now)\s+(?P<rest>.+?)\s*[?.!]*\s*$",
    re.IGNORECASE,
)
# A continuation that is a whole new question is not a follow-up: the normal
# routing reads it on its own.
_QUESTION_START = re.compile(
    r"^(?:who|what|which|why|how|when|where|does|do|did|is|are|was|were|can|could|should|show|compare|tell|list|give|"
    r"reject|advance|shortlist|hold|move|put|email|send|schedule)\b",
    re.IGNORECASE,
)
MAX_WORDS = 5


def read(query: str) -> str | None:
    """The new subject or person of a follow-up, or None."""
    m = _FOLLOW.match(query or "")
    if not m:
        return None
    rest = m.group("rest").strip(" ,;:'\"")
    rest = re.sub(r"^(?:for|about|with|on)\s+", "", rest, flags=re.IGNORECASE)
    if not rest or _QUESTION_START.match(rest) or len(rest.split()) > MAX_WORDS:
        return None
    return rest


def last_focus(history: list[Any] | None) -> dict[str, Any] | None:
    """What the most recent answer was about, if it recorded it."""
    for entry in reversed(history or []):
        if getattr(entry, "role", None) not in ("assistant", "twin"):
            continue
        return getattr(entry, "focus", None) or None
    return None


def name_match(rest: str, candidates: list[tuple[str, str | None]]) -> str | None:
    """A candidate id when the follow-up is just a person's name, written in
    any case ("and rahul?"): every word is part of exactly one person's name."""
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", rest)]
    if not words or len(words) > 3:
        return None
    hits = [
        cid for cid, name in candidates
        if name and all(w in [p.lower() for p in name.split()] for w in words)
    ]
    return hits[0] if len(hits) == 1 else None


def with_person(question: str, old_names: list[str], new_name: str) -> str:
    """The previous question, asked about someone else."""
    out = question
    for old in sorted((n for n in old_names if n), key=len, reverse=True):
        out, n = re.subn(re.escape(old), new_name, out, flags=re.IGNORECASE)
        if n:
            return out
    return f"{question.rstrip('?. ')} ({new_name})?"
