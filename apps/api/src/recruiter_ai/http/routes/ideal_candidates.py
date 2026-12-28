import logging
from uuid import UUID, uuid4
from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from recruiter_ai.domain.enums import RequirementImportance
from recruiter_ai.domain.repositories import DomainError, NotFoundError, ConflictError
from recruiter_ai.http.deps import DbDep, LlmDep, PrincipalDep, RepoDep
from recruiter_ai.domain.models.ideal_candidates import IdealCandidate, CandidateCharacteristic
from recruiter_ai.domain.models.hiring import EvaluationMethod
from recruiter_ai.domain.evaluation_compiler import EvaluationCompiler
from recruiter_ai.intelligence.generate_job import generate_evaluation_method

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/hiring-goals/{hiring_goal_id}/ideal-candidate", tags=["ideal-candidate"])

class CharacteristicOut(BaseModel):
    id: UUID
    stable_id: UUID
    name: str
    description: str
    importance: str
    why_it_matters: str | None = None
    source: str

class IdealCandidateOut(BaseModel):
    id: UUID
    version: int
    status: str
    narrative: str | None = None
    characteristics: list[CharacteristicOut]

class CreateCharacteristicInput(BaseModel):
    name: str = Field(min_length=1)
    description: str = Field(default="")
    importance: RequirementImportance = Field(default=RequirementImportance.NICE_TO_HAVE)
    why_it_matters: str | None = None

class EditCharacteristicInput(BaseModel):
    name: str | None = None
    description: str | None = None
    importance: RequirementImportance | None = None

@router.get("", response_model=IdealCandidateOut)
async def get_ideal_candidate(hiring_goal_id: UUID, repo: RepoDep):
    candidate = await repo.get_ideal_candidate(hiring_goal_id)
    if not candidate:
        raise NotFoundError("Ideal Candidate not found")
        
    chars = await repo.list_candidate_characteristics(candidate.id)
    
    return IdealCandidateOut(
        id=candidate.id,
        version=candidate.version,
        status=candidate.status,
        narrative=candidate.narrative,
        characteristics=[
            CharacteristicOut(
                id=c.id,
                stable_id=c.stable_id,
                name=c.name,
                description=c.description,
                importance=c.importance,
                why_it_matters=c.why_it_matters,
                source=c.source
            ) for c in chars
        ]
    )

@router.post("/draft", response_model=IdealCandidateOut)
async def generate_draft(
    hiring_goal_id: UUID,
    repo: RepoDep,
    db: DbDep,
    llm: LlmDep,
    principal: PrincipalDep
):
    from recruiter_ai.domain.hiring import transition_status

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise NotFoundError("Goal not found")

    if goal.status == "job_confirmed":
        transition_status(goal, "evaluation_generating")
        await db.flush()

    try:
        messages = await repo.list_hiring_goal_messages(hiring_goal_id)
        chat_history = [f"{m.role.upper()}: {m.content}" for m in messages if m.role in ["user", "assistant"]]
        
        from recruiter_ai.intelligence.generate_job import synthesize_ideal_candidate
        from recruiter_ai.intelligence.recruiter_words import recruiter_words, with_insisted_place
        from recruiter_ai.intelligence.understand import keep_apart

        pj = await repo.get_public_job_for_goal(hiring_goal_id)
        pj_text = pj.public_description if pj else ""
        from recruiter_ai.llm.retry import with_transient_retry

        draft_result = await with_transient_retry(lambda: synthesize_ideal_candidate(goal, pj_text, messages, llm))
        understood = await repo.current_requirements(goal)
        said = {r.name: r.description for r in understood if r.type == "skill"}
        draft_result.characteristics = with_insisted_place(
            keep_apart(draft_result.characteristics, said), recruiter_words(goal.description_raw, messages), understood)
        
        candidate = await repo.get_ideal_candidate(hiring_goal_id)
        if not candidate or candidate.status == "confirmed":
            version = candidate.version + 1 if candidate else 1
            candidate = IdealCandidate(
                hiring_goal_id=hiring_goal_id,
                organization_id=principal.organization_id,
                version=version,
                narrative=draft_result.narrative,
                status="draft"
            )
            db.add(candidate)
            await db.flush()
            
            for c in draft_result.characteristics:
                db.add(CandidateCharacteristic(
                    stable_id=uuid4(),
                    organization_id=principal.organization_id,
                    ideal_candidate_id=candidate.id,
                    name=c.name,
                    description=c.description,
                    importance=c.importance,
                    why_it_matters=c.why_it_matters,
                    source=c.source
                ))
            await db.flush()
        else:
            # Refresh draft without duplicating candidate record or changing version
            candidate.narrative = draft_result.narrative
            old_chars = await repo.list_candidate_characteristics(candidate.id)
            for old_c in old_chars:
                await db.delete(old_c)
            await db.flush()
            
            for c in draft_result.characteristics:
                db.add(CandidateCharacteristic(
                    stable_id=uuid4(),
                    organization_id=principal.organization_id,
                    ideal_candidate_id=candidate.id,
                    name=c.name,
                    description=c.description,
                    importance=c.importance,
                    why_it_matters=c.why_it_matters,
                    source=c.source
                ))
            await db.flush()

        if goal.status in ["evaluation_generating", "job_confirmed"]:
            transition_status(goal, "evaluation_drafted")
            await db.flush()
    except Exception as e:
        if goal.status == "evaluation_generating":
            transition_status(goal, "job_confirmed")
            await db.flush()
        raise e
        
    return await get_ideal_candidate(hiring_goal_id, repo)

@router.post("/characteristics", response_model=CharacteristicOut, status_code=201)
async def create_characteristic(
    hiring_goal_id: UUID,
    payload: CreateCharacteristicInput,
    repo: RepoDep,
    db: DbDep,
    principal: PrincipalDep,
):
    candidate = await repo.get_ideal_candidate(hiring_goal_id)
    if not candidate:
        raise NotFoundError("Ideal Candidate not found")
        
    if candidate.status == "confirmed":
        raise ConflictError("Cannot edit a confirmed Ideal Candidate")
        
    char = CandidateCharacteristic(
        stable_id=uuid4(),
        organization_id=principal.organization_id,
        ideal_candidate_id=candidate.id,
        name=payload.name,
        description=payload.description,
        importance=payload.importance.value if isinstance(payload.importance, RequirementImportance) else payload.importance,
        why_it_matters=payload.why_it_matters,
        source="explicit",
    )
    db.add(char)
    await db.flush()
    
    return CharacteristicOut(
        id=char.id,
        stable_id=char.stable_id,
        name=char.name,
        description=char.description,
        importance=char.importance,
        why_it_matters=char.why_it_matters,
        source=char.source,
    )

@router.delete("/characteristics/{stable_id}")
async def delete_characteristic(
    hiring_goal_id: UUID,
    stable_id: UUID,
    repo: RepoDep,
    db: DbDep,
):
    candidate = await repo.get_ideal_candidate(hiring_goal_id)
    if not candidate:
        raise NotFoundError("Ideal Candidate not found")
        
    if candidate.status == "confirmed":
        raise ConflictError("Cannot edit a confirmed Ideal Candidate")
        
    chars = await repo.list_candidate_characteristics(candidate.id)
    target = next((c for c in chars if c.stable_id == stable_id), None)
    if not target:
        raise NotFoundError("Characteristic not found")
        
    await db.delete(target)
    await db.flush()
    return {"status": "ok"}

@router.patch("/characteristics/{stable_id}", response_model=CharacteristicOut)
async def patch_characteristic(
    hiring_goal_id: UUID,
    stable_id: UUID,
    payload: EditCharacteristicInput,
    repo: RepoDep,
    db: DbDep
):
    candidate = await repo.get_ideal_candidate(hiring_goal_id)
    if not candidate:
        raise NotFoundError("Ideal Candidate not found")
        
    if candidate.status == "confirmed":
        raise ConflictError("Cannot edit a confirmed Ideal Candidate")
        
    chars = await repo.list_candidate_characteristics(candidate.id)
    target = next((c for c in chars if c.stable_id == stable_id), None)
    if not target:
        raise NotFoundError("Characteristic not found")
        
    if payload.name is not None:
        target.name = payload.name
    if payload.description is not None:
        target.description = payload.description
    if payload.importance is not None:
        target.importance = payload.importance.value if isinstance(payload.importance, RequirementImportance) else payload.importance
        
    await db.flush()
    
    return CharacteristicOut(
        id=target.id,
        stable_id=target.stable_id,
        name=target.name,
        description=target.description,
        importance=target.importance,
        why_it_matters=target.why_it_matters,
        source=target.source
    )

class ConfirmIdealCandidateIn(BaseModel):
    # AI §6: required when a criterion mentions a protected characteristic.
    acknowledge_fairness_flags: bool = False


@router.post("/confirm")
async def confirm_ideal_candidate(
    hiring_goal_id: UUID,
    repo: RepoDep,
    db: DbDep,
    principal: PrincipalDep,
    payload: ConfirmIdealCandidateIn | None = None,
):
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise NotFoundError("Goal not found")
        
    candidate = await repo.get_ideal_candidate(hiring_goal_id)
    if not candidate:
        raise NotFoundError("Ideal Candidate not found")
        
    # Checked before anything changes, so a refusal leaves the profile editable.
    lint_chars = await repo.list_candidate_characteristics(candidate.id)
    # AI §6: criteria that encode a protected characteristic need the
    # recruiter's explicit acknowledgement before they become requirements.
    from recruiter_ai.intelligence.fairness import lint_requirement

    flagged = [
        (c.name, f) for c in lint_chars for f in lint_requirement(f"{c.name}. {c.description or ''}")
    ]
    if flagged and not (payload and payload.acknowledge_fairness_flags):
        details = "; ".join(f"\"{name}\" mentions {f.characteristic} (\"{f.matched}\"): {f.suggestion}" for name, f in flagged)
        raise DomainError(
            "fairness_review_required",
            f"Some criteria mention protected characteristics. {details} "
            "Edit them, or confirm they are genuinely required for the job.",
            409,
        )
    if flagged:
        logger.info(
            "fairness_flags_acknowledged organization=%s hiring_goal=%s user=%s characteristics=%s",
            principal.organization_id, hiring_goal_id, principal.user_id,
            sorted({f.characteristic for _, f in flagged}),
        )

    if candidate.status == "confirmed":
        # Check if evaluation method already compiled for this candidate version (idempotent retry)
        result = await db.execute(
            select(EvaluationMethod).where(
                EvaluationMethod.hiring_goal_id == hiring_goal_id,
                EvaluationMethod.compiled_from_ideal_candidate_id == candidate.id,
                EvaluationMethod.compiled_from_ideal_candidate_version == candidate.version,
            )
        )
        existing_em = result.scalar_one_or_none()
        if existing_em:
            return {"status": "ok"}
    else:
        candidate.status = "confirmed"
    
    chars = await repo.list_candidate_characteristics(candidate.id)

    # Run the compiler
    eval_method, requirements = EvaluationCompiler.compile(
        ideal_candidate=candidate,
        characteristics=chars,
        organization_id=principal.organization_id,
        new_version=goal.requirements_version + 1
    )
    
    goal.requirements_version += 1
    
    db.add(eval_method)
    for req in requirements:
        db.add(req)
        
    from recruiter_ai.domain.hiring import transition_status
    transition_status(goal, "evaluation_confirmed")
        
    await db.flush()
    return {"status": "ok"}
