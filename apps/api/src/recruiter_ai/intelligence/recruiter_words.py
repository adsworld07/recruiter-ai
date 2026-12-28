"""What the recruiter actually said, and deterministic checks of drafts against it.

A model writes the job description and proposes what to look for. It may
phrase things; it may not invent facts about the company (candidates read them
as true) or must-haves nobody asked for (they count against people).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

_FILLER = {"a", "an", "and", "as", "at", "for", "in", "of", "on", "or", "the", "to", "with", "experience", "skills", "strong"}

# Claims every company makes. Kept only when the recruiter said them.
_STOCK_CLAIM = re.compile(
    r"\b(?:(?:fast|rapidly)[- ]growing|growing (?:\w+ ){0,2}(?:company|team|business|organi[sz]ation|startup)|fast[- ]paced"
    r"|(?:market|industry|world)[- ](?:leading|class)|leading (?:\w+ ){0,2}(?:company|provider|platform)|cutting[- ]edge"
    r"|(?:our|the|a) (?:\w+ ){0,2}culture|our (?:mission|vision|values|investors|funding)"
    r"|(?:our|the) (?:team|company) (?:values|believes|prides)|we (?:value|believe|pride)|well[- ]funded|(?:venture|vc)[- ]backed"
    r"|series [a-e]|millions of|established (?:company|team)|innovative (?:\w+ ){0,2}(?:company|team|client|business|firm|startup)"
    r"|passionate (?:team|about)|(?:great|competitive|generous|attractive|excellent) (?:\w+ ){0,2}(?:salary|pay|package|compensation|benefits)"
    r"|(?:collaborative|supportive|dynamic|vibrant) (?:\w+ ){0,2}(?:environment|culture|model|team|workplace|setting)"
    r"|(?:technology|tech|software) company)\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_PLACE_OR_TERMS = re.compile(
    r"\b(?:location|located|based|relocat\w*|on-?site|hybrid|remote|office|notice period|full[- ]time|part[- ]time|salary)\b",
    re.IGNORECASE,
)
_NEAR = re.compile(r"\b(?:lives?|resides?|proximity|commut\w+|within \d+ (?:min\w*|miles?|km))\b", re.IGNORECASE)
_LEVEL = re.compile(r"\b(?:years?|yrs?|level|seniority|senior|junior|mid)\b", re.IGNORECASE)
_INSISTS_ON_PLACE = re.compile(
    r"\b(?:must|needs? to|ha(?:ve|s) to|required to|only)\b(?!\s*[,;:])[^.\n]{0,40}"
    r"\b(?:based|located|live|living|relocat\w*|on-?site|office|in person|join|be (?:in|near)|(?:to|can) move)\b",
    re.IGNORECASE,
)
_NOT_NEEDED = re.compile(
    r"\b(?:not(?!\s+(?:negotiable|optional))|never|no(?!\s+(?:exceptions?|flexibility))|nobody|no one|without|cannot)\b|n['’]t\b", re.IGNORECASE)
# "3 days in the office is mandatory"; "Hard rule", when that was the question.
_FIRM_WORDS = (r"mandatory|compulsory|strict(?:ly)?|non[- ]?negotiable|not (?:negotiable|optional)|deal[- ]?breaker|hard (?:rule|requirement)"
               r"|no (?:exceptions?|flexibility)|(?:is|are) (?:a must|required|essential)")
_FIRM = re.compile(rf"\b(?:{_FIRM_WORDS})\b", re.IGNORECASE)
# "3 days in the London office, thats a must": said on its own, of what came just before.
_FIRM_ABOUT_THAT = re.compile(
    r"\s*(?:(?:and|so)\s+)?(?:(?:that|this|it|which|they|these|those)(?:['’]?s|\s+is|\s+are)?\s+)?(?:(?:a|an)\s+)?(?:(?:real|hard|absolute|total)\s+)?"
    rf"(?:must(?:[- ]have)?|required|requirement|essential|{_FIRM_WORDS})(?:\s+(?:for\s+(?:them|us|me|this(?:\s+one)?|the\s+client)|please|pls|btw))?\s*",
    re.IGNORECASE)
_AGREED = re.compile(r"\s*yes\b|\b(?:must|required|essential)\b", re.IGNORECASE)
_ANSWERED = re.compile(r"Decision on '(.*?)': ([^\n]*)")
_YEARS = re.compile(r"\d+\s*\+?\s*(?:(?:-|–|to)\s*\d+)?\s*\+?\s*(?:years?|yrs?)", re.IGNORECASE)


# How soon the client wants the hire. It says when to hire, never whom.
_HIRE_SOON = re.compile(
    r"\b(?:someone|somebody|hires?|hired|hiring|start|starts|join|fill(?:ed)?|closed?|needs?|needed|wants?|role|position)\b[^.\n]{0,24}"
    r"\b(?:fast|quick|quickly|asap|urgent|urgently|soon|immediately|yesterday)\b|\b(?:asap|urgent(?:ly)?)\b",
    re.IGNORECASE,
)
_SPEED = re.compile(r"\b(?:fast|quick(?:ly)?|rapid(?:ly)?|pace[ds]?|speed|urgen\w+|immediate(?:ly)?)\b", re.IGNORECASE)


def recruiter_words(description: str | None, messages: Iterable[Any] = ()) -> str:
    """Everything the recruiter wrote about the role; never the Twin's replies."""
    return "\n".join([description or "", *(m.content for m in messages if m.role == "user")])


def answers_only(message: str) -> str:
    """The recruiter's message without the Twin's question an answer repeats."""
    return re.sub(r"Decision on '.*?': ", "", message.replace("[Structured Answers Provided]:", ""))


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[\w+#.]*[\w+#]", text.lower()))


def said(quote: str | None, words: str) -> bool:
    """True when the recruiter wrote `quote` (case, spacing and punctuation aside)."""
    q = _norm(quote or "")
    return bool(q) and f" {q} " in f" {_norm(words)} "


def without_unsaid_claims(text: str | None, words: str) -> str:
    """`text` without sentences that make a stock claim about the company the recruiter never made."""
    lines = []
    for line in (text or "").split("\n"):
        kept = [s for s in _SENTENCE.split(line) if all(said(m.group(0), words) for m in _STOCK_CLAIM.finditer(s))]
        lines.append(" ".join(kept).strip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def lines_said(lines: list[str], words: str) -> list[str]:
    """Bullets without those that make a stock claim the recruiter never made."""
    return [line for line in lines if all(said(m.group(0), words) for m in _STOCK_CLAIM.finditer(line))]


_THE_PAY = re.compile(
    r"^\W*(?:annual|base|gross)?\s*(?:salary|pay|compensation|ctc|remuneration|package)(?:\s+(?:range|band|package))?\s*"
    r"(?:of|is|from|between|:|-|–)?\s*(?:up to\s+)?(?:inr|rs\.?|gbp|usd|eur|[£$€₹])?\s*\d", re.IGNORECASE)


def not_the_pay(lines: list[str]) -> list[str]:
    """What is asked of the person, without what the job pays: the page has its own place for that."""
    return [line for line in lines if not _THE_PAY.match(line)]


def with_alternatives(skills: list[str], words: str) -> list[str]:
    """"Java, Kotlin or Go" is one thing to know, not three. Skills the recruiter
    joined with "or" (or a slash) stay joined, where the first of them stood."""

    def written(skill: str) -> str:
        # "postgres" for PostgreSQL: a clear beginning of a single long word.
        forms = [skill] + ([skill[:n] for n in range(len(skill) - 1, 4, -1)] if skill.isalpha() else [])
        return "(?:" + "|".join(re.escape(f) for f in forms) + ")"

    plain = [s for s in skills if s.strip()]
    if len(plain) < 2:
        return skills
    one = "(?<![\\w+#.])(?:" + "|".join(written(s) for s in sorted(plain, key=len, reverse=True)) + ")(?![\\w+#])"
    listed = re.compile(rf"{one}(?:\s*,\s*{one})*(?:\s*,?\s+or\s+|\s*/\s*){one}(?:\s*/\s*{one})*", re.IGNORECASE)
    out = list(skills)
    for m in listed.finditer(words):
        named = [s for s in plain if re.search(rf"(?<![\w+#.]){written(s)}(?![\w+#])", m.group(0), re.IGNORECASE)]
        if len(named) < 2 or not all(s in out for s in named):
            continue
        at = min(out.index(s) for s in named)
        out = [s for s in out if s not in named]
        out.insert(at, f"{', '.join(named[:-1])} or {named[-1]}")
    return out


def newly_asked(message: str, current: dict[str, Any]) -> set[str]:
    """The words in the recruiter's newest message that the draft doesn't have
    yet. A question the Twin asked is not part of their answer."""
    theirs = answers_only(message)
    have = set(_norm(" ".join(" ".join(v) if isinstance(v, list) else str(v or "") for v in current.values())).split())
    return {t for t in _norm(theirs).split() if len(t) > 1 and t not in have and t not in _FILLER}


_COURTESY = {"ok", "okay", "thanks", "thank", "you", "looks", "look", "good", "great", "fine", "perfect", "yes", "no", "please", "it", "its",
             "is", "that", "that's", "this", "now", "publish", "ahead", "nice", "all", "done", "me", "i", "we"}


def asks_something(message: str, current: dict[str, Any]) -> bool:
    """The newest message says something the draft doesn't, beyond "ok thanks"."""
    return bool(newly_asked(message, current) - _COURTESY)


_NUMBERS = {w: str(n) for n, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split(), start=1)}


def years_left_out(stated: list[str], page: list[str], words: str) -> list[str]:
    """Of the requirements `stated`, those with years the recruiter gave ("5+ yrs")
    that the page never mentions. Applicants are read against them, so they are told."""
    digits = re.compile(rf"\b({'|'.join(_NUMBERS)})(?=\s*\+?\s*(?:years?|yrs?))", re.IGNORECASE)
    on_page = _years(digits.sub(lambda m: _NUMBERS[m.group(1).lower()], "\n".join(page)))
    return [s for s in stated if (_years(s) & _years(words)) - on_page]


def says_any(value: Any, tokens: set[str]) -> bool:
    text = " ".join(value) if isinstance(value, list) else str(value or "")
    return bool(tokens & set(_norm(text).split()))


def company_context(text: str | None, quotes: list[str], words: str) -> str | None:
    """The company paragraph, only when the recruiter's own words support it."""
    if not any(said(q, words) and len(_norm(q).split()) >= 2 for q in quotes):
        return None
    return without_unsaid_claims(text, words) or None


def _named(name: str, words: str) -> bool:
    """Every telling word of the requirement's name is in what the recruiter wrote."""
    tokens = [t for t in _norm(name).split() if t not in _FILLER]
    have = set(_norm(words).split())
    return bool(tokens) and all(t in have for t in tokens)


def _years(text: str) -> set[str]:
    return {" ".join(re.findall(r"\d+", m.group(0))) for m in _YEARS.finditer(text)}


# "They sell HR software", "my client does payments".
_ABOUT_CLIENT = re.compile(
    r"\b(?:they|(?:the|my|our|this|a)\s+(?:[\w-]+\s+){0,3}(?:client|company|firm|business|startup))\s+(?:(?:mostly|mainly|also)\s+)?"
    r"(?:sells?|makes?|does|do|offers?|provides?)\b",
    re.IGNORECASE,
)
_ASKS = re.compile(r"\b(?:must|needs?|wants?|should|has to|have to|looking for)\b", re.IGNORECASE)


def only_about_the_client(quote: str | None, words: str) -> bool:
    """The recruiter's words behind a requirement say what the client does, and
    nothing about the person. A must-have of it would count against people for
    something nobody asked of them."""
    parts = [part for part in re.split(r"[.\n;,]", words) if said(quote, part)]
    return bool(parts) and all(_ABOUT_CLIENT.search(part) and not _ASKS.search(part) for part in parts)


def only_sold_by_the_client(line: str, words: str) -> bool:
    """A line on the job page asks for what the client sells ("they sell HR
    software"), and the recruiter never asked it of the person."""
    parts = re.split(r"[.\n;,]", words)
    for part in parts:
        about = _ABOUT_CLIENT.search(part)
        thing = _norm(part[about.end():]) if about and not _ASKS.search(part) else ""
        if thing and said(thing, line) and not any(said(thing, other) for other in parts if other is not part):
            return True
    return False


def insists_on_place(words: str) -> bool:
    """The recruiter said the place is a must: in their own words ("must be in
    Pune", "the office days are mandatory"), or by answering the Twin's question
    about it. What the Twin asked is never taken for what they said."""
    for question, answer in _ANSWERED.findall(words):
        if _PLACE_OR_TERMS.search(f"{question} {answer}") and not _NOT_NEEDED.search(answer) and (_FIRM.search(answer) or _AGREED.search(answer)):
            return True
    for line in re.split(r"[.\n;]", _ANSWERED.sub("", words)):
        for m in _INSISTS_ON_PLACE.finditer(line):
            if not _NOT_NEEDED.search(line[line.rfind(",", 0, m.start()) + 1 : m.end()]):
                return True
        if any(_FIRM.search(part) and _PLACE_OR_TERMS.search(part) and not _NOT_NEEDED.search(part) for part in line.split(",")):
            return True
    parts = [p for p in re.split(r"[.\n;:,()]|\s[-–—]\s", _ANSWERED.sub("", words)) if p.strip()]
    return any(_FIRM_ABOUT_THAT.fullmatch(that) and _PLACE_OR_TERMS.search(place) and not _NOT_NEEDED.search(place)
               for place, that in zip(parts, parts[1:], strict=False))


def only_what_was_asked(characteristics: list[Any], words: str) -> list[Any]:
    """A must-have stays one only when the recruiter asked for it.

    Level, place and terms describe the job: they are must-haves only when the
    recruiter insisted ("at least 5 years", "must be based in Pune"). A number
    of years nobody mentioned is dropped. Anything else unasked becomes a
    nice-to-have, which never counts against a person; the recruiter can raise it.
    """
    out = []
    years_said = _years(words)
    for c in characteristics:
        years = _years(f"{c.name}. {c.description or ''}")
        unsaid_years = bool(years - years_said)
        if unsaid_years and _LEVEL.search(c.name):
            continue
        if _SPEED.search(c.name) and _HIRE_SOON.search(c.recruiter_quote or "") and not _SPEED.search(_HIRE_SOON.sub(" ", words)):
            continue
        if _PLACE_OR_TERMS.search(c.name):
            asked = insists_on_place(words)
        elif _LEVEL.search(c.name):
            asked = bool(years_said)
        else:
            asked = (not unsaid_years and (said(c.recruiter_quote, words) or _named(c.name, words))
                     and not only_about_the_client(c.recruiter_quote, words))
        if c.importance == "must_have" and not asked:
            c = c.model_copy(update={"importance": "preferred", "source": "inferred"})
        out.append(c)
    return out


def _text(c: Any) -> str:
    return f"{c.name} {c.recruiter_quote or ''}"


def figures(c: Any) -> set[str]:
    """The figures asked for, years aside."""
    return set(re.findall(r"\d+", _YEARS.sub(" ", _text(c))))


def with_figures(characteristics: list[Any], pairs: Iterable[tuple[str, str]]) -> list[Any]:
    """"Big sites" and then "5m or more" is one thing asked for: the figure says what
    "big" means. The model says which belongs to which (`pairs`: figure, loose word);
    it holds only when one has a figure, the other has none of its own, it is needed
    at least as much, and no years are hidden by it. Both descriptions are kept."""
    out = list(characteristics)
    for figure, word in pairs:
        exact, loose = (next((c for c in out if c.name == name), None) for name in (figure, word))
        if exact is None or loose is None or exact is loose or not figures(exact) or figures(loose):
            continue
        if exact.importance != "must_have" and loose.importance == "must_have":
            continue
        if _years(_text(loose)) - set().union(*(_years(_text(c)) for c in out if c is not loose)):
            continue
        means = (exact.description or exact.name).strip()
        one = loose.model_copy(update={
            "name": exact.name if re.search(r"\d", exact.name) else loose.name,
            "description": f"{(loose.description or loose.name).strip().rstrip('.')}. Here that means: {means[:1].lower()}{means[1:]}",
            "importance": exact.importance,
        })
        first = min(out.index(exact), out.index(loose))
        out = [c for c in out if c is not exact and c is not loose]
        out.insert(first, one)
    return out


def with_insisted_place(characteristics: list[Any], words: str, understood: Iterable[Any]) -> list[Any]:
    """A place the recruiter insisted on ("must be able to get to the London office")
    is a must-have, even when the draft of who to look for left it out. `understood`
    is what the first reading of their words asked for. Never from a sentence that
    says it isn't needed, and never when the draft already has it."""
    if not characteristics or not insists_on_place(words) or any(
            _PLACE_OR_TERMS.search(c.name) or _NEAR.search(f"{c.name}. {c.description or ''}") for c in characteristics):
        return characteristics
    place = next((r for r in understood if r.type == "constraint" and r.importance == "must_have" and _PLACE_OR_TERMS.search(r.name)), None)
    if place is None:
        return characteristics
    asked = characteristics[0].model_copy(update={
        "name": place.name, "description": place.description or place.name, "importance": "must_have", "source": "explicit",
        "why_it_matters": None, "recruiter_quote": None})
    return [*characteristics, asked]


_HOW_STRICT = re.compile(r"\b(?:strict\w*|required|mandatory|must[- ]have|nice[- ]to[- ]have|preferred|flexible)\b", re.IGNORECASE)
_RANKED = re.compile(r"\b(?:a\s+plus|plus|bonus|nice\s+to\s+have|good\s+to\s+have|preferred|optional|must|has\s+to|have\s+to|required|mandatory)\b", re.IGNORECASE)
_ASKING = {"how", "strict", "strictly", "should", "we", "be", "about", "is", "are", "or", "required", "mandatory", "preferred", "flexible", "must", "have",
           "nice", "to", "the", "a", "an", "of", "for", "in", "on", "with", "experience", "background", "skills", "knowledge", "requirement", "this", "that",
           "candidate", "candidates", "do", "you", "they", "need", "needs", "hard", "just", "role", "and", "as", "it"}


def already_ranked(question: str, words: str) -> bool:
    """The question asks how strict to be about something, and the recruiter has said
    ("SaaS experience is a plus", "must have run Kafka")."""
    if not _HOW_STRICT.search(question):
        return False
    about = {t for t in _norm(question).split() if t not in _ASKING and len(t) > 1}
    return bool(about) and any(
        _RANKED.search(part) and about & set(_norm(part).split()) for part in re.split(r"[.\n;,]", words))
