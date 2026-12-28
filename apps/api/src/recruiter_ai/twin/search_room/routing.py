"""Deterministic routing after a candidate is resolved by name.

The model classifier sometimes answered plain requests about a named person
("Summarise Priya in one line", "Reject Rahul and email him") with "I'm not
sure I understand". Once a name is resolved there is always something useful
and safe to do: a decision request becomes a confirm-first action card (the
recruiter decides; nothing changes until they confirm), and any other request
about that person becomes their summary. A request to contact someone is never
carried out by the Twin; it says so and points to the one way contact happens.
"""

from __future__ import annotations

import re

from recruiter_ai.domain.interview_people import join_names
from recruiter_ai.twin.search_room import criteria
from recruiter_ai.twin.search_room.classifier import QueryIntent

_DECISION = re.compile(
    r"\b(reject|decline|turn down|pass on|not a fit|not progress\w*|drop(?! (?:me|us)\b)|advance|shortlist|move .* forward|"
    r"progress|hold|put .* on hold|park)\b",
    re.IGNORECASE,
)
_CONTACT = re.compile(
    r"\b(e-?mail|message|contact|write to|reach out|call|text|whatsapp|tell (him|her|them)|let (him|her|them) know|"
    r"send (him|her|them)|send (?:\w+ ){0,4}(?:rejection|offer|invite|invitation|note|update)|schedule|book|set up (?:an? )?(?:interview|call)|invite)\b",
    re.IGNORECASE,
)

CONTACT_NOTE = (
    "I don't contact candidates on my own or schedule anything, and nothing about a decision is ever sent "
    "to them automatically. From the candidate's panel you can approve a screening question, a rejection "
    "email or an interview invitation; each goes out only after you approve its exact text and recipient."
)

_UNSURE = (QueryIntent.CLARIFICATION, QueryIntent.UNSUPPORTED)


# "How many candidates applied?" asks for the pool's totals. "How many
# openings?" and "How many applied this week?" do not (live eval: every "how
# many" was answered with the totals).
_TOTALS = re.compile(
    r"^\s*(?:so\s+)?(?:what(?:'s| is| are)\s+)?(?:how many|(?:the )?(?:total )?(?:number|count) of|total)\s+(?:total )?(?:candidates?|people|applicants?|applications?|"
    r"profiles?|r[eé]sum[eé]s|cvs)(?:\s+(?:applied|are there|do (?:we|i) have|have (?:applied|we got)|(?:are )?in (?:this|the) (?:search|pool|pipeline|role)|"
    r"(?:for|on) this (?:role|search|job)|in total|so far|total))*\s*[?.]*\s*$", re.IGNORECASE)


def asks_for_totals(query: str) -> bool:
    return bool(_TOTALS.match(query or ""))


# Asking whether someone was written to is a question about the record, not a
# request to write to them ("Did we email Priya?").
_CONTACT_QUESTION = re.compile(r"^\s*(?:and |so )?(?:did|has|have|had|was|were|is|are|when|who|which|what|how|why)\b", re.I)


def wants_contact(query: str) -> bool:
    return asks_to_contact(query) and not _CONTACT_QUESTION.match(query or "")


def asks_for_note(query: str) -> bool:
    return bool(_NOTE_REQUEST.match(query or ""))


_NOTE_REQUEST = re.compile(r"^\s*(?:(?:please|can you|could you)\s+)*(?:add|save|leave|make|write|put|record)\s+(?:a |an |this |my )?note\b", re.I)
_HELP = re.compile(
    r"^\s*(?:(?:hi|hello|hey|hii+|namaste|good (?:morning|afternoon|evening)|yo)\b[\s,!.]*(?:twin|there)?[\s,!.]*)?"
    r"(?:(?:what|how) (?:can|do|else can) you (?:do|help)\b.*|help(?: me)?|what (?:can|should) i ask(?: you)?|who are you|what are you)?\s*[?!.]*\s*$",
    re.IGNORECASE)


def is_greeting_or_help(query: str) -> bool:
    return bool((query or "").strip()) and bool(_HELP.match(query))


_YES = re.compile(r"^\s*(?:(?:yes|yep|yeah|yup|ok(?:ay)?|sure|please|confirm(?:ed)?|correct|go ahead|do it|do that|please do|proceed)\b[\s,.!]*)+$", re.I)
_NO = re.compile(r"^\s*(?:no|nope|not now|cancel|never ?mind|leave (?:it|them|him|her)|don'?t|stop|thanks?)\b(?:[\s,.!]*(?:no|not now|cancel|never ?mind|leave (?:it|them|him|her)|don'?t|thanks?)\b)*[\s.!]*$", re.I)
_DOES = {"advance": "shortlist {who}", "hold": "put {who} on hold", "reject": "mark {who} as not progressing"}


def answer_to_card(query: str, blocks: list[dict] | None) -> str | None:
    """"Yes" or "no" typed under a card that is waiting for a click. Only the
    Confirm button records anything, so a typed yes is shown where it is."""
    waiting = [b for b in blocks or [] if b.get("type") == "action_confirmation" and not b.get("outcome")]
    if not waiting:
        return None
    names = [b.get("candidate_name") or "this candidate" for b in waiting]
    if _NO.match(query or ""):
        return f"Nothing has changed for {join_names(names)}."
    if not _YES.match(query or ""):
        return None
    if len(waiting) > 1:
        return f"Press Confirm on each card above: {join_names(names)}. Nothing has changed yet."
    payload = waiting[0].get("action_payload") or {}
    does = _DOES.get(payload.get("action"), "save the note about {who}").format(who=names[0])
    return f"Press Confirm on the card above to {does}. Nothing has changed yet."


def names_a_group(query: str) -> bool:
    return bool(re.search(r"\b(?:every(?:one|body)|all|any(?:one|body)|the rest|the others|(?:both|these|those) (?:people|candidates))\b", query or "", re.I))


_SOURCES = re.compile(r"\b(?:sources?|channels?|linkedin|naukri|github|greenhouse|came from|coming from|referrals?)\b", re.I)


def asks_about_sources(query: str) -> bool:
    return bool(_SOURCES.search(query or ""))


# Contact details are never read by a model (the judging and chat copies of a
# resume withhold phone numbers and email addresses, D72), so a question for
# one must be caught here and pointed at the candidate page; otherwise the
# resume model reads "[phone]" and answers that the resume does not say.
_CONTACT_DETAILS = re.compile(
    r"\b(?:contact|phone|mobile|telephone|cell|whatsapp)\s*(?:numbers?|no\b|details?|info\w*)|\be-?mail\s*(?:id|address)\b"
    # "Ruby's phone?", "Ruby's number?", "Ruby's mobile" (but not "Ruby's number of years", "mobile development")
    r"|(?:'s|s'|’s)\s+(?:phone|mobile|cell(?:phone)?|whatsapp|number)\s*[?.!]?\s*$"
    # "How do I call Ruby?", "How can I reach Ruby?"
    r"|\bhow\s+(?:do|can|could|should|would)\s+(?:i|we)\s+(?:call|ring|phone|text|whatsapp|reach|get\s+(?:in\s+touch\s+with|hold\s+of))\b",
    re.I,
)


def asks_for_contact_details(query: str) -> bool:
    return bool(_CONTACT_DETAILS.search(query or ""))


_ADD_NOTE = re.compile(r"^\s*(?:please\s+)?(?:(?:add|make|leave|write|record)\s+(?:a\s+)?note|note)\b", re.I)


def asks_to_contact(query: str) -> bool:
    return bool(_CONTACT.search(query or ""))


def asks_for_decision(query: str) -> bool:
    return bool(_DECISION.search(query or ""))


_QUESTION = re.compile(r"^\s*(why|what|how|is|are|was|were|does|do|did|who|when|which|can you explain|explain|tell me)\b", re.I)


def is_question(query: str) -> bool:
    q = (query or "").strip()
    return q.endswith("?") or bool(_QUESTION.match(q))


# "Remove the Java must-have": what the role asks for is changed on its own screen,
# where the new list is read before it counts. Restating the present list instead
# let a recruiter in a hurry think it was done (recruiter run, 2026-12-24).
_ASKED_POLITELY = r"^\s*(?:(?:please|ok(?:ay)?|now|and|also|so|then|can you|could you|will you|would you|let'?s|i (?:want|need|would like) to|i'd like to|how (?:do|can) (?:i|we))\b[\s,]*)*"
_BAR_WORDS = r"(?:must[- ]?haves?|nice[- ]?to[- ]?haves?|requirements?|criteria|criterion)"
_STANDING = r"(?:must(?:[- ]?haves?)?|nice[- ]?to[- ]?haves?|mandatory|compulsory|optional|required|essential|preferred|needed)"
_TAKES_OUT = re.compile(rf"{_ASKED_POLITELY}(?:remove|delete|drop|take out|get rid of)\b", re.I)
_CHANGES_BAR = re.compile(
    rf"{_ASKED_POLITELY}(?:(?:remove|delete|drop|take out|get rid of|add|edit|change|update(?! (?:me|us)\b)|replace|swap)\b.{{0,80}}?\b{_BAR_WORDS}\b"
    rf"|(?:make|turn|mark|set|change|move|keep)\b.{{1,80}}?\b(?:an? |as |to |into )?{_STANDING}\s*[?.!]*\s*$)", re.I)
_STANDING_NOW = re.compile(rf"\b(?:is|are)\s+(?:now|also|not|no longer)\s+(?:an?\s+)?{_STANDING}\b", re.I)
_ABOUT_SOMEONE = re.compile(r"\b(?:who|whose|everyone|everybody|anyone|people|candidates?|applicants?|he|she|they|list|table|summary)\b", re.I)


def asks_to_change_requirements(query: str, requirement_names: list[str]) -> bool:
    q = query or ""
    if asks_for_note(q) or _ABOUT_SOMEONE.search(q):
        return False
    if _CHANGES_BAR.match(q) or (_TAKES_OUT.match(q) and any(criteria.asks_about(q, n) for n in requirement_names)):
        return True
    return bool(_STANDING_NOW.search(q)) and not is_question(q)


_WRITE_NOW = re.compile(
    r"^\s*(?:(?:please|can you|could you)\s+)*(?:e-?mail|message|contact|write to|reach out|call|text|whatsapp|tell (?:him|her|them)|"
    r"let (?:him|her|them)|send|schedule|book|set up|invite)\b", re.I)
_ABOUT_SELECTED = re.compile(r"\b(?:he|she|they|his|her|their)\b", re.I)


def about_selected(query: str) -> bool:
    """"Do they know Kubernetes?" with a candidate open is about that person."""
    q = query or ""
    return bool(_ABOUT_SELECTED.search(q)) and not re.match(r"\s*(?:who|which|how many|any|list|show|compare)\b", q, re.I)


_PROCESS = re.compile(
    r"\binterviewing\b|\b(?:been|was|were|being|get) interviewed\b|\binterview(?:er)?s? (?:scheduled|booked|confirmed|set up|happen\w*|is|with)\b|"
    r"\b(?:is|has|was|'s) .{0,40}\binterview\b(?! (?:questions?|feedback))", re.I)
_WANTS_NEW_PEOPLE = re.compile(
    r"\b(?:find|finding|sourc\w*|search\w*|look(?:ing)? for|get|pull|fetch|bring|more|new|import\w*|outbound|external|boolean|quer(?:y|ies)|plan|where)\b", re.I)
_BAR_TOO_HIGH = re.compile(
    r"\b(?:too|overly|so) (?:strict|high|hard|demanding|narrow|picky|tough|low|loose|lenient)\b|\b(?:un)?realistic\b|"
    r"\b(?:relax|loosen|lower)\b|\b(?:hardest|rarest|scarcest|toughest)\b", re.I)


def refine_intent(intent: QueryIntent, query: str, *, has_candidate: bool) -> QueryIntent:
    """Never leave a request about a named candidate unanswered, and never
    treat a question about a decision as an instruction to make one."""
    if has_candidate and _ADD_NOTE.match(query or "") and not is_question(query):
        return QueryIntent.ACTION_ADD_NOTE
    if intent == QueryIntent.ACTION_UPDATE_STAGE and is_question(query):
        return QueryIntent.EVALUATION_EXPLANATION if has_candidate else QueryIntent.CLARIFICATION
    if asks_for_note(query):
        return QueryIntent.ACTION_ADD_NOTE
    if intent == QueryIntent.ACTION_ADD_NOTE and wants_contact(query) and not _ADD_NOTE.match(query or ""):
        return QueryIntent.CANDIDATE_DETAIL if has_candidate else QueryIntent.CLARIFICATION
    if has_candidate and intent == QueryIntent.EXTERNAL_SOURCING and asks_to_contact(query):
        return QueryIntent.CANDIDATE_DETAIL  # "whatsapp Rohan" is about Rohan, not a sourcing plan
    if has_candidate and wants_contact(query) and intent in (
        QueryIntent.AD_HOC_CANDIDATE_QUERY, QueryIntent.RESUME_QUERY, QueryIntent.SEARCH_QUESTION,
    ):
        return QueryIntent.CANDIDATE_DETAIL
    if not has_candidate and intent == QueryIntent.SEARCH_QUESTION and _WRITE_NOW.match(query or ""):
        return QueryIntent.CLARIFICATION  # answered with how contacting works, never as a question
    if has_candidate and intent in (
        QueryIntent.CANDIDATE_DETAIL, QueryIntent.EVALUATION_EXPLANATION, QueryIntent.AD_HOC_CANDIDATE_QUERY,
        QueryIntent.EVIDENCE_QUERY, QueryIntent.RESUME_QUERY,
    ) and is_question(query) and not wants_contact(query) and _PROCESS.search(query):
        return QueryIntent.SEARCH_QUESTION  # "who is interviewing Priya?" is in the hiring record, not the resume
    if has_candidate and intent in (QueryIntent.HIRING_BAR, QueryIntent.POOL_ANALYSIS):
        return QueryIntent.EVALUATION_EXPLANATION  # "what would make Rahul a yes?" is about Rahul
    if intent == QueryIntent.EXTERNAL_SOURCING and not has_candidate and not _WANTS_NEW_PEOPLE.search(query or ""):
        # "Shortlist everyone from Naukri" is about people already here.
        return QueryIntent.ACTION_UPDATE_STAGE if asks_for_decision(query) and not is_question(query) else QueryIntent.CANDIDATE_SEARCH
    if intent == QueryIntent.HIRING_BAR and _BAR_TOO_HIGH.search(query or ""):
        return QueryIntent.POOL_ANALYSIS  # answered by how many people show each must-have
    if intent == QueryIntent.UNSUPPORTED and not has_candidate and asks_to_contact(query):
        return QueryIntent.CLARIFICATION  # about candidates, so never "outside what Twin does"
    if intent not in _UNSURE or not has_candidate:
        return intent
    if asks_for_decision(query) and not is_question(query):
        return QueryIntent.ACTION_UPDATE_STAGE
    return QueryIntent.CANDIDATE_DETAIL


def prefer_the_record(intent: QueryIntent, asked_about: list[str], requirement_names: list[str]) -> QueryIntent:
    """A question about one person and only this search's requirements is
    answered from the judgments already on record, not by a new resume search."""
    if intent == QueryIntent.AD_HOC_CANDIDATE_QUERY and asked_about and all(
        criteria.match_requirements(a, requirement_names) for a in asked_about
    ):
        return QueryIntent.EVALUATION_EXPLANATION
    return intent


# Which recruiter action a request names. Order of the alternatives does not
# matter: the first one in the request that is not negated wins.
_ACTIONS = (
    ("reject", re.compile(r"\b(reject|rejection|decline|turn (?:him |her |them )?down|pass on|not a fit|not progress\w*|set (?:\w+ )?aside|drop(?! (?:me|us)\b))\b", re.I)),
    ("hold", re.compile(r"\b(hold|pause|park|wait on)\b", re.I)),
    ("advance", re.compile(r"\b(advance|shortlist|progress|move (?:\w+ ){0,3}forward|move (?:\w+ ){0,3}ahead|go ahead with)\b", re.I)),
)
_NEGATION = re.compile(r"\b(don'?t|do not|not|never|no need to|stop|avoid|without|instead of|rather than)\W+(?:\w+\W+){0,2}$", re.I)


_UNDO = re.compile(r"\b(?:undo|un-?do|revert|reverse (?:that|it|the|my|this)|take (?:that|it|this) back|un-?(?:reject|shortlist))\b", re.I)


def wants_undo(query: str) -> bool:
    """"Undo Grace's hold" takes a decision back; read as a new one it would put her on hold again."""
    return bool(_UNDO.search(query))


def stage_action(query: str) -> str | None:
    """The action a request asks for, or None when it is unclear.

    Negation is respected ("Don't reject Rahul yet" is not a rejection), and
    the first action named wins ("Advance Priya, she was on hold too long" is
    an advance). None means the recruiter is asked which action they want;
    the Twin never guesses a decision.
    """
    q = query or ""
    found: list[tuple[int, str]] = []
    for action, pattern in _ACTIONS:
        for m in pattern.finditer(q):
            if action == "advance" and m.group(0).lower() == "progress" and re.search(r"\bnot\W+progress", q[: m.end()], re.I):
                continue
            if _NEGATION.search(q[: m.start()]):
                continue
            found.append((m.start(), action))
    if not found:
        return None
    return min(found)[1]


_NOTE_LEAD = re.compile(
    r"^\s*(?:(?:please|can you|could you)\s+)*(?:(?:add|save|leave|make|write|put|record)\s+)?(?:a |an |this |my )?note(?: down)?\b\s*"
    r"(?:(?:to|for|on|about|against)\b)?\s*", re.IGNORECASE)


def note_text(query: str, name: str | None = None) -> str | None:
    """The words to save as a note, exactly as the recruiter wrote them:
    what follows the colon, or what is left once "add a note to <name>" is
    taken off. None when there is nothing to save."""
    q = (query or "").strip()
    head, colon, tail = q.partition(":")
    if colon and tail.strip() and re.search(r"\bnote\b", head, re.I):
        return tail.strip(" \"'“”")[:2000] or None
    m = _ADD_NOTE.match(q)
    said = re.split(r"\s+[-–—]\s+|\s+that\s+", q[m.end():], maxsplit=1) if m else []
    if len(said) == 2:
        return said[1].strip() or None
    if not name:
        return None
    rest, led = _NOTE_LEAD.subn("", q, count=1)
    if not led:
        return None
    parts = [p for p in re.split(r"\s+", (name or "").strip()) if p]
    if parts:
        rest = re.sub(r"^(?:" + "|".join(map(re.escape, parts)) + r")(?:\s+(?:" + "|".join(map(re.escape, parts)) + r"))*(?:'s)?\s*(?:page|profile)?", "", rest, flags=re.I)
    rest = re.sub(r"^[\s,:–—-]*(?:(?:that|saying|says)\b)?[\s,:–—-]*", "", rest, flags=re.I).strip(" \"'“”")
    rest = re.sub(r"^(?:this|that|the same|selected) (?:candidate|person)\b[\s,:–—-]*(?:that\b|saying\b)?\s*", "", rest, flags=re.I)
    return rest[:2000] or None


# "Ask Samuel what percent of target he hit": a question for the candidate, not
# for the Twin (recruiter run, 2026-12-23: it was answered as interview questions).
_ASK_THEM = re.compile(
    r"^\s*(?:(?:please|can you|could you|will you)\s+)*(?:ask|check with)\s+(?P<who>(?:(?!(?:me|us|you|yourself|if|whether|what|when|where|why|how|about|for|to)\b)[\w.'’()-]+,?\s+){1,5})"
    r"(?P<what>(?:if|whether|what|when|where|which|who|why|how|about|for|to)\b.+?)\s*[?.!]*\s*$", re.I | re.S)


def question_for_them(query: str) -> str | None:
    """What the recruiter wants a candidate asked, in their words, or None."""
    m = _ASK_THEM.match(query or "")
    return m.group("what") if m else None


_REPORTED = re.compile(
    r"^\s*(?P<who>[\w.'’-]+(?:\s+[\w.'’-]+){0,2}?)\s+(?:just\s+|has\s+|have\s+)?(?:replied|answered|said|says|called|confirmed|wrote|emailed|messaged|told\s+(?:me|us))"
    r"(?:\s+back)?(?:\s*[:,–—-]\s*|\s+)(?:that\s+)?(?P<said>.+)$", re.I | re.S)


def reported_words(query: str, names: list[str]) -> str | None:
    """What a candidate told the recruiter ("arjun replied: notice is 60 days"),
    so it can be offered as a note. None for a question, or when it names nobody here."""
    m = _REPORTED.match(query or "")
    if not m or is_question(query):
        return None
    parts = {p.lower() for n in names for p in (n or "").split()}
    said = m.group("said").strip(" \"'“”")
    if not all(w.lower() in parts for w in m.group("who").split()) or len(said.split()) < 2:
        return None
    return said[:2000]


_BECAUSE = re.compile(r"(?:\b(?:because|since|as)\b|\s[-–—]\s|:|,)\s*(?P<why>.+)$", re.I | re.S)


def decision_reason(query: str, names: list[str]) -> str:
    """The recruiter's reason, without the command it came with. Empty when
    they gave none: the command itself says nothing about the person."""
    q = (query or "").strip()
    # Everything up to the last person named, and the command itself, is not a reason.
    parts = sorted({p for n in names for p in (n or "").split()}, key=len, reverse=True)
    last = 0
    for p in parts:
        for m in re.finditer(rf"(?<![A-Za-z]){re.escape(p)}(?![A-Za-z])", q, re.I):
            before = q[last:m.start()]
            # Names in a list ("a, b and c"); a name later in the reason itself is left there.
            if last == 0 or not _BECAUSE.search(before) or not re.search(r"\b(?:because|since|as)\b|:|\s[-–—]\s", before):
                last = max(last, m.end())
    m = _BECAUSE.search(q[last:])
    return m.group("why").strip(" .\"'“”")[:2000] if m else ""
