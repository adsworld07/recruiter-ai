"""Query intent classification for Search Room Twin.

Classifies recruiter questions into structured intents so the engine
can select the right domain tools and response strategy.

Phase 2A uses LLM classification with keyword fallback.
"""

from __future__ import annotations

import logging
import re
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from recruiter_ai.llm.schemas import ContentTrust, EnvelopeMessage


class QueryIntent(StrEnum):
    """The kind of question the recruiter is asking."""

    HIRING_BAR = "hiring_bar"
    CANDIDATE_SEARCH = "candidate_search"
    CANDIDATE_DETAIL = "candidate_detail"
    CANDIDATE_COMPARISON = "candidate_comparison"
    EVIDENCE_QUERY = "evidence_query"
    EVALUATION_EXPLANATION = "evaluation_explanation"
    POOL_ANALYSIS = "pool_analysis"
    STATISTICAL_QUERY = "statistical_query"
    RESUME_QUERY = "resume_query"
    AD_HOC_CANDIDATE_QUERY = "ad_hoc_candidate_query"
    ACTION_UPDATE_STAGE = "action_update_stage"
    ACTION_ADD_NOTE = "action_add_note"
    EXTERNAL_SOURCING = "external_sourcing"
    SEARCH_QUESTION = "search_question"  # anything else the search's record can answer
    INTERVIEW_QUESTIONS = "interview_questions"
    CLARIFICATION = "clarification"
    UNSUPPORTED = "unsupported"


class ClassifiedQuery(BaseModel):
    """Result of classifying a recruiter query."""

    intent: QueryIntent
    candidate_names: list[str] = Field(default_factory=list)
    candidate_ids: list[UUID] = Field(default_factory=list)
    application_ids: list[UUID] = Field(default_factory=list)
    selected_candidate_id: UUID | None = None
    characteristic_references: list[str] = Field(default_factory=list)
    characteristic_states: dict[str, str] = Field(default_factory=dict)
    filters: list[str] = Field(default_factory=list)
    comparison_candidates: list[UUID] = Field(default_factory=list)
    stage: str | None = None
    evidence_request: bool = False
    clarification_state: str | None = None
    confidence: float = 1.0
    failed: bool = False  # the model call failed; this is the safe default


class CharacteristicState(BaseModel):
    name: str
    state: str = Field(json_schema_extra={"enum": ["supported", "adjacent", "unknown", "absent", "contradicted"]})


class StateAsked(BaseModel):
    """One requirement and the state asked for. A list of these, not a dictionary:
    Gemini's client refuses an answer format with open keys."""

    name: str
    state: str


class ClassificationResult(BaseModel):
    """LLM-structured classification output.

    States are a list of entries, not a map: a map becomes
    `additionalProperties` in the schema, which the Gemini API refuses, so
    every classification failed before the first live eval run (chat audit 2.1;
    tests/test_llm_schema_support.py keeps it that way).
    """

    intent: str = Field(json_schema_extra={"enum": [i.value for i in QueryIntent]})
    candidate_names: list[str] = Field(default_factory=list)
    candidate_ids: list[str] = Field(default_factory=list)
    characteristic_names: list[str] = Field(default_factory=list)
    characteristic_states: list[CharacteristicState] = Field(default_factory=list)
    filters: list[str] = Field(default_factory=list)
    stage: str | None = None
    evidence_request: bool = False

    @field_validator("characteristic_states", mode="before")
    @classmethod
    def _accept_a_map(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return [{"name": k, "state": v} for k, v in value.items()]
        return value


# ── Keyword heuristics (fast fallback) ───────────────────────────────────
#
# Whole words and phrases only (chat audit 0.3). Substring matching sent
# "devs" to a comparison ("vs"), "account" to statistics ("count"), "how does
# Priya's Python look?" to a comparison, and "Does Priya have a LinkedIn?" to
# a sourcing plan. A phrase list misses some requests; those go to the model
# classifier, which is the safe direction.

def _rx(*phrases: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(phrases) + r")\b", re.IGNORECASE)


_HIRING_BAR = _rx(
    r"looking for", r"hiring bar", r"ideal candidate", r"what are we", r"requirements?", r"characteristics",
    r"what good looks like", r"must[- ]haves?", r"nice[- ]to[- ]haves?", r"what do we need", r"what matters", r"important for this role",
)
_COMPARISON = _rx(r"compare", r"comparison", r"versus", r"vs\.?", r"side[- ]by[- ]side", r"difference between", r"stack up")
_STATISTICAL = _rx(r"how many", r"count", r"total", r"number of", r"percentage", r"ratio")
_EVIDENCE = _rx(r"evidence", r"proof", r"what evidence", r"where does .{1,40} (?:say|mention)", r"r[eé]sum[eé] says?")
_POOL = _rx(
    r"biggest gaps?", r"candidate pool", r"across (?:all )?(?:the )?candidates", r"pool analysis",
    r"common (?:gaps?|weakness(?:es)?|strengths?)", r"most common", r"overall gaps?",
)
# Sourcing needs a sourcing word, not just a platform name.
_SOURCING = re.compile(
    r"\b(?:sourcing|outbound|talent search|external (?:candidates?|search)|"
    r"source (?:more )?candidates|find (?:more )?(?:external )?candidates (?:on|from)|search (?:on )?(?:linkedin|naukri|github)|"
    r"(?:imported|import) (?:candidates|summary)|how many imported|where can i find (?:more )?candidates|"
    # "find 15 backend engineers on LinkedIn": a finding verb AND a sourcing site.
    r"(?:find|look for|search for|get me) [\w ,'-]{1,60}? (?:on|from|in) (?:linkedin|naukri|github))\b",
    re.IGNORECASE,
)
_EXPLAIN_WORDS = _rx(
    r"strong", r"weak", r"unknown", r"related", r"fail\w*", r"pass\w*", r"reject\w*", r"not a match", r"good",
    r"bad", r"evaluation", r"not progressing", r"on hold", r"still open", r"recommended",
)
_ABOUT_CANDIDATES = _rx(
    r"candidates?", r"applicants?", r"people", r"anyone", r"strong\w*", r"best", r"top", r"weak\w*", r"shortlist\w*",
    r"recommend\w*", r"fit", r"qualif\w*", r"ready", r"good", r"should", r"interview\w*", r"progress\w*", r"review",
    r"hold", r"read", r"matching", r"meets?", r"missing", r"lacks?", r"shows?", r"has", r"have", r"knows?",
    r"worked", r"led", r"built", r"used", r"experience\w*", r"skills?", r"r[eé]sum[eé]", r"scored?", r"rank\w*",
    r"left", r"waiting", r"pending", r"hire", r"decided", r"rejected", r"advanced", r"next",
)
_ASKS_FOR_PEOPLE = re.compile(
    r"^\s*(?:who|which (?:of )?(?:the )?(?:candidates?|people|applicants?|ones)|(?:show|list|give)(?: me)? )", re.IGNORECASE)
_ADHOC_LEAD = re.compile(r"^\s*(?:does|did|can|has|is|was)\b", re.IGNORECASE)
_ADHOC_WORDS = _rx(r"know", r"have", r"experience", r"worked", r"used", r"built", r"led")
_ACTION = re.compile(r"^\s*(?:please\s+)?(?:move|shortlist|reject|advance|decline|hold|put)\b", re.IGNORECASE)
_NOTE = re.compile(r"^\s*(?:please\s+)?(?:add a note|note|tag)\b", re.IGNORECASE)


def _keyword_classify(query: str) -> QueryIntent | None:
    """Fast heuristic classification: returns None if uncertain."""
    from recruiter_ai.twin.search_room import ranking, routing  # routing reads QueryIntent from here

    q = query.strip()

    if _SOURCING.search(q):
        return QueryIntent.EXTERNAL_SOURCING
    if _ASKS_FOR_PEOPLE.match(q) and (ranking.lane_asked(q)[0] or ranking.yours_asked(q)):
        return QueryIntent.CANDIDATE_SEARCH  # "which candidates haven't been read yet?"
    if _COMPARISON.search(q):
        return QueryIntent.CANDIDATE_COMPARISON
    if ranking.asks_whom_to_pitch(q):
        return QueryIntent.CANDIDATE_SEARCH
    if _STATISTICAL.search(q):
        # Only the pool's totals or one group's; any other count goes to the
        # model, which sends it to the search's record.
        return QueryIntent.STATISTICAL_QUERY if routing.asks_for_totals(q) or ranking.lane_asked(q)[0] else None
    if _HIRING_BAR.search(q):
        return QueryIntent.HIRING_BAR
    if _EVIDENCE.search(q):
        return QueryIntent.EVIDENCE_QUERY
    if _POOL.search(q):
        return QueryIntent.POOL_ANALYSIS
    low = q.lower()
    if (low.startswith("why ") or re.search(r"\bexplain\b", low)) and _EXPLAIN_WORDS.search(q):
        return QueryIntent.EVALUATION_EXPLANATION
    if low.startswith("who ") and _ABOUT_CANDIDATES.search(q) and (
        ranking.asks_to_rank(q) or ranking.lane_asked(q)[0] or ranking.yours_asked(q)
    ):
        # Only a "who" about candidates: "Who won the match?" used to get a
        # ranking of everyone (chat eval 2.1). Others go to the model.
        return QueryIntent.CANDIDATE_SEARCH
    if _ADHOC_LEAD.search(q) and _ADHOC_WORDS.search(q):
        return QueryIntent.AD_HOC_CANDIDATE_QUERY
    if _ACTION.search(q):
        return QueryIntent.ACTION_UPDATE_STAGE
    if _NOTE.search(q):
        return QueryIntent.ACTION_ADD_NOTE
    return None


CLASSIFY_SYSTEM_PROMPT = """\
You are a query classifier for a recruiting intelligence system called Recruiter AI.

A recruiter is asking a question about their hiring process. Classify the intent.

Possible intents:
- hiring_bar: Questions about what the role requires, the ideal candidate, characteristics, what good looks like
- external_sourcing: Requests to find, source, or search external candidates on platforms like LinkedIn, Naukri, or GitHub, or generate a sourcing plan/query
- candidate_search: Questions about finding or filtering candidates (who has X, strongest candidates, etc.)
- candidate_detail: A general question about one named candidate: their profile, summary or overall fit
- candidate_comparison: Questions comparing two or more candidates
- evidence_query: Questions about specific evidence, proof, or what a resume says
- evaluation_explanation: Questions about why a candidate was assessed, recommended or not progressed the way they were
- pool_analysis: Questions about patterns, gaps, or trends across the candidate pool
- statistical_query: Questions about counts, numbers, or statistics
- resume_query: Questions about the contents of a specific person's resume (where they worked, their degree, what they built)
- ad_hoc_candidate_query: A specific factual question about one named candidate, answerable from their resume (does she know X, has he worked at Y, did they lead a team)
- action_update_stage: An instruction to shortlist, advance, hold, reject or decline someone. A question about doing so is evaluation_explanation
- action_add_note: An instruction to add or save a note about a candidate
- interview_questions: A request for questions to ask in an interview, for the role or for a named candidate
- search_question: Any other question about this job or this search's record: location, remote or office, openings, pay, job description, status, dates, where candidates came from, when someone applied, interviews, feedback, emails sent, decisions made, or what they can say about the role
- clarification: The query is unclear or needs more context
- unsupported: The query has nothing to do with this job, its candidates or hiring for it

Also extract:
- candidate_names: any candidate names mentioned. If the user uses pronouns (he, she, they) or terms like "this candidate", "the second one", resolve them to the actual candidate names using the provided Context State.
- characteristic_names: any skills, traits, or characteristics mentioned
- characteristic_states: if the query filters by state (e.g. "strong evidence for Python", "unknowns in leadership"), list each characteristic with its required state ("supported", "adjacent", "unknown", "absent", "contradicted"). E.g. [{"name": "Python", "state": "supported"}, {"name": "leadership", "state": "unknown"}]
- filters: any filtering criteria (stage, evidence state, etc.)

Return valid JSON matching the schema.
"""


from recruiter_ai.twin.search_room.context import SearchRoomContext
from dataclasses import asdict
import json

async def classify_query(
    query: str,
    llm_gateway: Any,
    context: SearchRoomContext | None = None,
) -> ClassifiedQuery:
    """Classify a recruiter query into a structured intent.

    Uses keyword heuristics first for speed, then falls back to LLM
    classification for ambiguous queries.
    """
    keyword_intent = _keyword_classify(query)
    if keyword_intent is not None:
        # If it's a candidate-related query but we have no name, try to use selected candidate
        candidate_names = []
        candidate_ids = []
        if keyword_intent in (
            QueryIntent.EVALUATION_EXPLANATION, QueryIntent.EVIDENCE_QUERY, 
            QueryIntent.RESUME_QUERY, QueryIntent.AD_HOC_CANDIDATE_QUERY,
            QueryIntent.ACTION_UPDATE_STAGE, QueryIntent.ACTION_ADD_NOTE,
            QueryIntent.CANDIDATE_DETAIL
        ):
            if context and context.selected_candidate_id:
                candidate_ids = [context.selected_candidate_id]
            else:
                # Force slow path to let LLM try to extract the name or clarify
                keyword_intent = None

        if keyword_intent is not None:
            from recruiter_ai.twin.search_room import telemetry

            telemetry.route("keyword")
            return ClassifiedQuery(
                intent=keyword_intent,
                candidate_names=candidate_names,
                candidate_ids=candidate_ids,
                confidence=0.85,
            )

    from recruiter_ai.twin.search_room import telemetry

    telemetry.route("model")
    return await llm_classify(query, llm_gateway, context)


async def llm_classify(
    query: str,
    llm_gateway: Any,
    context: SearchRoomContext | None = None,
) -> ClassifiedQuery:
    """The model classifier alone (also used to read names the keyword path cannot)."""
    from recruiter_ai.twin.search_room.progress import report

    report("Working out what you're asking…")
    try:
        from recruiter_ai.llm.schemas import LLMTask

        context_str = ""
        if context:
            ctx_dict = asdict(context)
            context_str = f"Context State:\n{json.dumps(ctx_dict, default=str)}\n\n"

        messages = [
            EnvelopeMessage(
                trust=ContentTrust.SYSTEM,
                text=CLASSIFY_SYSTEM_PROMPT,
            ),
            EnvelopeMessage(
                trust=ContentTrust.RECRUITER_INTENT,
                text=f"{context_str}Recruiter query: {query}",
            ),
        ]

        result = await llm_gateway.complete_structured(
            task=LLMTask.SYNTHESIZE,
            messages=messages,
            response_model=ClassificationResult,
        )
        parsed: ClassificationResult = result.output  # type: ignore[assignment]

        # Validate the intent string
        try:
            intent = QueryIntent(parsed.intent)
        except ValueError:
            intent = QueryIntent.UNSUPPORTED

        return ClassifiedQuery(
            intent=intent,
            candidate_names=parsed.candidate_names,
            candidate_ids=parsed.candidate_ids,
            characteristic_references=parsed.characteristic_names,
            characteristic_states={c.name: c.state for c in parsed.characteristic_states},
            filters=parsed.filters,
            stage=parsed.stage,
            evidence_request=parsed.evidence_request,
            confidence=0.9,
        )
    except Exception as exc:
        import logging

        from recruiter_ai.llm.gateway import find_daily_limit

        if find_daily_limit(exc) is not None:
            raise  # the engine tells the recruiter; a clarifying reply would invite a retry loop
        # If LLM fails, return a safe default. Logged: this failed on every
        # call for weeks without a trace.
        logging.getLogger(__name__).warning("search_room.classifier_failed error=%s", type(exc).__name__)
        from recruiter_ai.twin.search_room import telemetry

        telemetry.classifier_failed()
        # Loud: this failed on every call for days and only looked like a Twin that didn't follow.
        logging.getLogger(__name__).error("search_room_question_not_read: %s: %s", type(exc).__name__, exc)
        return ClassifiedQuery(
            intent=QueryIntent.CLARIFICATION,
            confidence=0.5,
            failed=True,
        )
