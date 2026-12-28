from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

from recruiter_ai.domain.enums import (
    EvidenceState,
    RequirementImportance,
    RequirementType,
)


class LLMTask(StrEnum):
    UNDERSTAND = "understand"
    EXTRACT = "extract"
    JUDGE = "judge"
    SYNTHESIZE = "synthesize"
    PLAN_INVESTIGATION = "plan_investigation"
    PLAN_SCREENING = "plan_screening"
    GENERATE_FOLLOWUP = "generate_followup"
    EXTRACT_SCREENING_EVIDENCE = "extract_screening_evidence"
    GENERATE_PUBLIC_JOB = "generate_public_job"
    GENERATE_EVALUATION_METHOD = "generate_evaluation_method"
    SYNTHESIZE_CANDIDATE_INTENT = "synthesize_candidate_intent"
    SYNTHESIZE_IDEAL_CANDIDATE = "synthesize_ideal_candidate"
    SEARCH_ROOM_CHAT = "search_room_chat"
    DYNAMIC_RAG_EXTRACT = "dynamic_rag_extract"
    PLAN_MULTI_STEP_QUERY = "plan_multi_step_query"
    PROPOSE_SEARCH_TERMS = "propose_search_terms"
    INTERVIEW_BRIEF = "interview_brief"


class ContentTrust(StrEnum):
    SYSTEM = "system"
    DEVELOPER_POLICY = "developer_policy"
    RECRUITER_INTENT = "recruiter_intent"
    TOOL_RESULT = "tool_result"
    UNTRUSTED_CANDIDATE = "untrusted_candidate"
    UNTRUSTED_WEB = "untrusted_web"


class EnvelopeMessage(BaseModel):
    trust: ContentTrust
    text: str


class ModelAssignment(BaseModel):
    provider: Literal["anthropic", "openai", "gemini"]
    model: str
    task: LLMTask


class ModelConfig(BaseModel):
    version: str
    assignments: dict[LLMTask, ModelAssignment]

    def for_task(self, task: LLMTask) -> ModelAssignment:
        return self.assignments[task]


class LLMUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None


class LLMTraceMeta(BaseModel):
    """Persisted metadata only. Never store prompt bodies or resume text here."""

    task: LLMTask
    model_config_version: str
    provider: str
    model: str
    input_hash: str
    output_schema: str


class ProposedRequirementLLM(BaseModel):
    name: str
    description: str
    importance: RequirementImportance = RequirementImportance.NICE_TO_HAVE
    type: RequirementType
    evidence_needed: str | None = None
    function_hint: str | None = None
    confirmation_state: Literal["proposed"] = "proposed"


class FunctionConfidence(StrEnum):
    KNOWN = "known"
    UNCERTAIN = "uncertain"
    UNKNOWN = "unknown"


class UnderstandResult(BaseModel):
    title: str
    function_label: str | None = None
    function_confidence: FunctionConfidence = FunctionConfidence.UNKNOWN
    seniority: str | None = None
    location: str | None = None
    # Free text here; `understand.job_facts` keeps only what Recruiter AI knows.
    work_mode: str | None = None
    employment_type: str | None = None
    pay: str | None = None
    summary: str
    requirements: list[ProposedRequirementLLM] = Field(default_factory=list)


class ExtractedSpan(BaseModel):
    # J1 (G-03): identity is the per-run key (R1..Rn). The name is accepted
    # only as an exact-match fallback; see intelligence/requirement_identity.py.
    requirement_key: str | None = None
    requirement_name: str | None = None
    verbatim_text: str
    source_locator: str | None = None
    proposed_state: EvidenceState


class ExtractResult(BaseModel):
    candidate_name: str | None = None
    candidate_email: str | None = None
    candidate_name_source_span: str | None = None
    candidate_function: str | None = None
    candidate_function_source_spans: list[str] = Field(default_factory=list)
    spans: list[ExtractedSpan] = Field(default_factory=list)


class OwnershipContradiction(BaseModel):
    type: str = "explicit_non_ownership"
    verbatim_text: str
    explanation: str


class RequirementJudgmentLLM(BaseModel):
    requirement_key: str | None = None
    requirement_name: str | None = None
    state: EvidenceState
    reason: str
    unknowns: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    ownership_contradiction: OwnershipContradiction | None = None


from recruiter_ai.domain.enums import CandidateFunctionMatch

class JudgeResult(BaseModel):
    candidate_function: str | None = None
    target_function: str | None = None
    function_match: CandidateFunctionMatch
    function_reason: str
    judgments: list[RequirementJudgmentLLM]
    eligibility_hint: str | None = None


class SynthesizeResult(BaseModel):
    decision_type: str
    reason: str
    next_action: str


class PlanInvestigationResult(BaseModel):
    investigate: bool
    reason: str
    target_requirement: str | None = None
    question: str | None = None


class PlanScreeningResult(BaseModel):
    purpose: str = ""
    first_question: str | None = None
    reason: str = ""
    # The key of the one uncertainty the question is about ("G2").
    asks_about: str | None = None


class FollowupResult(BaseModel):
    should_continue: bool
    stopping_reason: str | None = None
    question: str | None = None
    reason: str | None = None


class ScreeningEvidenceSpan(BaseModel):
    requirement_key: str | None = None
    requirement_name: str | None = None
    proposed_state: EvidenceState
    verbatim_text: str


class ExtractScreeningEvidenceResult(BaseModel):
    evidence_spans: list[ScreeningEvidenceSpan] = Field(default_factory=list)
    function_evidence: str | None = None
    function_proposed_state: str | None = None


class PublicJobDraftResult(BaseModel):
    title: str
    about_role: str
    responsibilities: list[str] = Field(default_factory=list)
    qualifications: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    nice_to_have: list[str] = Field(default_factory=list)
    company_context: str | None = None
    why_this_role: str | None = None
    # The recruiter's exact words that state the company facts. Without one
    # that checks out, `company_context` is dropped.
    company_quotes: list[str] = Field(default_factory=list)
    # When revising a draft: the fields the recruiter's latest message changes.
    changed_sections: list[str] = Field(default_factory=list)


class EvaluationCriterionLLM(BaseModel):
    name: str
    status: Literal["required", "preferred"]
    description: str
    evidence_expectation: str
    unknown_policy: str
    adjacent_policy: str


class EvaluationMethodDraftResult(BaseModel):
    criteria: list[EvaluationCriterionLLM] = Field(default_factory=list)


TASK_RESPONSE_MODELS: dict[LLMTask, type[BaseModel]] = {
    LLMTask.UNDERSTAND: UnderstandResult,
    LLMTask.EXTRACT: ExtractResult,
    LLMTask.JUDGE: JudgeResult,
    LLMTask.SYNTHESIZE: SynthesizeResult,
    LLMTask.PLAN_INVESTIGATION: PlanInvestigationResult,
    LLMTask.PLAN_SCREENING: PlanScreeningResult,
    LLMTask.GENERATE_FOLLOWUP: FollowupResult,
    LLMTask.EXTRACT_SCREENING_EVIDENCE: ExtractScreeningEvidenceResult,
    LLMTask.GENERATE_PUBLIC_JOB: PublicJobDraftResult,
    LLMTask.GENERATE_EVALUATION_METHOD: EvaluationMethodDraftResult,
}

def model_config_from_settings(version: str, assignments: dict[str, Any]) -> ModelConfig:
    mapped = {
        LLMTask(task): ModelAssignment.model_validate(payload) for task, payload in assignments.items()
    }
    return ModelConfig(version=version, assignments=mapped)


class CandidateIntent(BaseModel):
    concept: str
    category: Literal[
        "technical",
        "domain",
        "ownership",
        "leadership",
        "experience",
        "environment_context",
        "other"
    ]
    candidate_characteristic: str | None = None
    importance: Literal["required", "preferred"] | None = None
    source_evidence: list[str]
    confidence: Literal["explicit", "clarified", "inferred"]

class IntentClarification(BaseModel):
    question: str
    reason: str
    related_context: str | None = None

class CandidateIntentProfileResult(BaseModel):
    status: Literal["ready_to_draft", "needs_clarification"]
    intents: list[CandidateIntent] = Field(default_factory=list)
    clarification: IntentClarification | None = None


class IdealCandidateCharacteristicLLM(BaseModel):
    name: str
    description: str
    importance: Literal["must_have", "preferred"]
    why_it_matters: str | None = None
    source: Literal["explicit", "inferred", "confirmed_inference"]
    # The recruiter's exact words asking for this. A must-have needs them.
    recruiter_quote: str | None = None


class IdealCandidateDraftResult(BaseModel):
    narrative: str
    characteristics: list[IdealCandidateCharacteristicLLM] = Field(default_factory=list)


class SizeSaidLLM(BaseModel):
    line: int = Field(description="The line's number.")
    size_of: str = Field(description="What its size, amount or count is about, one plain plural noun: deals, sites, accounts, warehouses.")
    said_as: Literal["loose_word", "figure"]


class SizesSaidResult(BaseModel):
    sizes: list[SizeSaidLLM] = Field(default_factory=list)


class DynamicRagSpan(BaseModel):
    verbatim_text: str
    relevance_explanation: str
    supports_query: bool

class DynamicRagResult(BaseModel):
    spans: list[DynamicRagSpan] = Field(default_factory=list)
    conclusion: str


class ToolArgument(BaseModel):
    key: str
    value: str

class ToolExecutionStep(BaseModel):
    step_id: str
    tool_name: str
    tool_args: list[ToolArgument] = Field(default_factory=list)
    depends_on: list[str]


class QueryPlanResult(BaseModel):
    is_complex: bool
    steps: list[ToolExecutionStep] = Field(default_factory=list)


TASK_RESPONSE_MODELS[LLMTask.SYNTHESIZE_CANDIDATE_INTENT] = CandidateIntentProfileResult
TASK_RESPONSE_MODELS[LLMTask.SYNTHESIZE_IDEAL_CANDIDATE] = IdealCandidateDraftResult
TASK_RESPONSE_MODELS[LLMTask.DYNAMIC_RAG_EXTRACT] = DynamicRagResult
TASK_RESPONSE_MODELS[LLMTask.PLAN_MULTI_STEP_QUERY] = QueryPlanResult

