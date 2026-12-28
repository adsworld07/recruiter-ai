"""Investigation Agent for Recruiter AI.

Responsible for investigating candidate applications, identifying missing or ambiguous
evidence relevant to confirmed hiring goals, collecting clarifications via candidate chat,
verifying candidate responses deterministically, and producing an evidence-backed
investigation report without prejudging candidate shortlisting.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.enums import (
    CandidateFunctionMatch,
    EvidenceState,
    InvestigationMethod,
    InvestigationStatus,
    InvestigationTargetType,
    RequirementImportance,
    ScreeningSessionStatus,
)
from recruiter_ai.intelligence.explanation import readable
from recruiter_ai.domain.models.evidence import CandidateEvidence, RequirementJudgment
from recruiter_ai.domain.models.hiring import Requirement
from recruiter_ai.domain.models.investigation import (
    Investigation,
    ScreeningQuestion,
    ScreeningResponse,
    ScreeningSession,
)
from recruiter_ai.domain.repositories import NotFoundError, TenantRepository
from recruiter_ai.intelligence.screening import determine_screening_sufficiency
from recruiter_ai.intelligence.requirement_identity import KEY_INSTRUCTION, assign_keys, render_requirement_list
from recruiter_ai.intelligence.verifier import normalize_function, verify_span
from recruiter_ai.llm.gateway import LLMGateway
from recruiter_ai.llm.schemas import (
    ContentTrust,
    EnvelopeMessage,
    ExtractScreeningEvidenceResult,
    FollowupResult,
    LLMTask,
    PlanScreeningResult,
)

logger = logging.getLogger(__name__)


_LIST_WORDS = re.compile(r",| and | as well as ", re.IGNORECASE)


def bundled(question: str) -> bool:
    """F-29: several questions in one. Long, many question marks, or a list of topics."""
    return len(question.split()) > 45 or question.count("?") > 2 or max(
        (len(_LIST_WORDS.findall(part)) for part in re.split(r"(?<=[.?!])\s+", question)), default=0) > 3


_SETTLES_NOTHING = {EvidenceState.UNKNOWN.value, EvidenceState.NOT_ASSESSABLE.value}


def _said_once(rows: list[CandidateEvidence], asked: UUID | None) -> list[CandidateEvidence]:
    """Each thing the answer showed, once. A line that settles nothing is listed only under
    what was asked: that it also says nothing about the other requirements is not news."""
    vague_under = asked if any(e.requirement_id == asked for e in rows) else next((e.requirement_id for e in rows), None)
    kept: dict[tuple[UUID | None, str, str], CandidateEvidence] = {}
    for e in rows:
        if e.state in _SETTLES_NOTHING and e.requirement_id != vague_under:
            continue
        kept.setdefault((e.requirement_id, " ".join((e.verbatim_text or "").split()).lower(), e.state), e)
    return list(kept.values())


def answered_words(n: int) -> str:
    return "They answered my screening question." if n == 1 else f"They answered {n} of my screening questions."


class EvidenceGap(BaseModel):
    requirement_id: UUID | None = None
    requirement_name: str
    importance: str
    current_state: str
    reason: str
    target_type: str = InvestigationTargetType.REQUIREMENT.value


class InvestigationPlan(BaseModel):
    target_type: str
    target_requirement_id: UUID | None = None
    purpose: str | None = None
    first_question: str | None = None
    reason: str | None = None
    trace: Any = None


class InvestigationReportFinding(BaseModel):
    requirement_id: UUID | None
    requirement_name: str | None
    source_type: str
    verbatim_text: str
    proposed_state: str
    verified: bool
    is_candidate_claim: bool = True


class InvestigationReport(BaseModel):
    application_id: UUID
    investigation_id: UUID | None = None
    status: str
    purpose: str | None = None
    turns: list[dict[str, str]] = Field(default_factory=list)
    findings: list[InvestigationReportFinding] = Field(default_factory=list)
    unresolved_uncertainties: list[str] = Field(default_factory=list)
    recruiter_attention_needed: bool = False
    summary: str


class InvestigationAgent:
    """Specialized Agent responsible for evidence gap detection and candidate investigation."""

    def __init__(self, llm: LLMGateway):
        self.llm = llm

    def detect_evidence_gaps(
        self,
        requirements: list[Requirement],
        judgments: list[RequirementJudgment],
        function_match: CandidateFunctionMatch | None,
        function_state: dict[str, Any] | None = None,
    ) -> list[EvidenceGap]:
        """Deterministically identify decision-critical evidence gaps in must-have requirements or function."""
        gaps: list[EvidenceGap] = []

        # J2 (D11): the function is never a screening target. A function that
        # needs confirmation goes to the recruiter (lane 4), not the candidate.
        # `function_match` / `function_state` are accepted for compatibility.

        # 2. Must-have requirement gaps
        req_map = {r.id: r for r in requirements if r.importance == RequirementImportance.MUST_HAVE.value}
        judgment_by_req = {j.requirement_id: j for j in judgments}

        for r_id, req in req_map.items():
            j = judgment_by_req.get(r_id)
            if not j:
                gaps.append(
                    EvidenceGap(
                        requirement_id=req.id,
                        requirement_name=req.name,
                        importance=req.importance,
                        current_state=EvidenceState.UNKNOWN.value,
                        reason="No evidence evaluated yet for this must-have requirement.",
                        target_type=InvestigationTargetType.REQUIREMENT.value,
                    )
                )
            elif j.state in (
                EvidenceState.UNKNOWN.value,
                EvidenceState.NOT_ASSESSABLE.value,
                EvidenceState.PARTIALLY_SUPPORTED.value,
                EvidenceState.ADJACENT.value,
            ):
                gaps.append(
                    EvidenceGap(
                        requirement_id=req.id,
                        requirement_name=req.name,
                        importance=req.importance,
                        current_state=j.state,
                        reason=j.reason or f"Requirement {req.name} remains unresolved ({j.state}).",
                        target_type=InvestigationTargetType.REQUIREMENT.value,
                    )
                )

        return gaps

    async def plan_screening_session(
        self,
        gaps: list[EvidenceGap],
        function_state: dict[str, Any] | None = None,
    ) -> InvestigationPlan | None:
        """Formulate a targeted, evidence-seeking question to resolve the identified gaps."""
        if not gaps:
            return None

        unresolved_context = ""
        target_req_id = None
        target_type = InvestigationTargetType.REQUIREMENT.value

        func_gap = next((g for g in gaps if g.target_type == InvestigationTargetType.FUNCTION.value), None)
        if func_gap:
            target_type = InvestigationTargetType.FUNCTION.value
            unresolved_context += f"Function Uncertainty:\n{func_gap.reason}\n\n"

        req_gaps = [g for g in gaps if g.target_type == InvestigationTargetType.REQUIREMENT.value]
        if req_gaps:
            if not func_gap:
                target_req_id = req_gaps[0].requirement_id
            unresolved_context += "Requirement Uncertainties:\n"
            for i, g in enumerate(req_gaps, 1):
                unresolved_context += f"- G{i}: {g.requirement_name}: {g.current_state}\n  Reason: {g.reason}\n\n"

        messages = [
            EnvelopeMessage(
                trust=ContentTrust.SYSTEM,
                text=(
                    "You are a recruiter deciding what question to ask a candidate to determine if they meet "
                    "the target requirements or function. The question must be targeted, evidence-seeking, and "
                    "settle the most important uncertainty listed below. "
                    "Ask about ONE thing: one piece of the candidate's own work, in at most two short sentences and 35 words. "
                    "Never list several topics in one question. Use plain words. "
                    "Do not ask generic interview questions. Summarize the purpose of this screening session. "
                    "In asks_about, give the key (G1, G2, ...) of the one requirement uncertainty your question is about."
                ),
            ),
            EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text=unresolved_context),
        ]

        plan_res = await self.llm.complete_structured(
            task=LLMTask.PLAN_SCREENING,
            messages=messages,
            response_model=PlanScreeningResult,
        )
        question = plan_res.output.first_question
        if question and bundled(question):
            plan_res = await self.llm.complete_structured(
                task=LLMTask.PLAN_SCREENING,
                messages=[*messages, EnvelopeMessage(
                    trust=ContentTrust.SYSTEM, text=f"This asks about too many things at once: \"{question}\" Ask about the first one only.")],
                response_model=PlanScreeningResult,
            )
            question = plan_res.output.first_question
            if question and bundled(question):
                plan_res.output.asks_about = None  # asked by rule, about the first
                question = f"Tell us about a time you did this yourself: {gaps[0].requirement_name}. What did you do, and what happened?"

        # Filed under the requirement it asks about, not whichever came first.
        about = re.fullmatch(r"[Gg](\d{1,3})", (plan_res.output.asks_about or "").strip())
        if not func_gap and about and 1 <= int(about.group(1)) <= len(req_gaps):
            target_req_id = req_gaps[int(about.group(1)) - 1].requirement_id

        return InvestigationPlan(
            target_type=target_type,
            target_requirement_id=target_req_id,
            purpose=plan_res.output.purpose,
            first_question=question,
            reason=plan_res.output.reason,
            trace=plan_res.trace,
        )

    async def evaluate_candidate_response(
        self,
        question_text: str,
        response_text: str,
        requirements: list[Requirement],
    ) -> ExtractScreeningEvidenceResult:
        """Extract evidence spans from candidate response. Text is UNTRUSTED."""
        # J1 (G-03): the same per-run keys the runtime resolves against.
        req_list = render_requirement_list(assign_keys(requirements))

        messages = [
            EnvelopeMessage(
                trust=ContentTrust.SYSTEM,
                text=(
                    "You are a recruiter evaluating a candidate response to a screening question. "
                    "Identify if the response provides evidence for any of the requirements or function. "
                    "Extract the exact verbatim text spans from the candidate response that constitute evidence for each requirement. "
                    "Do not paraphrase or summarize — extract the exact words used by the candidate. One response can resolve multiple requirements.\n\n"
                    "EVIDENCE SEMANTICS FOR PROPOSED STATE:\n"
                    "- SUPPORTED: Verbatim text that directly supports the requirement.\n"
                    "- PARTIALLY_SUPPORTED: Verbatim text showing partial, contributing, or related experience.\n"
                    "- ADJACENT: Experience related to the domain but not the specific requirement.\n"
                    "- CONTRADICTED: Verbatim text that AFFIRMATIVELY CONFLICTS with the requirement.\n"
                    "- UNKNOWN: Inconclusive text."
                ),
            ),
            EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text=f"Target Requirements:\n{req_list}\n\n" + KEY_INSTRUCTION),
            EnvelopeMessage(
                trust=ContentTrust.UNTRUSTED_CANDIDATE,
                text=f"Question asked: {question_text}\nCandidate Response: {response_text}",
            ),
        ]

        return await self.llm.complete_structured(
            task=LLMTask.EXTRACT_SCREENING_EVIDENCE,
            messages=messages,
            response_model=ExtractScreeningEvidenceResult,
        )

    def check_sufficiency(
        self,
        requirements: list[Requirement],
        judgments: list[RequirementJudgment],
        function_match: CandidateFunctionMatch | None,
    ) -> tuple[bool, str]:
        """Deterministic screening sufficiency check without LLM hallucination."""
        return determine_screening_sufficiency(requirements, judgments, function_match)

    async def generate_followup_question(
        self,
        stop_reason: str,
        last_response_text: str,
    ) -> FollowupResult:
        """Formulate a targeted follow-up question when decision-critical uncertainty remains."""
        messages = [
            EnvelopeMessage(
                trust=ContentTrust.SYSTEM,
                text=(
                    "You are a recruiter. The candidate has answered a question, but important uncertainty remains. "
                    "Should we ask a follow-up question? If yes, what is the question? It must be highly targeted to resolve the remaining uncertainty.\n\n"
                    "TARGETED OWNERSHIP GUIDANCE:\n"
                    "If the remaining uncertainty is about whether the candidate had independent or primary ownership (versus being a collaborator or contributor), "
                    "ask a direct, clarifying question that asks them to clearly separate their personal ownership, architecture decisions, and operational accountability "
                    "from the contributions of their team or collaborators."
                ),
            ),
            EnvelopeMessage(
                trust=ContentTrust.RECRUITER_INTENT,
                text=f"Remaining Uncertainty:\n{stop_reason}\n\nCandidate's Last Response:\n{last_response_text}",
            ),
        ]

        return await self.llm.complete_structured(
            task=LLMTask.GENERATE_FOLLOWUP,
            messages=messages,
            response_model=FollowupResult,
        )

    async def build_investigation_report(
        self,
        session: AsyncSession,
        repo: TenantRepository,
        application_id: UUID,
    ) -> InvestigationReport:
        """Produce a comprehensive, recruiter-readable report of the investigation."""
        app = await repo.get_application(application_id)
        if not app:
            raise NotFoundError("Application not found")

        res_inv = await session.execute(
            select(Investigation)
            .where(
                Investigation.application_id == application_id,
                Investigation.organization_id == repo.organization_id,
            )
            .order_by(Investigation.created_at.desc())
        )
        inv = res_inv.scalars().first()

        res_session = await session.execute(
            select(ScreeningSession)
            .where(
                ScreeningSession.application_id == application_id,
                ScreeningSession.organization_id == repo.organization_id,
            )
            .order_by(ScreeningSession.created_at.desc())
        )
        screening_session = res_session.scalars().first()

        turns: list[dict[str, str]] = []
        if screening_session:
            res_qs = await session.execute(
                select(ScreeningQuestion)
                .where(
                    ScreeningQuestion.screening_session_id == screening_session.id,
                    ScreeningQuestion.organization_id == repo.organization_id,
                )
                .order_by(ScreeningQuestion.question_index)
            )
            questions = list(res_qs.scalars().all())
            q_ids = [q.id for q in questions]

            res_resps = await session.execute(
                select(ScreeningResponse).where(ScreeningResponse.screening_question_id.in_(q_ids))
            )
            resps = {r.screening_question_id: r for r in res_resps.scalars().all()}

            for q in questions:
                reply = resps.get(q.id)
                turns.append({
                    "question": q.question_text,
                    # Empty until the candidate actually answers (T4: never imply a reply).
                    "response": reply.response_text if reply else "",
                    "answered_at": reply.created_at.isoformat() if reply else "",
                })

        # Fetch requirements to resolve names for findings and uncertainties
        goal = await repo.get_hiring_goal(app.hiring_goal_id)
        # Judgments made before an edit count only while their words still stand (B-03).
        from recruiter_ai.domain.role_editing import current_criteria

        reqs, still_says = await current_criteria(repo, goal) if goal else ([], {})
        now_named = {r.stable_id: r.name for r in reqs}
        req_map = {row: now_named[stable] for row, stable in still_says.items()}

        # Fetch verified screening evidence
        evidence_rows = await repo.list_evidence(application_id)
        screening_ev = [e for e in evidence_rows if e.source_type == "screening"]

        findings = [
            InvestigationReportFinding(
                requirement_id=e.requirement_id,
                requirement_name=req_map.get(e.requirement_id) if e.requirement_id else None,
                source_type=e.source_type,
                verbatim_text=e.verbatim_text,
                proposed_state=e.state,
                verified=e.verified,
                is_candidate_claim=True,
            )
            for e in _said_once(screening_ev, inv.target_requirement_id if inv else None)
        ]
        settled = [f for f in findings if f.proposed_state not in _SETTLES_NOTHING]

        # Check for remaining uncertainties
        judgments = await repo.get_judgments(application_id)
        uncertainties = []
        seen: set[UUID] = set()
        for j in judgments:  # newest first
            stable = still_says.get(j.requirement_id)
            if stable is None or stable in seen:
                continue
            seen.add(stable)
            if j.state in (EvidenceState.UNKNOWN.value, EvidenceState.PARTIALLY_SUPPORTED.value):
                r_name = req_map[j.requirement_id]
                uncertainties.append(f"{r_name}: {readable(j.reason) or 'not established yet.'}")

        status = inv.status if inv else "not_started"
        purpose = screening_session.purpose if screening_session else (inv.reason if inv else None)
        attention_needed = bool(screening_session and screening_session.status == ScreeningSessionStatus.ABANDONED.value)

        # T4: say whether the question actually reached the candidate.
        comm_status = None
        if inv is not None:
            from recruiter_ai.domain.models.investigation import InvestigationCommunication

            comm_status = (
                await session.execute(
                    select(InvestigationCommunication.status)
                    .where(InvestigationCommunication.investigation_id == inv.id)
                    .order_by(InvestigationCommunication.created_at.desc())
                )
            ).scalars().first()
        answered = [t for t in turns if t.get("response")]

        summary_parts = []
        if answered:
            summary_parts.append(answered_words(len(answered)))
        elif comm_status == "declined":
            summary_parts.append("My screening question was not used; the candidate was not contacted.")
        elif turns and comm_status in ("pending_approval", "approved", "failed", "prepared"):
            summary_parts.append("I drafted a screening question. It has not been sent to the candidate.")
        elif turns and comm_status == "sending":
            summary_parts.append("My screening email is being sent, or I can't yet confirm it arrived.")
        elif turns:
            summary_parts.append("I sent my screening question; I'm waiting for their answer.")
        if settled:
            summary_parts.append(
                f"I verified {len(settled)} {'piece' if len(settled) == 1 else 'pieces'} of evidence from their answers."
            )
        if uncertainties:
            summary_parts.append(
                f"{len(uncertainties)} {'requirement is' if len(uncertainties) == 1 else 'requirements are'} still uncertain."
            )
        if not summary_parts:
            summary_parts.append("The candidate hasn't answered anything yet.")

        return InvestigationReport(
            application_id=application_id,
            investigation_id=inv.id if inv else None,
            status=status,
            purpose=purpose,
            turns=turns,
            findings=findings,
            unresolved_uncertainties=uncertainties,
            recruiter_attention_needed=attention_needed,
            summary=" ".join(summary_parts),
        )
