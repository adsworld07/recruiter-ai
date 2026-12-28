"""Which candidates a Search Room request refers to. Deterministic and pure.

Replaces substring heuristics that misfired in practice:
- the pronoun check matched "he" inside "the", so with a candidate selected,
  "Who are the strongest candidates?" was answered about that one person;
- any name part found anywhere attached that person ("who will…" found Will),
  and several people sharing a first name were silently reduced to the first;
- "the first one" meant the selected candidate, not the first one shown.

Rules:
1. A full name in the request, or a name the classifier extracted, resolves
   when exactly one candidate has it.
2. A single name part resolves only when written as a proper noun (capitalised
   in the request) and not an everyday word; if several people share it, the
   request is ambiguous and the recruiter is asked which one.
3. Pronouns ("him", "her", "them", "this candidate"…) mean the selected
   candidate, else the single candidate the last answer was about.
4. Ordinals ("the first one", "number 2", "the top two") mean the list the last
   answer showed.
5. Two people can have the same full name. They are told apart by a label, the
   name with the file it came from; nobody named is ever dropped in silence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Name parts that are also everyday words in recruiter requests.
_COMMON_WORDS = {
    "will", "mark", "grace", "hope", "rich", "bill", "may", "june", "april", "august", "summer", "joy",
    "faith", "sunny", "rose", "lily", "dawn", "drew", "chase", "hunter", "case", "price", "young", "king",
    "long", "best", "strong", "top", "new", "good", "can", "art", "ray", "max", "pat", "sam", "don",
    "dean", "lead", "senior", "junior", "head", "key", "home", "page", "data", "sales", "rain", "sky",
    "who", "what", "which", "show", "tell", "compare", "why", "how", "the", "and", "with",
}
_PRONOUNS = {"he", "she", "him", "her", "his", "hers", "they", "them", "their", "theirs"}
_PRONOUN_PHRASES = re.compile(
    r"\b(?:this|that|the same|selected) (?:candidate|person|one|applicant|profile|resume|resume)\b", re.IGNORECASE
)
_ORDINALS = {
    "first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "fourth": 3, "4th": 3, "fifth": 4, "5th": 4,
}
_ORDINAL_RE = re.compile(
    r"\b(?:the )?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)(?: (?:one|candidate|person|of them))?\b"
    r"|\b(?:number|no\.?|#)\s?([1-5])\b",
    re.IGNORECASE,
)
_TOP_N = re.compile(r"\b(?:the )?top (two|three|2|3)\b", re.IGNORECASE)
_WORDS = re.compile(r"[A-Za-z][A-Za-z'’-]*")


@dataclass
class Candidate:
    candidate_id: str
    name: str | None
    file_name: str | None = None


@dataclass
class Resolution:
    candidate_ids: list[str] = field(default_factory=list)
    # A name, or a part of one, several people share: (what was said, the matching candidates).
    ambiguous: list[tuple[str, list[Candidate]]] = field(default_factory=list)


def _phrase(name: str) -> re.Pattern[str]:
    parts = [re.escape(p) for p in name.split()]
    return re.compile(r"(?<![A-Za-z])" + r"\s+".join(parts) + r"(?![A-Za-z])", re.IGNORECASE)


def _same_name(c: Candidate, people: list[Candidate]) -> list[Candidate]:
    name = (c.name or "").strip().lower()
    return [o for o in people if name and (o.name or "").strip().lower() == name]


_NTH = ("first", "second", "third", "fourth", "fifth")


def labels(people: list[Candidate]) -> dict[str, str]:
    """How each person is written when they must be told apart: the name, and
    for people who share it, the file they came from ("Asha Rao (cv.pdf)").
    `people` is in the order they were added."""
    out: dict[str, str] = {}
    for c in people:
        name = (c.name or "").strip()
        same = _same_name(c, people)
        if len(same) < 2:
            out[c.candidate_id] = name
            continue
        file_name = (c.file_name or "").strip()
        nth = same.index(c)
        added = f"added {_NTH[nth] if nth < len(_NTH) else f'number {nth + 1}'}"
        alone = file_name and sum(1 for o in same if (o.file_name or "").strip().lower() == file_name.lower()) == 1
        out[c.candidate_id] = f"{name} ({file_name})" if alone else f"{name} ({file_name + ', ' if file_name else ''}{added})"
    return out


def pick(query: str, people: list[Candidate]) -> tuple[str, list[str]]:
    """The request with any label written as the plain name, and who the labels meant."""
    chosen: list[str] = []
    if "(" not in (query or ""):
        return query, chosen
    names = {c.candidate_id: (c.name or "").strip() for c in people}
    for cid, label in sorted(labels(people).items(), key=lambda kv: -len(kv[1])):
        if label == names[cid]:
            continue
        query, n = re.subn(re.escape(label), lambda _m, name=names[cid]: name, query, flags=re.IGNORECASE)
        if n:
            chosen.append(cid)
    return query, chosen


def choices(query: str, asked: tuple[str, list[Candidate]], people: list[Candidate]) -> list[tuple[str, str]]:
    """Each person it could be: the label to show, and the whole request again
    with that person named, so choosing one carries on with what was asked."""
    said, matches = asked
    named = labels(people)
    out = []
    for c in matches:
        label = named.get(c.candidate_id) or (c.name or "").strip()
        out.append((label, _phrase(said).sub(lambda _m, label=label: label, query, count=1)))
    return out


def answered(query: str, history: list[Any] | None) -> str:
    """A choice the last answer offered, typed instead of pressed, means the
    whole request it stands for."""
    q = (query or "").strip().rstrip(".!").casefold()
    for entry in reversed(history or []):
        if getattr(entry, "role", None) not in ("assistant", "twin"):
            continue
        for block in getattr(entry, "blocks", None) or []:
            if isinstance(block, dict) and block.get("type") == "clarification" and block.get("sends"):
                for shown, send in zip(block.get("suggestions") or [], block["sends"]):
                    if q == str(shown).casefold():
                        return str(send)
        break
    return query


def unread_names(query: str, people: list[Candidate], resolution: Resolution) -> bool:
    """Whether an everyday word in the request ("grace") is also the name of
    someone not resolved yet, so who was meant has to be read properly."""
    words = {re.sub(r"['’]s?$", "", w).lower() for w in _WORDS.findall(query or "")} & _COMMON_WORDS
    known = set(resolution.candidate_ids) | {c.candidate_id for _, ms in resolution.ambiguous for c in ms}
    return any(c.candidate_id not in known and words & {p.lower() for p in (c.name or "").split()} for c in people)


def last_listed(history: list[Any] | None) -> list[str]:
    """Candidate ids, in order, from the most recent answer that showed people."""
    for entry in reversed(history or []):
        if getattr(entry, "role", None) not in ("assistant", "twin"):
            continue
        ids: list[str] = []
        for block in getattr(entry, "blocks", None) or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "candidate_list":
                ids += [str(c.get("candidate_id")) for c in block.get("candidates") or [] if c.get("candidate_id")]
            elif block.get("type") == "comparison_table":
                ids += [str(c.get("candidate_id")) for c in block.get("columns") or [] if c.get("candidate_id")]
            elif block.get("type") in ("candidate_card", "action_confirmation") and block.get("candidate_id"):
                ids.append(str(block["candidate_id"]))
        if ids:
            return list(dict.fromkeys(ids))
    return []


def recent_people(history: list[Any] | None, *, answers: int = 4) -> list[str]:
    """People from the last few answers, oldest first: "compare them" after
    "Tell me about Priya" then "and Kunal?" means those two (chat eval 2.1)."""
    seen: list[str] = []
    scanned = 0
    for i in range(len(history or []) - 1, -1, -1):
        entry = history[i]
        if getattr(entry, "role", None) not in ("assistant", "twin"):
            continue
        scanned += 1
        ids = last_listed([entry])
        if len(ids) == 1 and ids[0] not in seen:
            seen.insert(0, ids[0])
        elif len(ids) > 1 or scanned >= answers:
            break
    return seen


def resolve(
    query: str,
    candidates: list[Candidate],
    *,
    classifier_names: list[str] | None = None,
    selected_candidate_id: str | None = None,
    history: list[Any] | None = None,
    chosen: list[str] | None = None,
) -> Resolution:
    """`chosen`: people the recruiter already picked by label (`pick`)."""
    out = Resolution()
    q = query or ""

    def told_apart(matches: list[Candidate]) -> list[str]:
        """Which of several people with one name is meant: the one picked, else the one whose page is open."""
        picked = [c.candidate_id for c in matches if c.candidate_id in (chosen or [])]
        if picked:
            return picked
        one_name = len(_same_name(matches[0], matches)) == len(matches)
        return [c.candidate_id for c in matches if one_name and c.candidate_id == str(selected_candidate_id)]

    def add(cid: str) -> None:
        if cid not in out.candidate_ids:
            out.candidate_ids.append(cid)

    named = [c for c in candidates if c.name and c.name.strip()]

    # 1. Full names, from the request and from the classifier.
    claimed_spans: list[tuple[int, int]] = []
    for c in sorted(named, key=lambda c: len(c.name), reverse=True):
        spans = [m.span() for m in _phrase(c.name.strip()).finditer(q)]
        if not spans or any(s <= spans[0][0] < e for s, e in claimed_spans):
            continue
        claimed_spans += spans
        same = _same_name(c, named)
        meant = [c.candidate_id] if len(same) == 1 else told_apart(same)
        for cid in meant:
            add(cid)
        if not meant:
            out.ambiguous.append((c.name.strip().lower(), same))
    for raw in classifier_names or []:
        full = [c for c in named if c.name.strip().lower() == raw.strip().lower()]
        if len(full) == 1:
            add(full[0].candidate_id)

    # 2. Single name parts written as proper nouns, or that the classifier
    #    read as a name (recruiters often type in lower case).
    classifier_tokens = {t.lower() for raw in classifier_names or [] for t in raw.split()}
    for m in _WORDS.finditer(q):
        if any(s <= m.start() < e for s, e in claimed_spans):
            continue
        word = re.sub(r"['’]s?$", "", m.group(0))  # "anita's evaluation?" names Anita
        low = word.lower()
        said_as_name = low in classifier_tokens
        # Recruiters type names in lower case ("compare kunal and divya"): a
        # lower-case word counts when it is someone's name part and not an
        # everyday word (chat eval 2.1: these went to the model, or nowhere).
        if len(low) < 3 or not (said_as_name or low not in _COMMON_WORDS):
            continue
        matches = [c for c in named if low in [p.lower() for p in c.name.split()]]
        if len(matches) == 1:
            add(matches[0].candidate_id)
        elif len(matches) > 1 and not any(c.candidate_id in out.candidate_ids for c in matches):
            meant = told_apart(matches)
            for cid in meant:
                add(cid)
            if not meant and not any(matches[0] in ms for _, ms in out.ambiguous):
                out.ambiguous.append((low, matches))

    # Keep them in the order they were named: "the first one" in the next
    # question means the first person the recruiter said (chat eval fu-07).
    def said_at(cid: str) -> int:
        name = next(c.name for c in named if c.candidate_id == cid)
        hits = [m.start() for p in (name, *name.split()) if (m := _phrase(p).search(q))]
        return min(hits) if hits else len(q)

    out.candidate_ids.sort(key=said_at)

    # "Compare this candidate with Divya": the selected person, and the one
    # named (chat eval 2.1: only Divya was read, so the Twin asked who to
    # compare her with). Only the explicit phrases; "her" may mean the name.
    if out.candidate_ids and selected_candidate_id and _PRONOUN_PHRASES.search(q):
        if str(selected_candidate_id) not in out.candidate_ids:
            out.candidate_ids.insert(0, str(selected_candidate_id))

    if out.candidate_ids or out.ambiguous:
        return out

    # 3. Ordinals over the last list shown.
    listed = last_listed(history)
    if listed:
        top = _TOP_N.search(q)
        if top:
            n = {"two": 2, "three": 3}.get(top.group(1).lower(), None) or int(top.group(1))
            for cid in listed[:n]:
                add(cid)
            return out
        for m in _ORDINAL_RE.finditer(q):
            idx = _ORDINALS[m.group(1).lower()] if m.group(1) else int(m.group(2)) - 1
            if 0 <= idx < len(listed):
                add(listed[idx])
        if out.candidate_ids:
            return out

    # 4. Pronouns. "Compare them" after a list means that list; "him",
    #    "her", "this candidate" mean the selected person.
    words = {w.lower() for w in _WORDS.findall(q)}
    plural = bool(words & {"they", "them", "their", "theirs", "both"})
    recent = recent_people(history) if plural and len(listed) < 2 else []
    if plural and len(listed) >= 2:
        for cid in listed[:5]:
            add(cid)
    elif len(recent) >= 2:
        for cid in recent[-2:]:
            add(cid)
    elif words & _PRONOUNS or _PRONOUN_PHRASES.search(q):
        if selected_candidate_id:
            add(str(selected_candidate_id))
        elif len(listed) == 1:
            add(listed[0])
    return out
