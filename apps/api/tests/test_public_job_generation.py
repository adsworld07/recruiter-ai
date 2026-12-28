import pytest
from uuid import uuid4
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.intelligence.generate_job import generate_public_job
from recruiter_ai.llm.schemas import PublicJobDraftResult

class DummyLLM:
    async def complete_structured(self, task, response_model, messages):
        class DummyResult:
            output = PublicJobDraftResult(
                title="Senior Backend Engineer",
                about_role="We are looking for a backend engineer.",
                responsibilities=["Build APIs", "Scale infra"],
                qualifications=["5+ years Python"],
                skills=["Python", "AWS"],
                nice_to_have=["Fintech experience"]
            )
        return DummyResult()

@pytest.mark.asyncio
async def test_generate_public_job_logic():
    goal = HiringGoal(
        id=uuid4(),
        organization_id=uuid4(),
        title="I need a senior backend engineer for our fintech product",
        description_raw="I need a senior backend engineer for our fintech product. They'll own payment gateway services...",
        status="active",
        target_hires=1,
        intent_version=1,
        requirements_version=1,
        policy_version=1,
    )
    role = Role(
        id=uuid4(),
        hiring_goal_id=goal.id,
        function_label="Software Engineering",
        function_confidence="known",
        seniority="Senior",
        summary="Backend engineer",
    )
    reqs = [
        Requirement(
            id=uuid4(),
            stable_id=uuid4(),
            organization_id=goal.organization_id,
            hiring_goal_id=goal.id,
            version=1,
            name="Production Backend Ownership",
            description="Must own backend services",
            importance="must_have",
            type="skill",
            evidence_needed=None,
            function_hint=None,
            source="recruiter_confirmation",
            confirmation_state="confirmed"
        )
    ]
    llm = DummyLLM()
    
    res = await generate_public_job(goal, role, reqs, llm)
    
    assert res.title == "Senior Backend Engineer"
    assert res.about_role != goal.description_raw
    assert "Build APIs" in res.responsibilities
    assert "5+ years Python" in res.qualifications
    assert "Python" in res.skills
    assert "Fintech experience" in res.nice_to_have
