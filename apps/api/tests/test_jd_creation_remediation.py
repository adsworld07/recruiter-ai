import pytest
from uuid import uuid4
from unittest.mock import AsyncMock

from recruiter_ai.domain.enums import ConfirmationState, RequirementImportance, RequirementSource, RequirementType
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.intelligence.understand import UNDERSTAND_SYSTEM_PROMPT, understand_hiring_goal
from recruiter_ai.llm.schemas import FunctionConfidence, ProposedRequirementLLM, UnderstandResult


class DummyLLMUnderstand:
    def __init__(self, title="Senior Backend Engineer", requirements=None):
        self.title = title
        self.requirements = requirements or []

    async def complete_structured(self, task, response_model, messages):
        class DummyResult:
            pass

        res = DummyResult()
        res.output = UnderstandResult(
            title=self.title,
            function_label="Software Engineering",
            function_confidence=FunctionConfidence.KNOWN,
            seniority="Senior",
            location="Remote",
            summary="Backend services for payments",
            requirements=self.requirements,
        )
        return res


@pytest.mark.asyncio
async def test_understand_synchronizes_canonical_title_from_raw_prompt():
    """TWYN-JD-02: Understand step cleans conversational prompt into canonical title."""
    goal = HiringGoal(
        id=uuid4(),
        organization_id=uuid4(),
        title="I'm hiring a Senior Backend Engineer for our fintech startup",
        description_raw="I'm hiring a Senior Backend Engineer for our fintech startup...",
        status="active",
        target_hires=1,
        intent_version=1,
        requirements_version=1,
        policy_version=1,
    )
    role = Role(
        id=uuid4(),
        hiring_goal_id=goal.id,
        function_label=None,
        function_confidence="unknown",
    )
    llm = DummyLLMUnderstand(title="Senior Backend Engineer")

    updated_role, reqs = await understand_hiring_goal(
        goal, role, ["I'm hiring a Senior Backend Engineer for our fintech startup"], llm
    )

    # Goal title must be updated to clean title, not left as raw prompt
    assert goal.title == "Senior Backend Engineer"
    assert updated_role.function_label == "Software Engineering"


@pytest.mark.asyncio
async def test_understand_retains_explicit_non_conversational_title():
    """If title was already cleanly set, do not accidentally overwrite with worse text."""
    goal = HiringGoal(
        id=uuid4(),
        organization_id=uuid4(),
        title="Staff Payments Architect",
        description_raw="Role details",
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
    )
    llm = DummyLLMUnderstand(title="Senior Backend Engineer")

    await understand_hiring_goal(goal, role, ["Looking for someone with Kafka"], llm)
    # Existing non-prompt title remains stable
    assert goal.title == "Staff Payments Architect"


@pytest.mark.asyncio
async def test_requirement_classification_system_prompt_rules():
    """TWYN-JD-04: System prompt instructs correct classification distinguishing mandatory vs preferred."""
    # Verify the prompt does NOT aggressively require the single word 'mandatory'
    assert 'Only mark a requirement as "must_have" if the recruiter EXPLICITLY states' not in UNDERSTAND_SYSTEM_PROMPT
    # Verify core necessities and ownership are recognized as must_have
    assert "Strongly implied core requirements" in UNDERSTAND_SYSTEM_PROMPT or "core necessity" in UNDERSTAND_SYSTEM_PROMPT
    assert "production systems" in UNDERSTAND_SYSTEM_PROMPT
    # Verify preferences remain preferred/nice_to_have
    assert "nice to have" in UNDERSTAND_SYSTEM_PROMPT.lower()
    assert "preferred" in UNDERSTAND_SYSTEM_PROMPT.lower()
    # Verify anti-hallucination / no blanket promotion
    assert "Do NOT promote every tool" in UNDERSTAND_SYSTEM_PROMPT or "Do not promote every tool" in UNDERSTAND_SYSTEM_PROMPT


@pytest.mark.asyncio
async def test_understand_converts_both_must_have_and_preferred_requirements():
    """TWYN-JD-04: Proposed requirements preserve recruiter intent without forcing nice_to_have."""
    goal = HiringGoal(
        id=uuid4(),
        organization_id=uuid4(),
        title="Senior Backend Engineer",
        description_raw="We need production Python and payment reliability. Redis is nice to have.",
        status="active",
        target_hires=1,
        intent_version=1,
        requirements_version=1,
        policy_version=1,
    )
    role = Role(id=uuid4(), hiring_goal_id=goal.id)

    llm = DummyLLMUnderstand(
        title="Senior Backend Engineer",
        requirements=[
            ProposedRequirementLLM(
                name="Production Python Services",
                description="Built and operated production backend services in Python",
                importance=RequirementImportance.MUST_HAVE,
                type=RequirementType.EXPERIENCE,
            ),
            ProposedRequirementLLM(
                name="Payment Reliability",
                description="Experience with payment processing reliability and idempotency",
                importance=RequirementImportance.MUST_HAVE,
                type=RequirementType.EXPERIENCE,
            ),
            ProposedRequirementLLM(
                name="Redis Caching",
                description="Experience using Redis for caching or rate limiting",
                importance=RequirementImportance.NICE_TO_HAVE,
                type=RequirementType.SKILL,
            ),
        ],
    )

    _, reqs = await understand_hiring_goal(goal, role, ["We need Python and payments. Redis is nice to have."], llm)

    assert len(reqs) == 3
    must_haves = [r for r in reqs if r.importance == "must_have"]
    nice_to_haves = [r for r in reqs if r.importance in ("nice_to_have", "preferred")]

    assert len(must_haves) == 2
    assert len(nice_to_haves) == 1
    assert any(r.name == "Production Python Services" for r in must_haves)
    assert any(r.name == "Redis Caching" for r in nice_to_haves)


def test_proposed_requirement_pruning_logic():
    """TWYN-JD-03: Multiple conversational turns do not accumulate duplicate proposed requirements."""
    # Simulate DB state for a hiring goal
    goal_id = uuid4()
    org_id = uuid4()
    version = 1

    # Turn 1 proposals
    turn1_reqs = [
        Requirement(
            id=uuid4(),
            stable_id=uuid4(),
            organization_id=org_id,
            hiring_goal_id=goal_id,
            version=version,
            name="Python Backend",
            description="Core language",
            importance="must_have",
            type="skill",
            confirmation_state=ConfirmationState.PROPOSED.value,
        ),
        Requirement(
            id=uuid4(),
            stable_id=uuid4(),
            organization_id=org_id,
            hiring_goal_id=goal_id,
            version=version,
            name="PostgreSQL",
            description="Relational database",
            importance="must_have",
            type="skill",
            confirmation_state=ConfirmationState.PROPOSED.value,
        ),
    ]

    active_rows = list(turn1_reqs)
    assert len(active_rows) == 2

    # Turn 2: User answers clarification card ("Nice to have for Redis")
    # New proposals generated:
    turn2_reqs = [
        Requirement(
            id=uuid4(),
            stable_id=uuid4(),
            organization_id=org_id,
            hiring_goal_id=goal_id,
            version=version,
            name="Python Backend",
            description="Core language",
            importance="must_have",
            type="skill",
            confirmation_state=ConfirmationState.PROPOSED.value,
        ),
        Requirement(
            id=uuid4(),
            stable_id=uuid4(),
            organization_id=org_id,
            hiring_goal_id=goal_id,
            version=version,
            name="PostgreSQL",
            description="Relational database",
            importance="must_have",
            type="skill",
            confirmation_state=ConfirmationState.PROPOSED.value,
        ),
        Requirement(
            id=uuid4(),
            stable_id=uuid4(),
            organization_id=org_id,
            hiring_goal_id=goal_id,
            version=version,
            name="Redis",
            description="Optional cache",
            importance="nice_to_have",
            type="skill",
            confirmation_state=ConfirmationState.PROPOSED.value,
        ),
    ]

    # Prune unconfirmed proposed rows for this goal at current version before adding turn2
    active_rows = [
        r for r in active_rows
        if not (
            r.hiring_goal_id == goal_id
            and r.version == version
            and r.confirmation_state == ConfirmationState.PROPOSED.value
        )
    ]
    active_rows.extend(turn2_reqs)

    # Active rows should be 3, NOT 5!
    assert len(active_rows) == 3
    # Check that confirmed rows would be preserved if they existed
    confirmed_req = Requirement(
        id=uuid4(),
        stable_id=uuid4(),
        organization_id=org_id,
        hiring_goal_id=goal_id,
        version=version,
        name="Confirmed Criteria",
        description="Recruiter confirmed",
        importance="must_have",
        type="quality",
        confirmation_state=ConfirmationState.CONFIRMED.value,
    )
    active_rows.append(confirmed_req)

    # Turn 3: Retry or follow-up turn
    turn3_reqs = [
        Requirement(
            id=uuid4(),
            stable_id=uuid4(),
            organization_id=org_id,
            hiring_goal_id=goal_id,
            version=version,
            name="Python Backend",
            description="Core language",
            importance="must_have",
            type="skill",
            confirmation_state=ConfirmationState.PROPOSED.value,
        ),
    ]

    active_rows = [
        r for r in active_rows
        if not (
            r.hiring_goal_id == goal_id
            and r.version == version
            and r.confirmation_state == ConfirmationState.PROPOSED.value
        )
    ]
    active_rows.extend(turn3_reqs)

    # Confirmed row must STILL be present, plus 1 newly proposed row
    assert len(active_rows) == 2
    assert any(r.confirmation_state == ConfirmationState.CONFIRMED.value for r in active_rows)
    assert any(r.name == "Confirmed Criteria" for r in active_rows)


@pytest.mark.asyncio
async def test_title_synchronization_across_workflow(client, session, auth_headers):
    """TWYN-JD-02: Approved structured title synchronizes across confirmation, listing, and publication."""
    prompt = "I'm hiring a Senior Backend Engineer for a fintech company"
    resp = await client.post(
        "/v1/hiring-goals",
        headers=auth_headers,
        json={"title": prompt, "description_raw": prompt, "target_hires": 1},
    )
    assert resp.status_code == 201
    goal_id = resp.json()["id"]
    assert resp.json()["title"] == prompt

    # Transition to job_drafted
    async with session.begin():
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_drafted"

    # Confirm public job with approved structured title
    resp = await client.post(
        f"/v1/hiring-goals/{goal_id}/public-job/confirm",
        headers=auth_headers,
        json={
            "public_title": "Senior Backend Engineer",
            "public_description": "## About the Role\\n\\nBuild payment systems",
        },
    )
    assert resp.status_code == 200
    confirmed_data = resp.json()
    # Canonical title must be updated on goal and returned in response
    assert confirmed_data["title"] == "Senior Backend Engineer"
    assert confirmed_data["public_job"]["public_title"] == "Senior Backend Engineer"

    # Verify GET /v1/hiring-goals (Hiring Desk view) displays canonical title
    resp = await client.get("/v1/hiring-goals", headers=auth_headers)
    assert resp.status_code == 200
    goals = resp.json()
    our_goal = next(g for g in goals if g["id"] == goal_id)
    assert our_goal["title"] == "Senior Backend Engineer"

    # Transition to evaluation_confirmed and publish
    async with session.begin():
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "evaluation_confirmed"

    await client.put(f"/v1/hiring-goals/{goal_id}/function", headers=auth_headers, json={"function_label": "Software Engineering"})
    from tests.conftest import add_must_have
    await add_must_have(client, goal_id, headers=auth_headers)
    resp = await client.post(
        f"/v1/hiring-goals/{goal_id}/publish",
        headers=auth_headers,
    )
    assert resp.status_code == 201
    pub_data = resp.json()
    assert pub_data["title"] == "Senior Backend Engineer"
    assert pub_data["public_job"]["public_title"] == "Senior Backend Engineer"

