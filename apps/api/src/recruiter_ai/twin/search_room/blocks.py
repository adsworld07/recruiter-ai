"""Structured response blocks for Twin Search Room answers.

Every response is composed of typed blocks.  The LLM never generates
arbitrary HTML — only validated block structures that the frontend
renders with its own components.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


BlockType = Literal[
    "text",
    "candidate_card",
    "candidate_list",
    "comparison_table",
    "evidence",
    "hiring_bar",
    "statistic",
    "unknown",
    "related_evidence",
    "source_list",
    "error",
    "clarification",
    "sourcing_plan",
]


class TextBlock(BaseModel):
    type: Literal["text"] = "text"
    content: str


class CandidateCardBlock(BaseModel):
    type: Literal["candidate_card"] = "candidate_card"
    candidate_id: str
    application_id: str
    name: str
    summary: str | None = None
    stage: str | None = None
    core_met: int = 0
    core_total: int = 0
    assessments: list[dict[str, str]] = Field(default_factory=list)
    """[{characteristic, state (raw judgment state), label (recruiter wording)}] for must-haves."""


class CandidateListBlock(BaseModel):
    type: Literal["candidate_list"] = "candidate_list"
    title: str | None = None
    candidates: list[CandidateCardBlock] = Field(default_factory=list)
    total: int = 0


class ComparisonColumn(BaseModel):
    candidate_id: str
    name: str
    assessments: dict[str, str] = Field(default_factory=dict)
    """{characteristic_name: evidence_state}"""


class ComparisonTableBlock(BaseModel):
    type: Literal["comparison_table"] = "comparison_table"
    characteristics: list[str] = Field(default_factory=list)
    columns: list[ComparisonColumn] = Field(default_factory=list)
    key_difference: str | None = None


class EvidenceItem(BaseModel):
    evidence_id: str | None = None
    text: str
    state: str
    source_type: str | None = None
    source_locator: dict[str, Any] | None = None


class EvidenceBlock(BaseModel):
    type: Literal["evidence"] = "evidence"
    candidate_name: str | None = None
    characteristic_name: str | None = None
    items: list[EvidenceItem] = Field(default_factory=list)


class CharacteristicSummary(BaseModel):
    name: str
    description: str
    importance: str
    why_it_matters: str | None = None


class HiringBarBlock(BaseModel):
    type: Literal["hiring_bar"] = "hiring_bar"
    narrative: str | None = None
    version: int = 1
    characteristics: list[CharacteristicSummary] = Field(default_factory=list)


class StatisticBlock(BaseModel):
    type: Literal["statistic"] = "statistic"
    label: str
    value: int | str
    detail: str | None = None


class UnknownBlock(BaseModel):
    type: Literal["unknown"] = "unknown"
    candidate_name: str | None = None
    characteristic_name: str | None = None
    explanation: str = "No reliable evidence found in the available resume."
    note: str = "This does not mean the candidate lacks this experience."


class RelatedEvidenceBlock(BaseModel):
    type: Literal["related_evidence"] = "related_evidence"
    candidate_name: str | None = None
    characteristic_name: str | None = None
    explanation: str
    evidence_items: list[EvidenceItem] = Field(default_factory=list)


class SourceRef(BaseModel):
    label: str
    type: str  # "ideal_candidate", "evaluation", "resume", "evidence"
    id: str | None = None
    version: int | None = None


class SourceListBlock(BaseModel):
    type: Literal["source_list"] = "source_list"
    sources: list[SourceRef] = Field(default_factory=list)


class RagAnswerBlock(BaseModel):
    type: Literal["rag_answer"] = "rag_answer"
    candidate_name: str
    question: str
    conclusion: str
    spans: list[str] = Field(default_factory=list)


class ActionConfirmationBlock(BaseModel):
    type: Literal["action_confirmation"] = "action_confirmation"
    action_type: Literal["update_stage", "add_note"]
    candidate_id: UUID
    application_id: UUID
    candidate_name: str
    action_payload: dict[str, Any]
    reasoning: str
    # What the recruiter did with this card, kept on the saved message so a
    # reopened chat never offers the same action again.
    outcome: Literal["recorded", "dismissed"] | None = None


class SourcingQueryItem(BaseModel):
    platform: str
    platform_name: str
    query_string: str
    boolean_expression: str
    target_url: str
    search_tips: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)


class SourcingPlanBlock(BaseModel):
    type: Literal["sourcing_plan"] = "sourcing_plan"
    hiring_goal_id: UUID
    role_title: str
    target_count: int = 20
    sources: list[str] = Field(default_factory=list)
    queries: list[SourcingQueryItem] = Field(default_factory=list)
    instructions: list[str] = Field(default_factory=list)
    can_launch: bool = True


class SourcingCandidateSummary(BaseModel):
    candidate_id: UUID
    candidate_name: str
    source_platform: str
    external_profile_url: str | None = None
    processing_status: str
    decision_type: str | None = None
    lane: str | None = None
    error_message: str | None = None


class SourcingRunSummaryBlock(BaseModel):
    type: Literal["sourcing_run_summary"] = "sourcing_run_summary"
    run_id: UUID
    hiring_goal_id: UUID
    status: str
    target_count: int
    imported_count: int
    completed_evaluations: int
    processing_count: int
    failed_count: int
    sources: list[str] = Field(default_factory=list)
    recent_candidates: list[SourcingCandidateSummary] = Field(default_factory=list)
    next_step_guidance: str


class ErrorBlock(BaseModel):
    type: Literal["error"] = "error"
    message: str
    recoverable: bool = True


class ClarificationBlock(BaseModel):
    type: Literal["clarification"] = "clarification"
    message: str
    suggestions: list[str] = Field(default_factory=list)
    # What pressing each suggestion asks, when that is more than its label
    # ("Olivia Bennett (cv.pdf)" stands for the whole request about her).
    sends: list[str] = Field(default_factory=list)


# Union type for deserialization
ResponseBlock = (
    TextBlock
    | CandidateCardBlock
    | CandidateListBlock
    | ComparisonTableBlock
    | EvidenceBlock
    | HiringBarBlock
    | StatisticBlock
    | UnknownBlock
    | RelatedEvidenceBlock
    | RagAnswerBlock
    | SourceListBlock
    | ActionConfirmationBlock
    | SourcingPlanBlock
    | SourcingRunSummaryBlock
    | ErrorBlock
    | ClarificationBlock
)


def serialize_blocks(blocks: list[ResponseBlock]) -> list[dict[str, Any]]:
    """Serialize blocks to JSON-safe dicts for API response / DB storage."""
    return [b.model_dump(mode="json") for b in blocks]


def make_error_response(message: str, *, recoverable: bool = True) -> list[ResponseBlock]:
    """Quick helper to build a single-error response."""
    return [ErrorBlock(message=message, recoverable=recoverable)]


def make_clarification_response(
    message: str, suggestions: list[str] | None = None, sends: list[str] | None = None
) -> list[ResponseBlock]:
    """Quick helper to build a clarification response."""
    return [ClarificationBlock(message=message, suggestions=suggestions or [], sends=sends or [])]
