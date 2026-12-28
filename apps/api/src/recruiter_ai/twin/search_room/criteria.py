"""What a "who has X?" question asks for, read deterministically (chat audit 0.2).

"Who has Python experience?" used to be routed to a ranking of everyone, and
"How many have Python?" to the pool's totals: the keyword router kept the
intent and dropped the subject. Questions across the pool that the router did
not recognise went to a planner that let the model pick and name candidates
from 30 resume chunks, a sample presented as the whole search.

Here the subject is taken from the request and matched to the search's own
requirements. A requirement is answered from the stored judgments; anything
else from the resume text itself, quoting the line that mentions it. The model
plays no part, so nothing it says can name or rank anyone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# "who has / who knows / anyone with / candidates with / how many have … X"
_ASKS_ACROSS_POOL = re.compile(
    r"^\s*(?:(?:so|and|ok(?:ay)?|now)[, ]+)?(?:which|who|anyone|anybody|any(?:one)? of them|candidates?|people|applicants?|"
    r"how many(?: (?:of them|candidates?|people|applicants?))?|(?:the )?(?:number|count) of (?:candidates?|people|applicants?)|"
    r"is there anyone|are there (?:any )?(?:candidates?|people))\b",
    re.IGNORECASE,
)
_SUBJECT = re.compile(
    r"(?<!must-)(?<!must )\b(?:has|have|had|know|knows|with|experienced in|experience (?:in|with|of)|worked (?:with|on|in)|"
    r"missing|lack|lacks|lacking|without|used|uses|skilled in|good at|strong in|strong at|familiar with|background in|mention|mentions|show|shows)\s+"
    r"(?P<subject>[^?.!]+)",
    re.IGNORECASE,
)
# Words that follow "has/have/with…" without naming a skill.
_NOT_A_SUBJECT = {
    "applied", "been", "not", "no", "the", "a", "an", "any", "most", "more", "less", "best", "highest", "strongest",
    "weakest", "lowest", "fewest", "least", "all", "every", "unknowns", "unknown", "gaps", "i", "we", "they", "he", "she", "someone", "anyone", "feedback", "interviews",
    "interview", "contacted", "replied", "answered", "responded", "it", "them", "him", "her", "us", "me", "you",
}
# Filler around the subject that does not change what is asked.
_FILLER = re.compile(
    r"\b(?:experience|experiences|exp|skills?|knowledge|background|exposure|expertise|years?|of|in|with|the|a|an|"
    r"too|also|either|as well|already|some|any|strong|good|solid|deep|hands[- ]on|production|professional|real|working|"
    r"before|previously|earlier|ever|at)\b",
    re.IGNORECASE,
)
_TOKEN = re.compile(r"[a-z0-9][a-z0-9+#.\-]*", re.IGNORECASE)


_LEADING = re.compile(
    r"^(?:(?:been|ever|actually|already|really|the|a|an|any|some|most|more|the most|much)\s+)*"
    r"(?:(?:worked|working|used|using|experience)\s+(?:with|on|in|at|for)?\s*(?:(?:a|an|the)\s+)?)?",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"^[\d+.\-]+$")


@dataclass(frozen=True)
class PoolQuestion:
    subject: str          # the words that name the skill, lower case
    counting: bool        # "how many …" rather than "who …"
    missing: bool = False  # "who doesn't have X": the people it is not shown for come first
    qualifier_dropped: bool = False  # e.g. "5+ years": not something the record can filter on


_LACKS = re.compile(
    r"\b(?:(?:do|does|did|has|have|is|are)(?:n['’]?t| not)|without|missing|lack\w*|no|never|not)\b", re.IGNORECASE)
_OF_THEM = re.compile(r"\b(?:of|among) (?:them|these|those)\b|\bthose who\b", re.IGNORECASE)


def asks_who_lacks(query: str) -> bool:
    return bool(_LACKS.search(query or ""))


def narrows_previous(query: str) -> bool:
    """"Which of them know Kubernetes?" asks about the people just listed."""
    return bool(_OF_THEM.search(query or ""))


def tokens(text: str) -> list[str]:
    return [t.lower().rstrip(".") for t in _TOKEN.findall(text or "") if t.strip(".")]


def read(query: str) -> PoolQuestion | None:
    """The subject of a question about the whole pool, or None."""
    q = (query or "").strip()
    if not _ASKS_ACROSS_POOL.search(q):
        return None
    m = _SUBJECT.search(q)
    if not m:
        return None
    subject = re.split(r"\b(?:and (?:is|are|who)|but|who|that|for this role|in this search|on this role)\b", m.group("subject"), maxsplit=1)[0]
    subject = _LEADING.sub("", subject.strip(" ,;:'\""))
    words = tokens(subject)
    if not words or words[0] in _NOT_A_SUBJECT:
        return None
    core = [t for t in tokens(_FILLER.sub(" ", subject)) if t not in _NOT_A_SUBJECT]
    numbers = [t for t in core if _NUMBER.match(t)]
    core = [t for t in core if not _NUMBER.match(t)]
    if not core:
        return None
    return PoolQuestion(
        subject=" ".join(core),
        counting=bool(re.match(r"^\s*(?:how many|(?:the )?(?:number|count) of)\b", q, re.IGNORECASE)),
        missing=asks_who_lacks(q),
        qualifier_dropped=bool(numbers) or bool(re.search(r"\byears?\b", subject, re.IGNORECASE)),
    )


def subject_from(text: str | None) -> str | None:
    """A skill named elsewhere (e.g. by the classifier), normalised like a
    subject read from the request; None when it names no skill."""
    cleaned = _LEADING.sub("", (text or "").strip())
    core = [t for t in tokens(_FILLER.sub(" ", cleaned)) if t not in _NOT_A_SUBJECT and not _NUMBER.match(t)]
    return " ".join(core) or None


# Short names recruiters use for a skill, read as the full name (chat eval 2.1:
# "who has k8s" was searched for the letters "k8s" and found no one).
_ALIASES = {
    "k8s": "kubernetes", "kube": "kubernetes", "postgres": "postgresql", "psql": "postgresql", "pg": "postgresql",
    "golang": "go", "js": "javascript", "ts": "typescript", "py": "python", "tf": "terraform",
    "gcp": "google cloud", "ml": "machine learning", "dl": "deep learning", "nlp": "natural language processing",
    "react.js": "react", "reactjs": "react", "node": "node.js", "nodejs": "node.js",
}


def expand(subject: str) -> str:
    """The subject with short names written out ("k8s" -> "kubernetes")."""
    return " ".join(_ALIASES.get(t, t) for t in tokens(subject))


def write_out(text: str) -> str:
    """The text as written, with short names written out in place."""
    return _TOKEN.sub(lambda m: _ALIASES.get(m.group(0).lower().rstrip("."), m.group(0)), text or "")


_JOIN = re.compile(r"\s*(?:,|&|\+|\band\b|\bplus\b|\bas well as\b)\s*", re.IGNORECASE)


def parts(subject: str) -> list[str]:
    """The skills in "both Python and PostgreSQL" / "Python, AWS and
    Kubernetes"; a single subject comes back alone."""
    s = re.sub(r"^\s*(?:both|all of|all)\s+", "", subject or "", flags=re.IGNORECASE)
    found = [p.strip() for p in _JOIN.split(s) if p and p.strip()]
    return found if len(found) > 1 else [subject]


def near_requirement(subject: str, requirement_names: list[str]) -> str | None:
    """The requirement a one-word subject is probably a typo of ("pyhton"),
    or None. Used only to ask, never to answer as if it were that requirement."""
    import difflib

    words = tokens(subject)
    if len(words) != 1 or len(words[0]) < 4:
        return None
    by_lower = {n.lower(): n for n in requirement_names if n}
    close = difflib.get_close_matches(words[0], list(by_lower), n=1, cutoff=0.75)
    return by_lower[close[0]] if close else None


def _token_matches(term: str, name_tokens: list[str]) -> bool:
    for t in name_tokens:
        if t == term:
            return True
        # "postgres" ~ "postgresql", "react" ~ "react.js"; never "go" ~ "google"
        if len(term) >= 4 and (t.startswith(term) or term.startswith(t) and len(t) >= 4):
            return True
    return False


def match_requirements(subject: str, requirement_names: list[str]) -> list[str]:
    """Requirement names the subject refers to: every word of the subject
    appears in the name (prefix match from four letters). Most specific
    first; an empty list means the subject is not one of the requirements."""
    terms = tokens(expand(subject))
    if not terms:
        return []
    hits = [n for n in requirement_names if n and all(_token_matches(t, tokens(n)) for t in terms)]
    return sorted(dict.fromkeys(hits), key=lambda n: len(tokens(n)))


def _either_number(token: str) -> str:
    """The word in singular or plural: "payments experience" is shown by
    "payment reconciliation". Plain words of five letters or more only, so
    "aws", "ios" and "sass" stay as they are."""
    if len(token) < 5 or not token.isalpha() or token.endswith(("ss", "us", "is")):
        return re.escape(token)
    return re.escape(token.removesuffix("s")) + "s?"


def mention_pattern(subject: str) -> re.Pattern[str]:
    """Whole-word, case-insensitive pattern for the subject in resume text
    ("C++" and "C#" included; "Go" never matches inside "Google")."""
    # A small word may sit between the subject's words: "led team" (the
    # subject, with "a" dropped as filler) matches "Led a team of four".
    between = r"[\s\-/]*(?:(?:a|an|the|of|in|on|for|with|my|our|their)[\s\-/]+)?"
    forms = dict.fromkeys([subject, expand(subject)])  # "k8s" also finds "Kubernetes"
    alternatives = [between.join(_either_number(t) for t in tokens(f)) for f in forms if tokens(f)]
    body = "|".join(f"(?:{a})" for a in alternatives) or re.escape(subject)
    return re.compile(r"(?<![A-Za-z0-9])(?:" + body + r")(?![A-Za-z0-9+#])", re.IGNORECASE)


def asks_about(query: str, requirement: str) -> bool:
    """Whether a question names this requirement, short names included
    ("is postgres a must-have?" is about PostgreSQL)."""
    pattern = mention_pattern(requirement)
    return bool(pattern.search(query or "") or pattern.search(write_out(query)))


def quote_line(text: str, pattern: re.Pattern[str], *, width: int = 180) -> str | None:
    """The resume line that mentions the subject, verbatim (trimmed around
    the mention when long), or None."""
    m = pattern.search(text or "")
    if not m:
        return None
    start = text.rfind("\n", 0, m.start()) + 1
    end = text.find("\n", m.end())
    end = len(text) if end == -1 else end
    line = text[start:end].strip()
    if len(line) <= width:
        return line
    lo = max(0, (m.start() - start) - width // 2)
    snippet = text[start:end][lo: lo + width].strip()
    return snippet
