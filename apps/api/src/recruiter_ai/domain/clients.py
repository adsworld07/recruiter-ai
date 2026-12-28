"""The client a role is for, when the workspace hires on someone's behalf.

The recruiter chooses what candidates read: the client's name, or "our client".
Until they choose to name the client, the name is never shown outside the
workspace. Who writes to candidates does not change: the From line and the
signature stay the workspace's (D27), and so does the privacy notice, because the
workspace is who receives their data.
"""

from __future__ import annotations

import re
from typing import Any

OUR_CLIENT = "our client"
MAX_NAME = 120


def clean_name(name: str | None) -> str | None:
    return " ".join((name or "").split()) or None


def client_words(goal: Any) -> str | None:
    """Where the job is, as written to candidates ("at PayNest", "at our client"),
    or None when the workspace is hiring for itself."""
    if goal is None or not goal.client_name:
        return None
    return goal.client_name if goal.client_named else OUR_CLIENT


def employer(goal: Any, organization: str | None) -> str | None:
    """The company to list on a job board, where "our client" is not a company."""
    return goal.client_name if goal is not None and goal.client_name and goal.client_named else organization


_WORD = r"[A-Z][\w'’.-]*[\w]"
_NAMED_IN = re.compile(
    rf"(?i:\b(?:my|our|the|a|new)\s+client\s+(?:is\s+|called\s+|named\s+)?|\bclient\s*:\s*)(?P<name>{_WORD}(?:[ \t]+(?:&[ \t]+)?{_WORD}){{0,4}})")
# Written with capitals, but never the whole name of a company.
_NOT_A_NAME = {"saas", "hr", "b2b", "b2c", "it", "ai", "uk", "us", "usa", "eu", "wants", "needs", "is", "has"}
_LEGAL = r"(?:,?\s+(?:pvt\.?|private(?=\s+limited)|ltd|limited|inc|llp|llc|gmbh|plc)(?!\w))*"


def named_in(words: str | None) -> str | None:
    """The client the recruiter names in their own words: "for my client Tallywise Software, ..."."""
    for m in _NAMED_IN.finditer(words or ""):
        name = clean_name(m.group("name"))
        if name and len(name) <= MAX_NAME and name.split()[0].lower() not in _NOT_A_NAME:
            return name
    return None


def private(text: str | None, goal: Any) -> str | None:
    """`text` as people outside the workspace may read it: "our client" for a client
    the recruiter has not chosen to name."""
    if not text or not getattr(goal, "client_name", None) or goal.client_named:
        return text
    # A name of one word can be an ordinary word too ("Swift"): only as the recruiter wrote it.
    flags = re.IGNORECASE if " " in goal.client_name else 0
    name = r"\s+".join(re.escape(w) for w in goal.client_name.split())
    named = re.compile(rf"(?<![\w@./-])(?:(?i:the|an?)\s+)?{name}(?i:{_LEGAL})(?![\w-])", flags)

    def ours(m: re.Match[str]) -> str:
        line = text[:m.start()].rsplit("\n", 1)[-1]
        starts = re.fullmatch(r"[\s#•*–—>\"“-]*", line) or re.search(r"[.!?][\"”)]?\s+$", line)
        return OUR_CLIENT.capitalize() if starts else OUR_CLIENT

    return named.sub(ours, text)


def private_title(title: str, goal: Any) -> str:
    """A job title without the private client's name: "Backend Engineer at PayNest" is "Backend Engineer"."""
    hidden = private(title, goal) or title
    return title if hidden == title else re.sub(rf"\s*(?:\bat\b|\bfor\b|[,|(–—-])\s*{OUR_CLIENT}\s*\)?\s*$", "", hidden).strip() or hidden
