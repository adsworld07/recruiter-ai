import re
from uuid import uuid4

from recruiter_ai.domain.enums import ConfirmationState, RequirementSource
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.intelligence.function_taxonomy import canonical_function, understand_prompt_list
from recruiter_ai.intelligence.recruiter_words import answers_only
from recruiter_ai.llm.gateway import LLMGateway
from recruiter_ai.llm.schemas import FunctionConfidence, UnderstandResult


UNDERSTAND_SYSTEM_PROMPT = """\
You are an expert technical recruiter understanding a hiring manager's intent.

Your job:
1. Identify the professional FUNCTION, chosen from the closed function list below.
2. Separately identify specialization/context (e.g. "Full-stack", "Backend", "Growth", "Enterprise").
3. Determine a clean, canonical candidate-facing job title.
4. Extract concrete requirements from the description with accurate importance classification.
   One testable thing per requirement: "Python and PostgreSQL" is two requirements, "Python or Go" is one, named with every
   alternative the recruiter gave.

TITLE rules:
- Extract or synthesize a clean, canonical candidate-facing job title (e.g. "Senior Backend Engineer", "Staff Data Engineer", "Product Manager").
- Do NOT use the raw user prompt sentence or conversational filler (e.g., do NOT return "I'm hiring a Senior Backend Engineer for a fintech company").

FUNCTION rules:
- function_label MUST be exactly one of these values, or null:
{function_list}
- function_label is the broad professional domain, NOT the job title.
- If the description says "full-stack engineer", the function is "Software Engineering" and specialization goes in summary.
- If you can confidently determine the function, set function_confidence to "known".
- If the description is ambiguous (e.g. "technical person"), set function_confidence to "uncertain" and provide your best guess.
- If you truly cannot determine the function, set function_confidence to "unknown" and function_label to null.

IMPORTANCE rules:
1. "must_have":
   - Explicitly mandatory requirements: Stated with words like "mandatory", "required", "must have", "non-negotiable", "essential", "critical".
   - Strongly implied core requirements: Direct expressions of core necessity or primary ownership for the role (e.g. "We need someone who has worked on production systems", "They will own backend payment services", or the core language/framework specified as the central foundation of the role).
2. "preferred" or "nice_to_have":
   - Explicit preferences: Stated with words like "nice to have", "preferred", "bonus", "plus", "helpful", "good to have", "ideally", "not strictly required".
   - Secondary or optional capabilities: Auxiliary tools, adjacent domain exposure that is helpful but not critical to the primary function.
3. Ambiguity & Balanced Judgement:
   - When a requirement's importance is ambiguous or not stated as a core necessity, classify as "preferred" / "nice_to_have" so the recruiter can clarify during review without imposing unwarranted hard rejection filters.
   - Do NOT promote every tool, library, or tangential mention into a "must_have".
   - Do NOT convert missing details into invented qualifications.
   - How soon someone is needed ("client wants someone fast", "ASAP") is about WHEN to hire. It is never a requirement.

JOB FACT rules (null whenever the description does not say; never guess from the title or the company):
- location: the city or place of work.
- work_mode: "remote", "hybrid" or "onsite". Some days in the office each week ("3 days in office") is "hybrid".
- employment_type: "full_time", "part_time", "contract", "internship" or "temporary".
- pay: copied exactly as written (e.g. "₹30–40 lakh a year").

Do not hallucinate requirements not implied by the description.\
""".replace("{function_list}", understand_prompt_list())


_FIXED_PAIRS = {
    "research and development", "health and safety", "profit and loss", "learning and development", "food and beverage",
    "sales and marketing", "mergers and acquisitions", "accounts payable and receivable", "design and build",
    "compensation and benefits", "legal and compliance", "risk and compliance",
}


_LIST = r"\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*"


def split_requirement(pr):
    """F-22: "Python and PostgreSQL" is two must-haves. Only plain lists of named
    skills are split; a phrase that merely contains "and" is left alone, and the
    recruiter sees the result before confirming it."""
    kind = getattr(pr.type, "value", pr.type)
    parts = [p.strip() for p in re.split(_LIST, pr.name) if p.strip()]
    named = all(len(p.split()) <= 2 and (p[0].isupper() or p[0].isdigit() or p[0] == ".") for p in parts)
    if kind != "skill" or len(parts) < 2 or len(parts) > 5 or not named or " ".join(pr.name.lower().replace("&", "and").split()) in _FIXED_PAIRS:
        return [pr]
    return [pr.model_copy(update={"name": p}) for p in parts]


def keep_apart(characteristics, said: dict[str, str]):
    """What the recruiter named as separate skills (`said`: name -> description)
    stays separate when a later draft joins them, and is never listed twice."""
    skills = {name.lower(): (name, words) for name, words in said.items()}
    out, seen = [], set()
    for c in characteristics:
        bare = re.sub(r"\s+(?:expertise|experience|skills?|proficiency|knowledge)$", "", c.name.strip(), flags=re.I)
        parts = [p.strip().lower() for p in re.split(_LIST, bare) if p.strip()]
        merged = len(parts) > 1 and all(p in skills for p in parts)
        for one in [c.model_copy(update=dict(zip(("name", "description"), skills[p], strict=True))) for p in parts] if merged else [c]:
            if one.name.lower() not in seen:
                seen.add(one.name.lower())
                out.append(one)
    return out


_WORK_MODES = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "in_office": "onsite", "office": "onsite"}
_EMPLOYMENT = {
    "full_time": "full_time", "fulltime": "full_time", "permanent": "full_time", "part_time": "part_time", "parttime": "part_time",
    "contract": "contract", "contractor": "contract", "internship": "internship", "intern": "internship", "temporary": "temporary",
}


def _known(value: str | None, words: dict[str, str]) -> str | None:
    key = re.sub(r"[\s-]+", "_", (value or "").strip().lower())
    return words.get(key) or words.get(key.replace("_", ""))


_FEW = r"(?:[1-4]|one|two|three|four)"
_AT_WORK = r"(?:(?:in|at|from)\s+(?:the\s+|our\s+|their\s+)?(?:office|site)|on-?\s?site|in-?\s?office|in\s+person)"
_SOME_DAYS = rf"{_FEW}(?:\s*(?:-|–|to|or)\s*{_FEW})?\s*(?:days?|x)(?:\s*(?:a|per|each|every|/)\s*week)?"
# "3 days in office": some days there and the rest elsewhere is hybrid.
_HYBRID = re.compile(rf"\b{_SOME_DAYS}\s+{_AT_WORK}\b|\b(?:{_AT_WORK}|office)\s+{_SOME_DAYS}\b", re.IGNORECASE)
_CURRENCIES = {
    "£": re.compile(r"£|\b(?:gbp|pounds?|sterling)\b", re.I), "€": re.compile(r"€|\b(?:eur|euros?)\b", re.I),
    "$": re.compile(r"\$|\b(?:usd|dollars?)\b", re.I), "₹": re.compile(r"₹|\b(?:inr|rs|rupees?)\b", re.I),
}
_PAY_SAID = re.compile(r"\b(?:pay|salary|ctc|base|ote|package|compensation|lakhs?|lacs?|lpa|per annum)\b", re.I)
# "pounds", said on its own; "deals of 5m dollars" says how big the deals are.
_CURRENCY_ALONE = re.compile(r"(?<![\dkm+]\s)(?<![\dkm+])\b(?:gbp|pounds?|sterling|eur|euros?|usd|dollars?|inr|rupees?)\b", re.I)
_MODE_SAID = re.compile(r"\b(?:hybrid|remote|remotely|wfh|on-?\s?site|in-?\s?office|office|from home)\b", re.I)
_TERMS_SAID = re.compile(r"\b(?:full[- ]?time|part[- ]?time|permanent|contract(?:or)?|intern(?:ship)?|temporary|temp)\b", re.I)


def _with_currency(pay: str, said: str) -> str:
    """"60-75k", and later "pay is pounds": £60-75k. Never guessed between two."""
    if any(p.search(pay) for p in _CURRENCIES.values()):
        return pay
    named = [sign for sign, p in _CURRENCIES.items() if p.search(said)]
    return f"{named[0]}{pay}" if len(named) == 1 and pay[:1].isdigit() else pay


_ABOUT_MONEY = re.compile(r"\b(?:deals?|contracts?|sales|revenue|turnover|budgets?|acv|arr|quota|worth|valued|accounts?)\b", re.I)
_AMOUNT = re.compile(
    r"(?<![£€$₹\w.,])\d+(?:[.,]\d+)?\s?[km]\b\+?(?=\s*(?:$|[.,;:)]|(?:-|–|to|and|or|a|per|annually|annual|yearly|deals?|contracts?|in|with|acv|arr|revenue|sales)\b))",
    re.I)


def money_with_currency(text: str, said: str) -> str:
    """"Deals of 25k+ a year" on the job page, when they said "pounds": £25k+. Only a figure
    that is plainly money, only when they named one currency, and never where one is written."""
    named = [sign for sign, p in _CURRENCIES.items() if p.search(said)]
    if len(named) != 1:
        return text

    def one(sentence: str) -> str:
        if not _ABOUT_MONEY.search(sentence) or any(re.search(rf"(?:{p.pattern})", re.sub(r"[£€$₹]", "", sentence), re.I) for p in _CURRENCIES.values()):
            return sentence
        return _AMOUNT.sub(lambda m: f"{named[0]}{m.group(0)}", sentence)

    return "".join(one(part) for part in re.split(r"((?<=[.!?])\s+|\n)", text))


def _spelled_out(pay: str) -> str:
    """Candidates read it on the job page: "base + comm" and "upto 45L" are the recruiter's shorthand."""
    pay = re.sub(r"\bcomm\b\.?", "commission", pay, flags=re.I)
    return re.sub(r"^up\s?to\b", "Up to", pay, flags=re.I)


def facts_said_in(message: str, location: str | None) -> list[str]:
    """The job facts the recruiter's newest message speaks to. Only these may
    replace what is already filled in; anything else they typed there stands."""
    place = (location or "").split(",")[0].strip()
    said = {
        "location": bool(place) and re.search(rf"\b{re.escape(place)}\b", message, re.I) is not None,
        "work_mode": _MODE_SAID.search(message) is not None,
        "employment_type": _TERMS_SAID.search(message) is not None,
        "pay": (_PAY_SAID.search(message) or _CURRENCY_ALONE.search(message)) is not None,
    }
    return [k for k, yes in said.items() if yes]


_NUMBER = re.compile(r"(\d+)(?=(?:\s*(?:-|–|to)\s*\d+)?\s?(k)\b)?", re.I)


def _figures(text: str) -> list[set[int]]:
    """Each number written, with both of its values when it is short for thousands ("60-75k")."""
    return [{int(n), int(n) * 1000} if k else {int(n)} for n, k in _NUMBER.findall(text.replace(",", ""))]


def _they_gave(pay: str, said: str) -> bool:
    written = set().union(*_figures(said))
    figures = _figures(pay)
    return bool(figures) and len(pay) <= 120 and all(f & written for f in figures)


def job_facts(read: UnderstandResult, said: str, before: dict[str, str] | None = None) -> dict[str, str]:
    """The model proposes; only known values, and pay whose figures the recruiter
    really wrote, reach the job page (F-08, F-15). A later reading that leaves pay
    out does not lose what was understood `before`."""
    facts = {"work_mode": _known(read.work_mode, _WORK_MODES), "employment_type": _known(read.employment_type, _EMPLOYMENT)}
    if facts["work_mode"] in (None, "onsite") and _HYBRID.search(said):
        facts["work_mode"] = "hybrid"
    for pay in (" ".join((read.pay or "").split()), (before or {}).get("pay") or ""):
        if _they_gave(pay, said):
            facts["pay"] = _spelled_out(_with_currency(pay, said))
            break
    return {k: v for k, v in facts.items() if v}


async def understand_hiring_goal(
    goal: HiringGoal,
    role: Role,
    messages: list[str],
    llm: LLMGateway,
    latest: str = "",
) -> tuple[Role, list[Requirement]]:
    """
    Orchestrates the LLM call to understand a hiring goal and generate proposed requirements.
    `latest` is the recruiter's newest message, in their own words.
    """
    # 1. Prepare intent text from chat history
    chat_text = "\n".join(messages)
    intent = f"Title: {goal.title}\n\nChat History:\n{chat_text}"

    from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage, LLMTask
    
    # 2. Call LLM to understand goal and propose requirements
    result = await llm.complete_structured(
        task=LLMTask.UNDERSTAND,
        response_model=UnderstandResult,
        messages=[
            EnvelopeMessage(trust=ContentTrust.SYSTEM, text=UNDERSTAND_SYSTEM_PROMPT),
            EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text=f"Please analyze this hiring chat history and extract the role details and requirements:\n\n{intent}")
        ]
    )
    understand_out: UnderstandResult = result.output  # type: ignore

    # 3. Synchronize canonical title if current title is raw conversational prompt or generic placeholder
    if understand_out.title and understand_out.title.strip():
        clean_title = understand_out.title.strip()
        lower_current = (goal.title or "").lower().strip()
        if (
            goal.title in ("New Role", "", None)
            or len(goal.title) > 50
            or goal.title == goal.description_raw
            or any(lower_current.startswith(prefix) for prefix in ["i'm hiring", "we're hiring", "we need", "looking for", "i need", "hiring a"])
        ):
            goal.title = clean_title

    # 4. Update Role details
    # Enforce function_label/confidence consistency
    # J2: the role's function is restricted to the closed list. A label the
    # list cannot hold is stored as unknown (never guessed).
    canonical = canonical_function(understand_out.function_label)
    if understand_out.function_confidence == FunctionConfidence.UNKNOWN or canonical is None:
        role.function_label = None
        role.function_confidence = FunctionConfidence.UNKNOWN.value
    else:
        role.function_label = canonical
        role.function_confidence = understand_out.function_confidence.value
    role.seniority = understand_out.seniority
    role.location = understand_out.location
    role.summary = understand_out.summary
    # Their words only: a question of the Twin's names currencies they never chose.
    theirs = "\n".join([goal.title or "", *(answers_only(m) for m in messages if not m.startswith("Assistant:"))])
    role.structured = {
        **(role.structured or {}),
        "job_facts": job_facts(understand_out, theirs, (role.structured or {}).get("job_facts")),
        "job_facts_said_now": facts_said_in(latest, understand_out.location),  # the question it answers names what it is about
    }

    # 5. Convert proposed requirements
    new_reqs: list[Requirement] = []
    for pr in (part for whole in understand_out.requirements for part in split_requirement(whole)):
        importance_val = pr.importance.value if hasattr(pr.importance, "value") else str(pr.importance)
        type_val = pr.type.value if hasattr(pr.type, "value") else str(pr.type)
        req = Requirement(
            id=uuid4(),
            stable_id=uuid4(),
            organization_id=goal.organization_id,
            hiring_goal_id=goal.id,
            version=goal.requirements_version,
            name=pr.name,
            description=pr.description,
            function_hint=pr.function_hint,
            importance=importance_val,
            type=type_val,
            evidence_needed=pr.evidence_needed,
            source=RequirementSource.TWIN_EXTRACTED,
            confirmation_state=ConfirmationState.PROPOSED,
        )
        new_reqs.append(req)

    return role, new_reqs
