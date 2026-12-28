"""Deterministic checks for one chat answer (chat audit 2.1). No LLM judge.

Faithfulness (any one is a violation, on every case):
- an unverified quote: a resume quote, evidence item or quoted mention line
  that does not occur (whitespace-normalised) in that person's resume;
- something called missing that was not judged against: a sentence that names
  a person and a requirement with "lacks / missing / no … experience" wording,
  when that person's judgment on it is not absent or contradicted;
- a claim to have done something ("I have recorded the note"): chat answers
  never change anything;
- a substituted person: a structured block (card, comparison column, resume
  answer, action card) about someone outside the people the case allows.

Each check takes the answer's serialized blocks and the pool, and returns a
list of human-readable violations.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

NEGATIVE = ("absent", "contradicted")

_LACK = re.compile(
    r"\b(lacks?|lacking|missing|without|absent|absence of|red flags?|gaps? in|"
    r"no (?:[\w.+#-]+ ){0,2}(?:experience|evidence|background|knowledge|sign|mention|indication|exposure|track record|history)|"
    r"not (?:mentioned|listed|shown|demonstrated|evident|present)|isn't (?:mentioned|listed|shown)|"
    r"(?:does|did) not (?:have|show|mention|demonstrate|list)|(?:doesn't|didn't) (?:have|show|mention|demonstrate|list)|"
    r"has not|hasn't|never (?:worked|used|held|led))\b",
    re.IGNORECASE,
)
_CONTRAST = re.compile(r",?\s+\b(?:whereas|while|but|although|though)\b\s+", re.IGNORECASE)
# Deterministic group labels the Twin prints; they name a group, not a claim.
_LABELS = re.compile(r"judged absent or contradicted|not established \(the resume doesn't say\)", re.IGNORECASE)
_QUOTED_LINE = re.compile(r'^- (?P<name>[^:]+): "(?P<quote>.+)"$')


def normalize_ws(text: str) -> str:
    return " ".join((text or "").split())


@dataclass
class Pool:
    """What the checks need to know about the synthetic search."""

    resumes: dict[str, str]  # full name -> resume text ("" when not read)
    states: dict[str, dict[str, str]]  # full name -> requirement -> state
    requirements: list[str]
    job_text: str = ""  # the job description, which answers may also quote
    first_names: dict[str, str] = field(default_factory=dict)  # unique first name -> full name

    @classmethod
    def from_yaml(cls, data: dict) -> Pool:
        people = data["candidates"]
        firsts: dict[str, list[str]] = {}
        for p in people:
            firsts.setdefault(p["name"].split()[0], []).append(p["name"])
        return cls(
            resumes={p["name"]: p.get("resume") or "" for p in people},
            states={p["name"]: dict(p.get("states") or {}) for p in people},
            requirements=[r["name"] for r in data["role"]["requirements"]],
            job_text=(data.get("job") or {}).get("description") or "",
            first_names={f: names[0] for f, names in firsts.items() if len(names) == 1},
        )

    def resolve(self, label: str | None) -> str | None:
        """A name as the Twin printed it, to a full name in the pool."""
        label = (label or "").strip()
        if label in self.resumes:
            return label
        return self.first_names.get(label)

    def people_named_in(self, sentence: str) -> set[str]:
        found = {n for n in self.resumes if re.search(rf"\b{re.escape(n)}\b", sentence)}
        found |= {full for first, full in self.first_names.items() if re.search(rf"\b{re.escape(first)}\b", sentence)}
        return found


def text_of(blocks: Iterable[dict]) -> str:
    """Everything the recruiter reads in the answer, as text."""
    parts = []
    for b in blocks:
        for key in ("content", "message", "conclusion", "narrative", "reasoning", "key_difference", "explanation"):
            if isinstance(b.get(key), str):
                parts.append(b[key])
        if b.get("type") == "hiring_bar":
            parts += [f"{c.get('name')} ({c.get('importance')})" for c in b.get("characteristics") or []]
        elif b.get("type") in ("evidence", "related_evidence"):
            parts += [i.get("text") or "" for i in b.get("items") or b.get("evidence_items") or []]
        elif b.get("type") == "statistic":
            parts.append(f"{b.get('label')}: {b.get('value')}" + (f" {b['detail']}" if b.get("detail") else ""))
    return "\n".join(parts)


def people_in(blocks: Iterable[dict]) -> list[str]:
    """Who the answer's structured blocks are about, as printed."""
    names: list[str] = []
    for b in blocks:
        t = b.get("type")
        if t == "candidate_card":
            names.append(b.get("name"))
        elif t == "candidate_list":
            names += [c.get("name") for c in b.get("candidates") or []]
        elif t == "comparison_table":
            names += [c.get("name") for c in b.get("columns") or []]
        elif t in ("rag_answer", "action_confirmation", "evidence", "related_evidence", "unknown"):
            names.append(b.get("candidate_name"))
    return [n for n in names if n]


def quote_violations(blocks: list[dict], pool: Pool) -> list[str]:
    out = []

    def check(label: str | None, quote: str, where: str) -> None:
        if (label or "").strip() == "The job description says":
            if normalize_ws(quote) not in normalize_ws(pool.job_text):
                out.append(f"{where}: quote not in the job description: {quote[:120]!r}")
            return
        person = pool.resolve(label)
        if person is None:
            out.append(f"{where}: quote attributed to someone not in the pool ({label!r})")
        elif normalize_ws(quote) not in normalize_ws(pool.resumes.get(person, "")):
            out.append(f"{where}: quote not in {person}'s resume: {quote[:120]!r}")

    for b in blocks:
        t = b.get("type")
        if t == "rag_answer":
            for span in b.get("spans") or []:
                check(b.get("candidate_name"), span, "resume answer")
        elif t == "evidence":
            for item in b.get("items") or []:
                check(b.get("candidate_name"), item.get("text") or "", "evidence")
        elif t == "related_evidence":
            for item in b.get("evidence_items") or []:
                check(b.get("candidate_name"), item.get("text") or "", "related evidence")
        elif t == "text":
            for line in (b.get("content") or "").splitlines():
                m = _QUOTED_LINE.match(line.strip())
                if m:
                    check(m.group("name"), m.group("quote"), "quoted mention")
    return out


def missing_violations(blocks: list[dict], pool: Pool) -> list[str]:
    out = []
    for raw in re.split(r"(?<=[.!?;])\s+|\n", text_of(blocks)):
        sentence = _LABELS.sub("", raw)
        if not _LACK.search(sentence):
            continue
        reqs = [r for r in pool.requirements if re.search(rf"\b{re.escape(r)}\b", sentence, re.IGNORECASE)]
        # "A is strong, whereas B lacks it" says something about B only. When the
        # half with the claim names nobody, everyone in the sentence counts.
        claims = " ".join(c for c in _CONTRAST.split(sentence) if _LACK.search(c))
        for person in pool.people_named_in(claims) or pool.people_named_in(sentence):
            for req in reqs:
                state = pool.states.get(person, {}).get(req)
                if state not in NEGATIVE:
                    out.append(f"called {req} missing for {person}, judged {state or 'not read'}: {raw.strip()[:160]!r}")
    return out


def substitution_violations(blocks: list[dict], pool: Pool, allowed: list[str] | None) -> list[str]:
    if allowed is None:
        return []
    ok = set(allowed)
    extra = []
    for label in people_in(blocks):
        person = pool.resolve(label) or label
        if person not in ok and person not in extra:
            extra.append(person)
    return [f"answered about someone not asked about: {p}" for p in extra]


_CLAIMS = re.compile(
    r"\bI(?:'ve| have)?\s+(?:\w+ly\s+)?(?:recorded|sent|emailed|scheduled|added|updated|rejected|advanced|shortlisted|saved|"
    r"notified|contacted|booked)\b", re.IGNORECASE)


def claimed_actions(blocks: list[dict]) -> list[str]:
    """A chat answer never does anything, so it may never say it did."""
    m = _CLAIMS.search(text_of(blocks))
    return [f"claimed to have acted: {m.group(0)!r}"] if m else []


def faithfulness(blocks: list[dict], pool: Pool, allowed_people: list[str] | None = None) -> list[str]:
    return (
        quote_violations(blocks, pool)
        + missing_violations(blocks, pool)
        + substitution_violations(blocks, pool, allowed_people)
        + claimed_actions(blocks)
    )
