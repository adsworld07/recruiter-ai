import json
import logging
from collections.abc import Sequence
from html import unescape
from typing import Any

from recruiter_ai.domain import clients
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.intelligence.recruiter_words import (
    answers_only,
    asks_something,
    company_context,
    figures,
    lines_said,
    newly_asked,
    not_the_pay,
    only_sold_by_the_client,
    only_what_was_asked,
    recruiter_words,
    says_any,
    with_alternatives,
    with_figures,
    without_unsaid_claims,
    years_left_out,
)
from recruiter_ai.intelligence.understand import money_with_currency
from recruiter_ai.llm.gateway import LLMGateway
from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage, LLMTask, PublicJobDraftResult

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are an expert technical recruiter writing a candidate-facing Job Description.

Your job is to generate a professional, highly readable Job Description based on the hiring manager's original intent, the understood role, and the confirmed internal requirements.

RULES:
1. Title: Create a professional candidate-facing title (e.g. "Senior Backend Engineer"). Do not use a broad function label like "Software Engineering" unless there's no better title. Do NOT use the raw intent sentence.
2. Why this Role: Write a short, engaging hook paragraph summarizing the core mission of the role and its impact. This acts as the opening pitch (e.g. "We're hiring a founding frontend engineer...").
3. Company Context: ONLY facts about the company that the recruiter wrote (what it does, size, stage, customers). Put their exact words in `company_quotes`. If they wrote nothing about the company, set company_context to null and company_quotes to []. Never guess, never write generic praise, and never use what you know about a company from elsewhere.
4. About the Role: Write a coherent, concise professional introduction explaining the day-to-day work, team structure, and scope of ownership. Do NOT copy the recruiter's raw intent verbatim.
5. Responsibilities: Must be action-oriented bullet points (e.g. "Design and build backend services..."). Do NOT repeat the hiring intent.
6. Qualifications: Must be candidate-oriented qualifications translated from internal requirements (e.g. "Strong frontend engineering skills..."). Do not expose internal requirement names directly.
7. Skills: Extract concrete technologies, tools, or clearly identifiable capabilities (e.g. "React", "Next.js", "TypeScript"). Only list actual skills.
8. Nice to Have: Translate optional/preferred requirements into candidate-facing optional qualifications (e.g. "Bonus: previous startup experience...").
9. TRACEABILITY / NO HALLUCINATION: Every substantive claim must be supported by the source context. Do not describe the company, its culture, growth, values, customers or product in ANY section unless the recruiter did.
10. Level and location: never turn a level ("mid-level") into a number of years, and never list the location as a qualification.
   A number of years the recruiter DID give ("5+ yrs") is always one of the Qualifications.
   Alternatives stay one entry: "Java, Kotlin or Go" is one skill, never three.
11. Responsibilities and Qualifications are NEVER empty. When the recruiter said little, write 3 to 5 plain, general lines that any person with this job title would recognise, with no numbers, tools or company claims they didn't give. The recruiter reads them before anyone else does.
12. How soon someone is needed ("client wants someone fast", "ASAP") is about WHEN to hire. Never turn it into a responsibility, a qualification or a description of the workplace.
13. DO NOT expose internal labels like "Must-have", "Requirement ID", etc.
14. Money always carries the currency the recruiter named, wherever it appears and even when they said it later or only once:
   "deals 25k+ a year" and then "pounds" is "deals of £25k+ a year". When they named none, write the figure as they did.

Return the result as a structured JSON object according to the schema provided.\
"""

REVISE_PROMPT = """

You are REVISING the recruiter's existing draft (`current_draft`), which includes their own edits.
- Change only what the recruiter's LATEST message asks for. If it asks for no change, change nothing.
- Their answer to a question ("Decision on '...': Java, Kotlin or Go") asks for the draft to say it, in every section where it belongs.
- Copy everything else word for word, including wording you would have written differently.
- In `changed_sections`, name exactly the fields you changed: title, about_role, responsibilities, qualifications, skills, nice_to_have, company_context, why_this_role.
"""

DRAFT_SECTIONS = (
    "title", "about_role", "responsibilities", "qualifications", "skills", "nice_to_have", "company_context", "why_this_role",
)


def keep_recruiter_text(draft: PublicJobDraftResult, current: dict[str, Any], asked: str = "") -> PublicJobDraftResult:
    """The recruiter's draft with only the sections the revision changed. A section
    that now says something new from `asked` (their newest message) was changed for
    them, even when the writer forgot to declare it."""
    new = newly_asked(asked, current)
    declared = {*draft.changed_sections, *(k for k in DRAFT_SECTIONS if k in current and says_any(getattr(draft, k), new))}
    kept = {k: current[k] for k in DRAFT_SECTIONS if k in current and k not in declared}
    if not draft.title.strip() and current.get("title"):
        kept["title"] = current["title"]
    merged = draft.model_copy(update=kept)
    changed = [k for k in DRAFT_SECTIONS if k in declared and getattr(merged, k) != current.get(k)]
    return merged.model_copy(update={"changed_sections": changed})


def keep_client_private(draft: PublicJobDraftResult, goal: Any, current: dict[str, Any] | None) -> PublicJobDraftResult:
    """The draft without the name of a client the recruiter has not chosen to name, theirs or the writer's."""
    def said(value: Any) -> Any:
        return [clients.private(line, goal) for line in value] if isinstance(value, list) else clients.private(value, goal)

    new = {k: clients.private_title(draft.title, goal) if k == "title" else said(getattr(draft, k)) for k in DRAFT_SECTIONS}
    hidden = [k for k in DRAFT_SECTIONS if new[k] != getattr(draft, k) and current is not None and k not in draft.changed_sections]
    return draft.model_copy(update={**new, "changed_sections": [*draft.changed_sections, *hidden]})


async def generate_public_job(
    goal: HiringGoal,
    role: Role,
    requirements: list[Requirement],
    llm: LLMGateway,
    messages: Sequence[Any] = (),
    current: dict[str, Any] | None = None,
) -> PublicJobDraftResult:
    words = theirs = recruiter_words(goal.description_raw, messages)

    req_dicts = []
    for r in requirements:
        req_dicts.append({
            "name": r.name,
            "description": r.description,
            "importance": r.importance,
            "type": r.type
        })
        
    role_info = {
        "function_label": role.function_label,
        "seniority": role.seniority,
        "summary": role.summary,
    }
    
    intent_data = {
        "original_intent": goal.description_raw,
        "understood_role": role_info,
        "confirmed_requirements": req_dicts,
        "conversation": [f"{m.role.upper()}: {m.content}" for m in messages if m.role in ("user", "assistant")],
    }
    if current is not None:
        intent_data["current_draft"] = current
    
    input_text = json.dumps(intent_data, indent=2)

    async def write(more: str = "") -> PublicJobDraftResult:
        result = await llm.complete_structured(
            task=LLMTask.GENERATE_PUBLIC_JOB,
            response_model=PublicJobDraftResult,
            messages=[
                EnvelopeMessage(trust=ContentTrust.SYSTEM, text=SYSTEM_PROMPT + (REVISE_PROMPT if current is not None else "") + more),
                EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text=f"Generate the Public Job Draft based on this context:\n{input_text}")
            ]
        )
        return result.output  # type: ignore[return-value]

    draft = await write()
    if current is None and not (draft.responsibilities and draft.qualifications):
        # A job page with nothing under "Responsibilities" is not a draft. Asked once more, then
        # the requirements are said in the recruiter's own terms.
        again = await write("\n\nYour last answer left Responsibilities or Qualifications empty. Fill in both.")
        asked_for = {level: [r.description or r.name for r in requirements if (r.importance == "must_have") == level] for level in (True, False)}
        draft = again.model_copy(update={
            "responsibilities": again.responsibilities or draft.responsibilities,
            "qualifications": again.qualifications or draft.qualifications or asked_for[True],
            "nice_to_have": again.nice_to_have or draft.nice_to_have or asked_for[False],
        })
    latest = next((m.content for m in reversed(messages) if m.role == "user"), "")
    must = [r.description or r.name for r in requirements if r.importance == "must_have"]

    def forgotten(d: PublicJobDraftResult) -> list[str]:
        page = [d.about_role, d.why_this_role or "", *d.qualifications, *d.responsibilities]
        return years_left_out(must, page, words if current is None else answers_only(latest))

    if missing := forgotten(draft):
        # Asked once more, then the requirement says it itself.
        again = await write("\n\nYour last answer left out the years the recruiter asked for. Say them in Qualifications: " + "; ".join(missing))
        if not forgotten(again):
            draft = again
        else:
            draft = draft.model_copy(update={"qualifications": [*missing, *draft.qualifications], "changed_sections": [*draft.changed_sections, "qualifications"]})
    elif current is not None and asks_something(latest, current) and not keep_recruiter_text(draft, current, asked=latest).changed_sections:
        draft = await write(f"\n\nYour last answer changed nothing, but the recruiter's latest message asks for this: {answers_only(latest)!r}. Put it where candidates will read it.")
    if current is not None:
        # Their own words about the company stand: they are the recruiter's, not the model's.
        words = "\n".join([words, *(str(current.get(k) or "") for k in ("company_context", "about_role", "why_this_role")),
                           *(line for k in ("responsibilities", "qualifications", "nice_to_have") for line in current.get(k) or [])])

    def priced(text: str) -> str:
        return money_with_currency(text, answers_only(theirs))  # a question of the Twin's names currencies they never chose

    draft = draft.model_copy(update={
        "company_context": company_context(draft.company_context, draft.company_quotes, words),
        "about_role": priced(without_unsaid_claims(draft.about_role, words)),
        "why_this_role": priced(without_unsaid_claims(draft.why_this_role, words)) or None,
        **{k: [priced(line) for line in lines_said(getattr(draft, k), words)] for k in ("responsibilities", "qualifications", "nice_to_have")},
        "skills": with_alternatives(draft.skills, words),
    })
    typed = (current or {}).get("qualifications") or []  # the recruiter's own lines stand
    draft = draft.model_copy(update={"qualifications": [q for q in draft.qualifications if q in typed or not_the_pay([q])]})
    if current is None:
        # What the client sells is not asked of applicants; knowing it still helps.
        helps = [q for q in draft.qualifications if only_sold_by_the_client(q, words)]
        return keep_client_private(draft.model_copy(update={
            "qualifications": [q for q in draft.qualifications if q not in helps],
            "nice_to_have": [*draft.nice_to_have, *(q for q in helps if q not in draft.nice_to_have)]}), goal, None)
    return keep_client_private(keep_recruiter_text(draft, current, asked=latest), goal, current)


EVAL_SYSTEM_PROMPT = """\
You are an expert technical recruiter defining the "Ideal Candidate" profile for an open role.

Your job is to translate the hiring intent, the confirmed public job, and the underlying requirements into human-readable attributes of the ideal candidate.

RULES:
1. You must translate the requirements into explicit attributes of the candidate (e.g., "Python backend engineering", "Ownership").
2. For each criterion, specify if it is "must_have" (Required) or "nice_to_have" (Preferred).
3. Provide a clear 'description' of what this criterion means written as a statement about the candidate (e.g., "Has built and maintained production backend systems using Python."). DO NOT say "Twin will look for keywords". Describe the human.
4. Specify 'evidence_expectation': what exact evidence in the resume proves this?
5. Specify 'unknown_policy': what should the AI assume if evidence is missing? (Default should be that it is marked UNKNOWN).
6. Specify 'adjacent_policy': how should the AI treat related but not exact matches?

Return the structured list of criteria.\
"""

async def generate_evaluation_method(
    goal: HiringGoal,
    role: Role,
    public_job_text: str,
    requirements: list[Requirement],
    messages: list[any],
    llm: LLMGateway,
):
    from recruiter_ai.llm.schemas import EvaluationMethodDraftResult, CandidateIntentProfileResult, ContentTrust, EnvelopeMessage, LLMTask
    
    # 1. Prepare intent data
    req_dicts = []
    for r in requirements:
        req_dicts.append({
            "name": r.name,
            "description": r.description,
            "importance": r.importance,
        })
        
    chat_history = []
    for m in messages:
        if m.role in ["user", "assistant"]:
            chat_history.append(f"{m.role.upper()}: {m.content}")
            
    intent_data = {
        "chat_history": chat_history,
        "original_intent": goal.description_raw,
        "public_job": public_job_text,
        "active_clarifications": role.active_clarifications if role.active_clarifications else [],
        "confirmed_requirements": req_dicts
    }
    
    input_text = json.dumps(intent_data, indent=2)

    # ---------------------------------------------------------
    # STAGE 1: Candidate Intent Synthesis
    # ---------------------------------------------------------
    STAGE_1_PROMPT = """\
You are an expert technical recruiter and talent architect. Your job is to extract and synthesize the explicit hiring intent for a role into a structured CandidateIntentProfile.

AUTHORITY HIERARCHY:
1. Explicit recruiter statements (Chat history, original intent)
2. Explicit recruiter clarification answers (active_clarifications)
3. Recruiter edits to the Public Job
4. AI-generated Public Job content

RULES:
1. Extract atomic intent from all sources.
2. Group related intent into cohesive concepts (e.g. "architecture" + "deployments" + "on-call" -> "End-to-end production ownership").
3. DO NOT INVENT REQUIREMENTS. If the recruiter said "payment systems", do not invent "fraud detection" unless explicitly mentioned.
4. Importance MUST come from recruiter intent (e.g. "is a plus" -> preferred).
5. Preserve specificity. "managed a team of 5" must not become generic "leadership experience".
6. Record source evidence (exact phrases/context) that justifies the inclusion and importance of the criterion.
"""
    
    stage_1_result = await llm.complete_structured(
        task=LLMTask.SYNTHESIZE_CANDIDATE_INTENT,
        response_model=CandidateIntentProfileResult,
        messages=[
            EnvelopeMessage(trust=ContentTrust.SYSTEM, text=STAGE_1_PROMPT),
            EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text=f"Synthesize the candidate intent based on this context:\\n{input_text}")
        ]
    )
    intent_profile = stage_1_result.output
    
    # ---------------------------------------------------------
    # STAGE 2: Ideal Candidate Generation
    # ---------------------------------------------------------
    STAGE_2_PROMPT = """\
You are writing the definition of the ideal candidate for a recruiter.
You are given a synthesized `CandidateIntentProfile`. Your job is NOT to rediscover the intent, but to convert it into a polished candidate profile (Evaluation Method).

RULES:
1. Each criterion should describe something the ideal candidate should have demonstrated, not how the evaluation system works.
2. Preserve the recruiter's explicit intent from the profile.
3. Write concise, specific, human-readable descriptions (e.g. "Has personally designed and operated production backend services.").
4. For `evidence_expectation`, define exactly what would convince you of this characteristic when reading a resume.
5. For `unknown_policy`, default to marking as UNKNOWN unless the evidence is strictly disqualifying.
6. Do not introduce requirements not present in the CandidateIntentProfile.
7. Avoid generic outputs like "Python experience. Need Python experience." Be specific.
"""

    profile_text = intent_profile.model_dump_json(indent=2)
    
    result = await llm.complete_structured(
        task=LLMTask.GENERATE_EVALUATION_METHOD,
        response_model=EvaluationMethodDraftResult,
        messages=[
            EnvelopeMessage(trust=ContentTrust.SYSTEM, text=STAGE_2_PROMPT),
            EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text=f"Generate the Ideal Candidate profile (Evaluation Method) based on this CandidateIntentProfile:\\n{profile_text}")
        ]
    )
    
    return result.output

SIZES_PROMPT = """\
You read a recruiter's list of what a person must have. List only the lines that say how big something is.

- "loose_word": the size is a word. "Large warehouses", "enterprise accounts", "mid-market deals", "big teams", "high-value orders".
- "figure": the size is a number. "Warehouses of 50,000 sq ft or more", "orders of 10k and up", "at least 12 direct reports".

`size_of` is the thing that has the size, as one plain plural noun, the same noun for the same thing on every line:
"Large warehouses" and "50,000 sq ft or more" are both "warehouses".

Leave out years of experience, results against a target, licences, places, tools and skills: they are not sizes.\
"""


async def _said_twice(characteristics: list[Any], llm: LLMGateway) -> list[tuple[str, str]]:
    """Which figure explains which loose word: both give the size of the same thing.
    Asked on its own: inside the long drafting prompt the model mostly passes it
    over. The draft stands without it."""
    from recruiter_ai.llm.schemas import SizesSaidResult

    must = [c for c in characteristics if c.importance == "must_have"]
    if not any(figures(c) for c in must) or all(figures(c) for c in must):
        return []
    # By number: asked for a line's name, the model copies the recruiter's words instead.
    lines = [{"line": n, "name": c.name, "description": c.description, "their_words": c.recruiter_quote} for n, c in enumerate(must, 1)]
    try:
        result = await llm.complete_structured(
            task=LLMTask.SYNTHESIZE_IDEAL_CANDIDATE, response_model=SizesSaidResult,
            messages=[EnvelopeMessage(trust=ContentTrust.SYSTEM, text=SIZES_PROMPT),
                      EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text=json.dumps(lines, indent=2, ensure_ascii=False))])
    except Exception as exc:
        logger.warning("ideal_candidate.said_twice_failed error=%s", type(exc).__name__)
        return []
    sizes = [s for s in result.output.sizes if 1 <= s.line <= len(must)]
    return [(must[f.line - 1].name, must[w.line - 1].name) for f in sizes for w in sizes if f.said_as == "figure" and w.said_as == "loose_word"
            and f.size_of.strip().lower() == w.size_of.strip().lower()]


async def synthesize_ideal_candidate(
    goal: HiringGoal,
    public_job_text: str,
    messages: list[any],
    llm: LLMGateway,
):
    from recruiter_ai.llm.schemas import IdealCandidateDraftResult, ContentTrust, EnvelopeMessage, LLMTask
    
    chat_history = []
    for m in messages:
        if m.role in ["user", "assistant"]:
            chat_history.append(f"{m.role.upper()}: {m.content}")
            
    intent_data = {
        "chat_history": chat_history,
        "original_intent": goal.description_raw,
        "public_job": public_job_text,
    }
    
    input_text = json.dumps(intent_data, indent=2)

    PROMPT = """\
You are an expert technical recruiter defining the "Ideal Candidate" profile for an open role.
Translate the hiring intent and public job into human-readable attributes of the ideal candidate.

RULES FOR SYNTHESIS:
1. Write a 2-4 sentence narrative summarizing the ideal candidate ("Who is this person?"). It must be specific and grounded. Do NOT use generic statements (e.g. "team player", "highly experienced") unless explicitly stated by the recruiter.
   It agrees with the list below it: only a must_have is said as something the person has; a preferred one is said as a plus.
   An amount keeps its currency, wherever the recruiter named it ("pay is pounds" makes "40k" £40k).
2. "must_have" is ONLY for what the recruiter said a person must have. One must_have is fine if they asked for one thing. Never add characteristics to reach a number. If they said there are no other requirements, add none.
   - The level ("mid-level"), location, work mode, employment type and pay describe the JOB. They are not characteristics, unless the recruiter insisted on them for the person ("at least 5 years", "must be based in Pune").
   - Never turn a level into a number of years.
   - The public job was drafted by a model: something that appears only there was not asked for by the recruiter; leave it out or mark it "preferred".
3. DO NOT generate a characteristic for every single concept. Combine related concepts (e.g., "architecture", "deployment" -> "End-to-end production ownership"). Named technologies are never combined: Python and PostgreSQL are two characteristics.
   - Things a resume answers separately are never combined, even when the recruiter said them in one breath: how many years someone has done this work, the size of the deals, teams or budgets they handled, results against a target, a licence, and a place they must get to. Someone can have one without the others.
   - A figure that says what a loose word means is not a second characteristic, even when it came in a later message. "Large warehouses", then "50,000 sq ft or more": one characteristic, "Warehouses of 50,000 sq ft or more". Never list the loose word beside its own figure.
   - What the client's company sells or does describes the company. It is a characteristic only when the recruiter asked for people who know it.
4. Preserve the recruiter's explicit importance. If they said "is a plus", it is "preferred". If they said "I need" or "must", it is "must_have".
5. For each characteristic, provide:
   - name: Short, specific name (e.g., "End-to-end ownership").
   - description: A concise statement describing the human (e.g., "Has personally taken services from architecture through production.").
   - importance: "must_have" or "preferred".
   - why_it_matters: Brief context on why this is relevant.
   - source: "explicit" or "inferred".
   - recruiter_quote: the recruiter's exact words that ask for it, copied character for character from the USER lines or original_intent. null if there are none.
6. DO NOT invent generic criteria like "Collaborative Team Player" or "Passionate" unless explicitly requested.
7. How soon someone is needed ("client wants someone fast", "ASAP") is about WHEN to hire. It is never a characteristic.
8. Alternatives are one characteristic that names each of them: "Java, Kotlin or Go".
9. Focus on signal density. The profile should contain fewer, stronger, more specific signals.
"""
    
    result = await llm.complete_structured(
        task=LLMTask.SYNTHESIZE_IDEAL_CANDIDATE,
        response_model=IdealCandidateDraftResult,
        messages=[
            EnvelopeMessage(trust=ContentTrust.SYSTEM, text=PROMPT),
            EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text=f"Generate the Ideal Candidate based on this context:\n{input_text}")
        ]
    )
    
    draft = result.output
    draft.narrative = unescape(draft.narrative)  # "&pound;5m"
    draft.characteristics = [c.model_copy(update={"name": unescape(c.name), "description": unescape(c.description)}) for c in draft.characteristics]
    draft.characteristics = only_what_was_asked(
        with_figures(draft.characteristics, await _said_twice(draft.characteristics, llm)), recruiter_words(goal.description_raw, messages))
    return draft
