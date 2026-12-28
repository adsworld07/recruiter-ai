import asyncio
import logging
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select

from recruiter_ai.domain import acknowledgements, clients
from recruiter_ai.domain.enums import ConfirmationState

from recruiter_ai.domain.hiring import (
    CreateHiringGoalInput,
    ReplaceRequirementsInput,
    create_hiring_goal,
    replace_requirements,
)
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
from recruiter_ai.domain.public_jobs import (
    JOB_FACTS,
    CreatePublicJobInput,
    UpdatePublicJobInput,
    create_public_job,
    new_slug,
    publish_public_job,
    update_public_job,
)
from recruiter_ai.domain.repositories import DomainError, NotFoundError
from recruiter_ai.domain.role_closing import CLOSED, Outcome, close_check, close_role, hired_people
from recruiter_ai.domain.role_editing import CriterionIn, copy_role, edit_criteria
from recruiter_ai.http.deps import DbDep, LlmDep, PrincipalDep, RepoDep, VerifiedPrincipalDep
from recruiter_ai.intelligence.understand import understand_hiring_goal
from recruiter_ai.intelligence.generate_job import generate_public_job
from recruiter_ai.intelligence.recruiter_words import already_ranked, answers_only

from recruiter_ai.intelligence.fairness import lint_requirement
from recruiter_ai.intelligence.function_taxonomy import FUNCTIONS, canonical_function
from recruiter_ai.llm.retry import with_transient_retry

router = APIRouter(prefix="/v1/hiring-goals", tags=["hiring-goals"])
logger = logging.getLogger(__name__)

# The job page is confirmed, and the list of what to look for has been drafted from it.
_CONFIRMED_NOT_LIVE = {"job_confirmed", "evaluation_generating", "evaluation_drafted", "evaluation_confirmed"}


def function_decided(role) -> bool:
    """A role may go live only once its function is known: read by the Twin
    (a label from the closed list) or decided by the recruiter, who may also
    say the role has no single function. Without this every candidate is
    judged "function unknown" and no one can ever be recommended."""
    if role is None:
        return False
    if role.function_label:
        return True
    return (role.structured or {}).get("function_set_by") == "recruiter"


class RequirementOut(BaseModel):
    id: UUID
    stable_id: UUID
    version: int
    name: str
    description: str
    importance: str
    type: str
    evidence_needed: str | None
    unknown_policy: str | None
    adjacent_policy: str | None
    function_hint: str | None
    source: str
    confirmation_state: str
    # AI §6: protected-characteristic warnings from the criteria linter.
    fairness_flags: list[dict[str, str]] = []


class RoleOut(BaseModel):
    id: UUID
    function_label: str | None
    function_confidence: str
    seniority: str | None
    location: str | None
    summary: str | None
    structured: dict = {}
    # True once the function is read by the Twin or decided by the recruiter;
    # publishing is refused until then.
    function_decided: bool = False
    function_set_by: str | None = None
    function_options: list[str] = Field(default_factory=lambda: list(FUNCTIONS))


class PublicJobOut(BaseModel):
    """Recruiter-facing PublicJob representation (includes slug for link sharing)."""

    id: UUID
    slug: str
    public_title: str
    public_description: str
    location: str | None
    work_mode: str | None
    employment_type: str | None
    pay: str | None = None
    status: str
    application_form: list[dict] | None = None
    published_at: str | None
    closed_at: str | None
    updated_at: str | None = None


class HiringGoalOut(BaseModel):
    id: UUID
    title: str
    description_raw: str
    status: str
    target_hires: int
    intent_version: int
    requirements_version: int
    policy_version: int
    role: RoleOut | None = None
    requirements: list[RequirementOut] = Field(default_factory=list)
    public_job: PublicJobOut | None = None
    created_at: str | None = None
    updated_at: str | None = None
    # How the role ended (B-02), and who filled it.
    close_outcome: str | None = None
    close_reason: str | None = None
    closed_at: str | None = None
    hired: list[dict[str, str]] = Field(default_factory=list)
    # B-14: whose emails this role's news goes to. None: everyone's.
    owner: dict[str, str] | None = None
    # Who the role is for, and whether candidates see that name.
    client_name: str | None = None
    client_named: bool = False
    # An open role with no client, in a workspace whose other roles have one:
    # its emails would say the job is at the agency.
    client_missing: bool = False


def _req_out(row: Requirement) -> RequirementOut:
    return RequirementOut(
        id=row.id,
        stable_id=row.stable_id,
        version=row.version,
        name=row.name,
        description=row.description,
        importance=row.importance,
        type=row.type,
        evidence_needed=row.evidence_needed,
        unknown_policy=row.unknown_policy,
        adjacent_policy=row.adjacent_policy,
        function_hint=row.function_hint,
        source=row.source,
        confirmation_state=row.confirmation_state,
        fairness_flags=[
            {"characteristic": f.characteristic, "matched": f.matched, "suggestion": f.suggestion}
            for f in lint_requirement(f"{row.name}. {row.description or ''}")
        ],
    )


async def _owner(repo: RepoDep, goal: HiringGoal) -> dict[str, str] | None:
    from recruiter_ai.domain.models.user import Membership, User

    if goal.owner_user_id is None:
        return None
    u = (await repo.session.execute(select(User).join(Membership, Membership.user_id == User.id).where(
        User.id == goal.owner_user_id, Membership.organization_id == goal.organization_id))).scalar_one_or_none()
    return {"user_id": str(u.id), "name": u.name or u.email} if u else None  # they left: nobody owns it


async def _client_missing(repo: RepoDep, goal: HiringGoal) -> bool:
    if goal.client_name or goal.status in CLOSED:
        return False
    return (await repo.session.execute(select(HiringGoal.id).where(
        HiringGoal.organization_id == goal.organization_id, HiringGoal.client_name.is_not(None)).limit(1))).first() is not None


async def _goal_out(repo: RepoDep, goal: HiringGoal, hired: list[dict[str, str]] | None = None) -> HiringGoalOut:
    one_role = hired is None  # a list of roles has no header to say it in
    if hired is None:
        hired = (await hired_people(repo, [goal.id]))[goal.id]
    role = await repo.get_role_for_goal(goal.id)
    reqs = await repo.current_requirements(goal)
    pj = await repo.get_public_job_for_goal(goal.id)
    pj_out = None
    if pj is not None:
        pj_out = PublicJobOut(
            id=pj.id,
            slug=pj.slug,
            public_title=pj.public_title,
            public_description=pj.public_description,
            location=pj.location,
            work_mode=pj.work_mode,
            employment_type=pj.employment_type,
            pay=pj.pay,
            status=pj.status,
            application_form=pj.application_form,
            published_at=pj.published_at.isoformat() if pj.published_at else None,
            closed_at=pj.closed_at.isoformat() if pj.closed_at else None,
            updated_at=pj.updated_at.isoformat() if pj.updated_at else None,
        )
    canonical_title = pj.public_title.strip() if (pj and pj.public_title and pj.public_title.strip()) else goal.title
    return HiringGoalOut(
        id=goal.id,
        owner=await _owner(repo, goal),
        client_name=goal.client_name,
        client_named=goal.client_named,
        client_missing=one_role and await _client_missing(repo, goal),
        title=canonical_title,
        description_raw=goal.description_raw,
        status=goal.status,
        target_hires=goal.target_hires,
        intent_version=goal.intent_version,
        requirements_version=goal.requirements_version,
        policy_version=goal.policy_version,
        role=None
        if role is None
        else RoleOut(
            id=role.id,
            function_label=role.function_label,
            function_confidence=role.function_confidence,
            seniority=role.seniority,
            location=role.location,
            summary=role.summary,
            structured=role.structured,
            function_decided=function_decided(role),
            function_set_by=(role.structured or {}).get("function_set_by")
            or ("twin" if role.function_label else None),
        ),
        requirements=[_req_out(r) for r in reqs],
        public_job=pj_out,
        created_at=goal.created_at.isoformat() if goal.created_at else None,
        updated_at=goal.updated_at.isoformat() if goal.updated_at else None,
        close_outcome=goal.close_outcome,
        close_reason=goal.close_reason,
        closed_at=goal.closed_at.isoformat() if goal.closed_at else None,
        hired=hired,
    )


@router.post("", status_code=201)
async def create_goal(
    payload: CreateHiringGoalInput,
    db: DbDep,
    repo: RepoDep,
    principal: PrincipalDep,
) -> HiringGoalOut:
    goal = await create_hiring_goal(db, repo, created_by=principal.user_id, data=payload)
    return await _goal_out(repo, goal)

class MessageOut(BaseModel):
    id: UUID
    role: str
    content: str
    created_at: str

@router.get("/{hiring_goal_id}/messages")
async def get_messages(
    hiring_goal_id: UUID,
    repo: RepoDep,
) -> list[MessageOut]:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    messages = await repo.list_hiring_goal_messages(hiring_goal_id)
    return [
        MessageOut(
            id=m.id,
            role=m.role,
            content=m.content,
            created_at=m.created_at.isoformat()
        )
        for m in messages
    ]

class ClarificationAnswerInput(BaseModel):
    clarification_id: str
    selected_options: list[str]
    custom_value: str | None = None

class ChatInput(BaseModel):
    content: str | None = None
    clarification_answers: list[ClarificationAnswerInput] = []

class ClarificationOptionLLM(BaseModel):
    id: str
    label: str


class ClarificationLLM(BaseModel):
    id: str
    question: str
    reason: str = Field(description="Why this affects candidate evaluation or role requirements.")
    input_type: Literal["single_select", "multi_select"]
    options: list[ClarificationOptionLLM]
    allow_custom: bool = True


class ChatResponseLLM(BaseModel):
    response: str = Field(description="The conversational reply from the recruiter assistant. Keep it very concise.")
    is_ready_to_draft: bool = Field(description="Set to true if you have enough information to draft a 70-80% accurate public job description.")
    clarifications: list[ClarificationLLM] = Field(description="0 to 3 high-value structured clarifications to ask the recruiter. Only ask if it materially changes evaluation.")


@router.post("/{hiring_goal_id}/chat")
async def chat_with_twin(
    hiring_goal_id: UUID,
    payload: ChatInput,
    db: DbDep,
    repo: RepoDep,
    llm: LlmDep,
) -> HiringGoalOut:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
        
    from recruiter_ai.domain.hiring import add_chat_message
    role = await repo.get_role_for_goal(goal.id)

    # Process structured answers
    structured_updates = []
    if payload.clarification_answers and role:
        active = role.structured.get("active_clarifications", [])
        active_by_id = {c["id"]: c for c in active}
        
        for ans in payload.clarification_answers:
            if ans.clarification_id in active_by_id:
                clarification = active_by_id[ans.clarification_id]
                # Store what the recruiter actually chose (the option label), not the option id.
                labels_by_id = {
                    o.get("id"): o.get("label")
                    for o in clarification.get("options", [])
                    if isinstance(o, dict)
                }
                chosen = [labels_by_id.get(o) or o for o in ans.selected_options]
                if ans.custom_value and ans.custom_value.strip():
                    chosen.append(ans.custom_value.strip())
                structured_updates.append(f"Decision on '{clarification['question']}': {', '.join(chosen)}")
                
        # Resolve active clarifications that were answered
        answered_ids = {a.clarification_id for a in payload.clarification_answers}
        role.structured = {
            **role.structured,
            "active_clarifications": [c for c in active if c["id"] not in answered_ids]
        }
        db.add(role)

    # Construct the user message
    user_msg_parts = []
    if payload.content and payload.content.strip():
        user_msg_parts.append(payload.content.strip())
    if structured_updates:
        user_msg_parts.append("\n[Structured Answers Provided]:\n" + "\n".join(structured_updates))
        
    user_msg = "\n\n".join(user_msg_parts)
    if goal.client_name is None:
        # "for my client PayNest": on the role from the start, and private until they choose to name it.
        goal.client_name = clients.named_in(payload.content)
    if user_msg:
        await add_chat_message(db, repo, goal.id, "user", user_msg)
    
    # 1. Fetch chat history
    messages = await repo.list_hiring_goal_messages(goal.id)
    chat_strings = [f"{m.role.capitalize()}: {m.content}" for m in messages]
    
    # Generate conversational reply
    from recruiter_ai.llm.schemas import LLMTask, ContentTrust, EnvelopeMessage
    from pydantic import BaseModel, Field
    
    prompt = """
    You are Twin, an expert technical recruiter helping a hiring manager define a role.
    You are not conducting an interview. Your job is to reduce recruiter effort.
    
    RULES:
    1. Extract what the recruiter has already told you.
    2. Draft early. If you have enough information to create a reasonable 70-80% job draft, set is_ready_to_draft to true.
    3. Ask ONLY when the answer materially changes the hiring goal or evaluation.
    4. Provide structured clarification options when the answer is categorical (e.g. required vs preferred, strict vs loose).
    5. Ask at most 1-3 high-value clarifications per turn.
    6. Do not ask for information that can simply be edited in the artifact directly (like exactly how to phrase a bullet point).
    7. Missing information is not automatically a problem. Do not invent requirements.
    8. Your 'response' text should be extremely concise. Let the clarification cards do the work.
    9. You cannot change the draft in this reply. It is revised after you answer, and the screen says what changed.
       Never say you have updated, added, confirmed or changed anything in it. Say what you understood instead.
    10. "Needs someone fast" or "ASAP" is about how soon to hire. It says nothing about the person.
    """
    
    def chat_task_factory():
        return llm.complete_structured(
            task=LLMTask.GENERATE_FOLLOWUP,
            response_model=ChatResponseLLM,
            messages=[
                EnvelopeMessage(trust=ContentTrust.SYSTEM, text=prompt),
                EnvelopeMessage(trust=ContentTrust.RECRUITER_INTENT, text="\n".join(chat_strings))
            ]
        )

    if role:
        understand_task = with_transient_retry(lambda: understand_hiring_goal(goal, role, chat_strings, llm, latest=user_msg))
        gather_results = await asyncio.gather(
            with_transient_retry(lambda: chat_task_factory()), understand_task, return_exceptions=True
        )
        chat_res, understand_res = gather_results[0], gather_results[1]
    else:
        try:
            chat_res = await with_transient_retry(lambda: chat_task_factory())
        except Exception as e:
            chat_res = e
        understand_res = None

    from recruiter_ai.llm.gateway import DailyLimitReached

    for res in (chat_res, understand_res):
        if isinstance(res, DailyLimitReached):
            # Say so plainly (429) instead of "could you repeat?": repeating
            # cannot help until the reset.
            raise res
    if isinstance(chat_res, Exception):
        bot_reply = "I encountered an error thinking about that. Could you repeat?"
        is_ready = False
        clarifications = []
        logger.warning("hiring_goal.chat_failed goal=%s error=%s", goal.id, type(chat_res).__name__)
    else:
        bot_reply = chat_res.output.response
        is_ready = chat_res.output.is_ready_to_draft
        theirs = answers_only("\n".join(m.content for m in messages if m.role == "user"))
        clarifications = [c.model_dump() for c in chat_res.output.clarifications if not already_ranked(c.question, theirs)]

    if role:
        # What is still worth asking, now that they have written back. Something in
        # their own words was read whole: an earlier question it settled goes, even
        # when there is nothing new to ask. A click answers only its own question.
        wrote = bool(payload.content and payload.content.strip()) and not isinstance(chat_res, Exception)
        if clarifications or wrote:
            role.structured = {**role.structured, "active_clarifications": clarifications}
            db.add(role)
            
        # Extract requirements behind the scenes if successful
        understood = bool(understand_res) and not isinstance(understand_res, Exception)
        if understood:
            role, requirements = understand_res
            role.structured = {**(role.structured or {}), "understood": True}
            # Supersede previous unconfirmed proposed requirements for this goal at current version
            await db.execute(
                delete(Requirement).where(
                    Requirement.hiring_goal_id == goal.id,
                    Requirement.version == goal.requirements_version,
                    Requirement.confirmation_state == ConfirmationState.PROPOSED.value,
                )
            )
            db.add_all(requirements)
        elif isinstance(understand_res, Exception):
            # The role was not read. Never draft (and so never publish) on a
            # half-read role: every candidate would be judged with no function.
            logger.warning("hiring_goal.understand_failed goal=%s error=%s", goal.id, type(understand_res).__name__)
            is_ready = False
            bot_reply = (
                f"{bot_reply}\n\n" if not isinstance(chat_res, Exception) else ""
            ) + (
                "I couldn't finish reading the role because the AI service was busy, so I haven't drafted "
                "anything yet. Send your message again (or just say \"continue\") and I'll pick up from here."
            )

        from recruiter_ai.domain.hiring import transition_status
        if is_ready and goal.status != "job_drafted":
            try:
                transition_status(goal, "job_drafted")
                # The writing starts now: nothing is drafted yet when this is said.
                ready = "That's enough for me to write the job description. Read"
                if clarifications:  # not enough yet: a question of the Twin's is still open under this message
                    one = len(clarifications) == 1
                    ready = ("I'll start writing the job description now. Your "
                             f"{'answer to the question' if one else 'answers to the questions'} below {'goes' if one else 'go'} into it. Then read")
                bot_reply += f"\n\n{ready} it through, change anything you like, then confirm it."
            except Exception:
                pass
                
        if goal.status in _CONFIRMED_NOT_LIVE:
            bot_reply += ("\n\nI can change the job page from here. What I'll look for changes only in its list, with Edit, Add or Remove.")
        await db.flush()
        await add_chat_message(db, repo, goal.id, "assistant", bot_reply)
    else:
        await add_chat_message(db, repo, goal.id, "assistant", bot_reply)
        await db.flush()
    
    return await _goal_out(repo, goal)


@router.get("")
async def list_goals(repo: RepoDep) -> list[HiringGoalOut]:
    goals = await repo.list_hiring_goals()
    hired = await hired_people(repo, [g.id for g in goals])
    return [await _goal_out(repo, g, hired[g.id]) for g in goals]


@router.get("/{hiring_goal_id}")
async def get_goal(hiring_goal_id: UUID, repo: RepoDep) -> HiringGoalOut:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    return await _goal_out(repo, goal)


@router.put("/{hiring_goal_id}/requirements")
async def put_requirements(
    hiring_goal_id: UUID,
    payload: ReplaceRequirementsInput,
    db: DbDep,
    repo: RepoDep,
) -> HiringGoalOut:
    goal = await replace_requirements(db, repo, hiring_goal_id=hiring_goal_id, data=payload)
    return await _goal_out(repo, goal)


class SetFunctionInput(BaseModel):
    # One of the closed function list, or null for "this role has no single function".
    function_label: str | None = None


@router.put("/{hiring_goal_id}/function")
async def set_role_function(
    hiring_goal_id: UUID,
    payload: SetFunctionInput,
    db: DbDep,
    repo: RepoDep,
    principal: PrincipalDep,
) -> HiringGoalOut:
    """The recruiter decides the role's function (J2 closed list).

    Changing it changes how every candidate's background is compared, so it
    bumps the intent version: candidates already read are then offered for
    re-evaluation (never re-run automatically, D13)."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    if goal.status == "closed":
        raise DomainError("goal_closed", "This role is closed. Copy it to start again.", 409)
    role = await repo.get_role_for_goal(goal.id)
    if role is None:
        raise NotFoundError("Role not found")
    label = None
    if payload.function_label is not None and payload.function_label.strip():
        label = canonical_function(payload.function_label)
        if label is None:
            raise DomainError(
                "unknown_function",
                f"'{payload.function_label}' is not one of the functions I know. Choose one from the list.",
                422,
            )
    changed = label != role.function_label or (role.structured or {}).get("function_set_by") != "recruiter"
    role.function_label = label
    role.function_confidence = "known" if label else "unknown"
    role.structured = {
        **(role.structured or {}),
        "function_set_by": "recruiter",
        "function_set_by_user_id": str(principal.user_id),
    }
    if changed and goal.status in ("published", "evaluation_confirmed"):
        goal.intent_version += 1
    logger.info(
        "hiring_goal.function_set goal=%s user=%s function=%s", goal.id, principal.user_id, label or "none"
    )
    await db.flush()
    return await _goal_out(repo, goal)


def _job_facts(payload: UpdatePublicJobInput | None, role) -> dict[str, str | None]:
    """Place, work mode, employment type and pay for a new job page. What the
    recruiter said when describing the role stands unless they sent something
    else (F-08)."""
    said = {"location": role.location if role else None, **((role.structured or {}).get("job_facts") or {} if role else {})}
    given = payload.model_fields_set if payload else set()
    return {k: ((getattr(payload, k) if k in given else said.get(k)) or "").strip() or None for k in JOB_FACTS}


@router.post("/{hiring_goal_id}/public-job/confirm")
async def confirm_public_job(
    hiring_goal_id: UUID,
    db: DbDep,
    repo: RepoDep,
    payload: UpdatePublicJobInput | None = None,
) -> HiringGoalOut:
    from recruiter_ai.domain.hiring import transition_status
    
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
        
    pj = await repo.get_public_job_for_goal(hiring_goal_id)
    if pj is None:
        role = await repo.get_role_for_goal(hiring_goal_id)
        default_title = role.function_label if role and role.function_label else goal.title
        default_description = role.summary if role and role.summary else goal.description_raw
        await create_public_job(
            db, repo, hiring_goal_id=hiring_goal_id, 
            data=CreatePublicJobInput(
                public_title=payload.public_title if payload and payload.public_title else default_title,
                public_description=payload.public_description if payload and payload.public_description else default_description,
                application_form=payload.application_form if payload else None,
                **_job_facts(payload, role),
            )
        )
        pj = await repo.get_public_job_for_goal(hiring_goal_id)
    else:
        if payload:
            await update_public_job(db, repo, hiring_goal_id=hiring_goal_id, data=payload)
        if goal.status == "job_drafted" and pj.published_at is None:
            # The draft was saved while its title was still changing; nobody has the link yet.
            pj.slug = new_slug(pj.public_title)
        
    # Synchronize canonical title to hiring goal
    if payload and payload.public_title and payload.public_title.strip():
        goal.title = payload.public_title.strip()
    elif pj and pj.public_title and pj.public_title.strip():
        goal.title = pj.public_title.strip()

    transition_status(goal, "job_confirmed")
    await db.flush()
    return await _goal_out(repo, goal)

@router.post("/{hiring_goal_id}/evaluation/generate")
async def generate_evaluation_draft(
    hiring_goal_id: UUID,
    db: DbDep,
    repo: RepoDep,
    llm: LlmDep,
) -> HiringGoalOut:
    from recruiter_ai.domain.hiring import transition_status
    from recruiter_ai.intelligence.generate_job import generate_evaluation_method
    
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
        
    transition_status(goal, "evaluation_generating")
    await db.flush()
    
    try:
        role = await repo.get_role_for_goal(goal.id)
        reqs = await repo.current_requirements(goal)
        pj = await repo.get_public_job_for_goal(goal.id)
        pj_text = pj.public_description if pj else ""
        
        # Get full conversation history
        messages = await repo.list_hiring_goal_messages(goal.id)
        
        # Generate evaluation method using two-stage pipeline
        eval_draft = await with_transient_retry(
            lambda: generate_evaluation_method(goal, role, pj_text, list(reqs), messages, llm)
        )
        
        # Convert evaluation draft back to requirement drafts
        from recruiter_ai.domain.requirements import RequirementDraft
        from recruiter_ai.domain.enums import RequirementType, RequirementSource, ConfirmationState, RequirementImportance
        
        draft_reqs = []
        for crit in eval_draft.criteria:
            draft_reqs.append(
                RequirementDraft(
                    name=crit.name,
                    description=crit.description,
                    importance=RequirementImportance.MUST_HAVE if crit.status == "required" else RequirementImportance.PREFERRED,
                    type=RequirementType.OTHER,
                    evidence_needed=crit.evidence_expectation,
                    source=RequirementSource.TWIN_EXTRACTED,
                    confirmation_state=ConfirmationState.PROPOSED,
                )
            )
            
        # We also need to map the new policies. Since RequirementDraft doesn't have them yet, we need to update it.
        # But wait, RequirementDraft is in recruiter_ai.domain.requirements. Let's just create raw Requirement rows for now
        # and bump the version manually.
        
        new_version = goal.requirements_version + 1
        from recruiter_ai.domain.models.hiring import Requirement
        from datetime import datetime, UTC
        from uuid import uuid4
        
        for crit in eval_draft.criteria:
            db.add(Requirement(
                id=uuid4(),
                organization_id=goal.organization_id,
                hiring_goal_id=goal.id,
                version=new_version,
                stable_id=uuid4(),
                name=crit.name,
                description=crit.description,
                importance="must_have" if crit.status == "required" else "preferred",
                type="other",
                evidence_needed=crit.evidence_expectation,
                unknown_policy=crit.unknown_policy,
                adjacent_policy=crit.adjacent_policy,
                source="twin_extracted",
                confirmation_state="proposed",
                created_at=datetime.now(UTC)
            ))
        goal.requirements_version = new_version
        
        transition_status(goal, "evaluation_drafted")
        await db.flush()
    except Exception as e:
        transition_status(goal, "job_confirmed")
        await db.flush()
        raise e
        
    return await _goal_out(repo, goal)
        
@router.post("/{hiring_goal_id}/evaluation/confirm")
async def confirm_evaluation(
    hiring_goal_id: UUID,
    db: DbDep,
    repo: RepoDep,
) -> HiringGoalOut:
    from recruiter_ai.domain.hiring import transition_status
    
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
            
    reqs = await repo.current_requirements(goal)
    has_proposed = any(r.confirmation_state == "proposed" for r in reqs)
    
    if has_proposed:
        new_version = goal.requirements_version + 1
        from recruiter_ai.domain.models.hiring import Requirement
        from datetime import datetime, UTC
        from uuid import uuid4
        for r in reqs:
            db.add(Requirement(
                id=uuid4(),
                organization_id=r.organization_id,
                hiring_goal_id=r.hiring_goal_id,
                version=new_version,
                stable_id=r.stable_id,
                name=r.name,
                description=r.description,
                importance=r.importance,
                type=r.type,
                evidence_needed=r.evidence_needed,
                unknown_policy=r.unknown_policy,
                adjacent_policy=r.adjacent_policy,
                function_hint=r.function_hint,
                source="recruiter_confirmation",
                confirmation_state="confirmed",
                created_at=datetime.now(UTC)
            ))
        goal.requirements_version = new_version

    transition_status(goal, "evaluation_confirmed")
    await db.flush()
    return await _goal_out(repo, goal)


# ── Public Job management ────────────────────────────────────────

class PublicJobDraftOut(BaseModel):
    title: str
    about_role: str
    responsibilities: list[str]
    qualifications: list[str]
    skills: list[str]
    nice_to_have: list[str]
    company_context: str | None = None
    why_this_role: str | None = None
    # When revising: the sections that differ from the draft that was sent.
    changed_sections: list[str] = Field(default_factory=list)


class CurrentDraftIn(BaseModel):
    """The draft as the recruiter has it, edits included."""

    title: str = Field(max_length=300)
    about_role: str = Field(default="", max_length=20_000)
    responsibilities: list[str] = Field(default_factory=list, max_length=60)
    qualifications: list[str] = Field(default_factory=list, max_length=60)
    skills: list[str] = Field(default_factory=list, max_length=60)
    nice_to_have: list[str] = Field(default_factory=list, max_length=60)
    company_context: str | None = Field(default=None, max_length=20_000)
    why_this_role: str | None = Field(default=None, max_length=20_000)


class GenerateDraftIn(BaseModel):
    current: CurrentDraftIn | None = None


@router.put("/{hiring_goal_id}/public-job/draft")
async def save_public_job_draft(
    hiring_goal_id: UUID, payload: CreatePublicJobInput, db: DbDep, repo: RepoDep
) -> HiringGoalOut:
    """Keep the job description as the recruiter edits it, before they confirm it."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    if goal.status != "job_drafted":
        raise DomainError("not_a_draft", "This job description is already confirmed.", 409)
    if await repo.get_public_job_for_goal(hiring_goal_id) is None:
        await create_public_job(db, repo, hiring_goal_id=hiring_goal_id, data=payload)
    else:
        await update_public_job(db, repo, hiring_goal_id=hiring_goal_id, data=UpdatePublicJobInput(**payload.model_dump()))
    goal.title = payload.public_title.strip()
    await db.flush()
    return await _goal_out(repo, goal)


@router.post("/{hiring_goal_id}/public-job/generate")
async def generate_public_job_draft(
    hiring_goal_id: UUID,
    repo: RepoDep,
    llm: LlmDep,
    payload: GenerateDraftIn | None = None,
) -> PublicJobDraftOut:
    """Write the job description, or revise the recruiter's own draft (`current`)
    after they asked for a change. Saves nothing; see PUT /public-job/draft."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
        
    reqs = await repo.current_requirements(goal)
        
    role = await repo.get_role_for_goal(goal.id)
    if role is None:
        raise ValueError("Cannot generate public job draft without a role")
    messages = await repo.list_hiring_goal_messages(goal.id)
    current = payload.current.model_dump() if payload and payload.current else None
        
    draft = await with_transient_retry(lambda: generate_public_job(
        goal, role, reqs, llm, messages=messages, current=current))
    return PublicJobDraftOut(
        title=draft.title,
        about_role=draft.about_role,
        responsibilities=draft.responsibilities,
        qualifications=draft.qualifications,
        skills=draft.skills,
        nice_to_have=draft.nice_to_have,
        company_context=draft.company_context,
        why_this_role=draft.why_this_role,
        changed_sections=draft.changed_sections,
    )

@router.post("/{hiring_goal_id}/publish", status_code=201)
async def publish_job(
    hiring_goal_id: UUID,
    db: DbDep,
    repo: RepoDep,
    _verified: VerifiedPrincipalDep,
    payload: UpdatePublicJobInput | None = None,
) -> HiringGoalOut:
    """Create and/or publish the PublicJob for an active HiringGoal.

    If a payload is provided, the PublicJob is initialized (or updated)
    with those custom candidate-facing values atomically before publishing.
    """
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    if not function_decided(await repo.get_role_for_goal(hiring_goal_id)):
        raise DomainError(
            "role_function_required",
            "Choose what kind of work this role is (for example Software Engineering) before publishing. "
            "I use it to tell a relevant background from a different one.",
            409,
        )
    if not any(r.importance == "must_have" for r in await repo.current_requirements(goal)):
        raise DomainError(
            "must_have_required",
            "Mark at least one requirement as a must-have before publishing. Without one I "
            "can't tell who meets the bar, so I'd recommend no one.",
            409,
        )

    pj = await repo.get_public_job_for_goal(hiring_goal_id)
    if pj is None:
        role = await repo.get_role_for_goal(hiring_goal_id)
        
        # Determine defaults based on the new spec
        default_title = role.function_label if role and role.function_label else goal.title
        default_description = role.summary if role and role.summary else goal.description_raw
        
        pj = await create_public_job(
            db,
            repo,
            hiring_goal_id=hiring_goal_id,
            data=CreatePublicJobInput(
                public_title=payload.public_title if payload and payload.public_title else default_title,
                public_description=payload.public_description if payload and payload.public_description else default_description,
                application_form=payload.application_form if payload else None,
                **_job_facts(payload, role),
            ),
        )

    else:
        # If it already exists, update it if a payload was provided
        if payload:
            await update_public_job(db, repo, hiring_goal_id=hiring_goal_id, data=payload)

    # Synchronize canonical title to hiring goal
    if payload and payload.public_title and payload.public_title.strip():
        goal.title = payload.public_title.strip()
    elif pj and pj.public_title and pj.public_title.strip():
        goal.title = pj.public_title.strip()

    await publish_public_job(db, repo, hiring_goal_id=hiring_goal_id)

    from recruiter_ai.domain.hiring import transition_status
    transition_status(goal, "published")
    await db.flush()

    return await _goal_out(repo, goal)


@router.get("/{hiring_goal_id}/public-job")
async def get_public_job(
    hiring_goal_id: UUID,
    repo: RepoDep,
) -> HiringGoalOut:
    """Preview the public job. Returns the full HiringGoalOut with public_job populated."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    return await _goal_out(repo, goal)


@router.patch("/{hiring_goal_id}/public-job")
async def edit_public_job(
    hiring_goal_id: UUID,
    payload: UpdatePublicJobInput,
    db: DbDep,
    repo: RepoDep,
) -> HiringGoalOut:
    """Edit candidate-facing publication fields.

    Never modifies HiringGoal requirements, importance, or Twin decision logic.
    Changing public_title does NOT change slug — shared links remain valid.
    Closed PublicJob is immutable.
    """
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    pj = await update_public_job(db, repo, hiring_goal_id=hiring_goal_id, data=payload)
    goal.title = pj.public_title  # one title everywhere (emails, digest, Home)
    await db.flush()
    return await _goal_out(repo, goal)


async def _ack_job(db, repo, hiring_goal_id: UUID):
    from recruiter_ai.domain.models.public_job import PublicJob

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    pj = (await db.execute(select(PublicJob).where(
        PublicJob.hiring_goal_id == goal.id, PublicJob.organization_id == repo.organization_id))).scalar_one_or_none()
    return goal, pj


@router.get("/{hiring_goal_id}/acknowledgement")
async def get_acknowledgement(hiring_goal_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> dict[str, Any]:
    """The email every applicant gets (B-08), or a suggested text when it is off."""
    goal, pj = await _ack_job(db, repo, hiring_goal_id)
    return await acknowledgements.describe(
        db, pj, role_title=pj.public_title if pj else goal.title, sender=principal.name or principal.email,
        organization_id=goal.organization_id, company=clients.client_words(goal))


@router.put("/{hiring_goal_id}/acknowledgement")
async def put_acknowledgement(
    hiring_goal_id: UUID, payload: acknowledgements.AcknowledgementIn, db: DbDep, repo: RepoDep, principal: VerifiedPrincipalDep
) -> dict[str, Any]:
    """Saving is the recorded approval of these exact words (D37)."""
    goal, pj = await _ack_job(db, repo, hiring_goal_id)
    if pj is None:
        raise DomainError("no_job_page", "Create the job page first.", 409)
    acknowledgements.save(pj, payload, user_id=principal.user_id)
    await db.flush()
    return await acknowledgements.describe(
        db, pj, role_title=pj.public_title, sender=principal.name or principal.email, organization_id=goal.organization_id,
        company=clients.client_words(goal))


class EditCriteriaIn(BaseModel):
    criteria: list[CriterionIn] = Field(min_length=1, max_length=40)
    # AI §6: required when a criterion mentions a protected characteristic.
    acknowledge_fairness_flags: bool = False


@router.put("/{hiring_goal_id}/criteria")
async def put_criteria(
    hiring_goal_id: UUID, payload: EditCriteriaIn, db: DbDep, repo: RepoDep, principal: PrincipalDep
) -> HiringGoalOut:
    """Change what a live role looks for (B-03). Nobody is read again until the
    recruiter asks; decisions already made are untouched."""
    goal = await edit_criteria(
        db, repo, hiring_goal_id=hiring_goal_id, criteria=payload.criteria, user_id=principal.user_id,
        acknowledge_fairness_flags=payload.acknowledge_fairness_flags)
    return await _goal_out(repo, goal)


@router.post("/{hiring_goal_id}/copy", status_code=201)
async def copy_goal(hiring_goal_id: UUID, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> HiringGoalOut:
    return await _goal_out(repo, await copy_role(db, repo, hiring_goal_id=hiring_goal_id, user_id=principal.user_id))


@router.get("/{hiring_goal_id}/close-check")
async def get_close_check(hiring_goal_id: UUID, repo: RepoDep) -> dict[str, Any]:
    return await close_check(repo, hiring_goal_id)


class OwnerIn(BaseModel):
    user_id: UUID | None


@router.put("/{hiring_goal_id}/owner")
async def put_owner(hiring_goal_id: UUID, payload: OwnerIn, db: DbDep, repo: RepoDep) -> HiringGoalOut:
    from recruiter_ai.domain.models.user import Membership

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    if payload.user_id is not None and (await db.execute(select(Membership).where(
            Membership.user_id == payload.user_id, Membership.organization_id == repo.organization_id))).first() is None:
        raise DomainError("not_a_member", "Choose someone in your workspace.", 422)
    goal.owner_user_id = payload.user_id
    await db.flush()
    return await _goal_out(repo, goal)


class ClientIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    named: bool = False

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        v = clients.clean_name(v)
        if v and len(v) > clients.MAX_NAME:
            raise ValueError(f"Keep the client's name under {clients.MAX_NAME} characters.")
        return v


@router.put("/{hiring_goal_id}/client")
async def put_client(hiring_goal_id: UUID, payload: ClientIn, db: DbDep, repo: RepoDep, principal: PrincipalDep) -> HiringGoalOut:
    """Who the role is for. The job page and new drafts use it at once, and a client who
    isn't named is taken out of the job description too; emails already drafted or
    approved keep the words the recruiter saw."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    goal.client_name, goal.client_named = payload.name, bool(payload.name and payload.named)
    pj = await repo.get_public_job_for_goal(hiring_goal_id)
    if pj is not None and pj.status != "closed":
        pj.public_title = goal.title = clients.private_title(pj.public_title, goal)
        pj.public_description = clients.private(pj.public_description, goal)
    await db.flush()
    return await _goal_out(repo, goal)


class CloseIn(BaseModel):
    outcome: Outcome
    reason: str = Field(default="", max_length=2000)
    acknowledge_loose_ends: bool = False
    # Draft an email to everyone nobody decided on. Drafts only: each is approved before it is sent.
    draft_role_closed_emails: bool = False


@router.post("/{hiring_goal_id}/close")
async def close_goal(
    hiring_goal_id: UUID, payload: CloseIn, db: DbDep, repo: RepoDep, principal: PrincipalDep
) -> HiringGoalOut:
    """Close the role and its job page, with how it ended. Nothing is deleted,
    nobody is decided on, and nobody is contacted."""
    goal = await close_role(
        db, repo, hiring_goal_id=hiring_goal_id, outcome=payload.outcome, reason=payload.reason,
        acknowledge_loose_ends=payload.acknowledge_loose_ends, user_id=principal.user_id,
        user_label=principal.email)
    from recruiter_ai.http.routes.journey import draft_role_closed_emails, prepare_rejections_after_close

    await prepare_rejections_after_close(db, repo, goal, principal)
    if payload.draft_role_closed_emails:
        await draft_role_closed_emails(db, repo, goal, principal)
    return await _goal_out(repo, goal)
