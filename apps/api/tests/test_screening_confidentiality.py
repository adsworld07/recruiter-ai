"""Regression tests for TWYN-AUD-02: Candidate-facing screening prompt confidentiality.

Validates:
1. Public screening route (/s/{token}) returns candidate-safe welcome message.
2. Internal evaluator objectives (session_obj.purpose) are NEVER leaked into the public response.
3. Candidate-safe response schema strictly adheres to public contracts.
4. Internal session purpose is preserved in database for investigation agent and internal workflows.
5. Error and fallback responses do not reveal internal prompts or raw traces.
"""

from uuid import uuid4
import pytest

from recruiter_ai.communication.screening_links import hash_screening_token
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.models.investigation import (
    Investigation,
    InvestigationCommunication,
    ScreeningSession,
    ScreeningQuestion,
)
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.twin_run import TwinRun
from recruiter_ai.domain.enums import (
    InvestigationStatus,
    ScreeningSessionStatus,
    CommunicationStatus,
)


@pytest.mark.asyncio
async def test_screening_public_endpoint_protects_internal_evaluator_purpose(
    client: AsyncClient, session: AsyncSession, auth_headers: dict[str, str]
):
    """Scenario D: Verify that internal evaluator objectives never leak to candidate-facing API."""
    test_token = f"test-token-{uuid4().hex[:12]}"
    internal_purpose = (
        "CONFIDENTIAL RECRUITER DIRECTIVE: Assess candidate's end-to-end production ownership of "
        "backend services and determine their practical exposure to fintech or payment gateway systems. "
        "Do NOT shortlist candidates without direct Kubernetes troubleshooting experience."
    )

    # Create legitimate goal through authenticated endpoint
    resp = await client.post(
        "/v1/hiring-goals",
        headers=auth_headers,
        json={"title": "Senior Performance Marketing Manager", "description_raw": "Drive marketing campaigns", "target_hires": 1},
    )
    assert resp.status_code == 201
    goal_id = resp.json()["id"]

    goal = await session.get(HiringGoal, goal_id)
    assert goal is not None
    org_id = goal.organization_id

    cand = Candidate(
        id=uuid4(),
        organization_id=org_id,
        name="Aarav Candidate",
        email="aarav.confidentiality.test@example.com",
        source="manual",
    )
    session.add(cand)
    await session.flush()

    app_obj = CandidateApplication(
        id=uuid4(),
        organization_id=org_id,
        candidate_id=cand.id,
        hiring_goal_id=goal.id,
        stage="investigating",
        source="test",
    )
    session.add(app_obj)

    run = TwinRun(
        id=uuid4(),
        organization_id=org_id,
        application_id=app_obj.id,
        status="running",
        runtime_version="v1",
        model_config_version="v1",
        prompt_version="v1",
        context_snapshot={},
        steps=[],
    )
    session.add(run)

    inv = Investigation(
        id=uuid4(),
        organization_id=org_id,
        application_id=app_obj.id,
        hiring_goal_id=goal.id,
        twin_run_id=run.id,
        method="screening",
        status=InvestigationStatus.WAITING.value,
        reason="Clarify ad spend ownership",
    )
    session.add(inv)
    await session.flush()

    screening_session = ScreeningSession(
        id=uuid4(),
        organization_id=org_id,
        hiring_goal_id=goal.id,
        application_id=app_obj.id,
        investigation_id=inv.id,
        twin_run_id=run.id,
        purpose=internal_purpose,  # Internal directive stored in database
        status=ScreeningSessionStatus.WAITING.value,
    )
    session.add(screening_session)
    await session.flush()

    question = ScreeningQuestion(
        id=uuid4(),
        screening_session_id=screening_session.id,
        organization_id=org_id,
        application_id=app_obj.id,
        question_index=0,
        question_text="Could you describe the largest paid acquisition campaign you managed and the monthly budget?",
        reason="Verify ad budget scale",
    )
    session.add(question)

    comm = InvestigationCommunication(
        id=uuid4(),
        investigation_id=inv.id,
        idempotency_key=f"comm-idem-{test_token}",
        secure_token_hash=hash_screening_token(test_token),
        status=CommunicationStatus.SENT.value,
    )
    session.add(comm)

    await session.commit()
    session_id = screening_session.id

    # Call candidate-facing public API (unauthenticated candidate link)
    response = await client.get(f"/v1/s/{test_token}")
    assert response.status_code == 200
    data = response.json()

    # 1. Candidate sees safe, professional greeting
    assert "welcome_message" in data
    assert "Thank you for taking the time to share more about your experience" in data["welcome_message"]
    assert "Senior Performance Marketing Manager" in data["welcome_message"]
    assert "questions below" not in data["welcome_message"]  # there is one (D16); the page asks for it while it is open
    assert data["candidate_name"] == "Aarav"
    assert data["role_title"] == "Senior Performance Marketing Manager"

    # 2. Candidate sees legitimate question
    assert data["current_question"] == (
        "Could you describe the largest paid acquisition campaign you managed and the monthly budget?"
    )

    # 3. CRITICAL: The internal evaluation directive must NEVER appear anywhere in the response!
    response_str = str(data)
    assert internal_purpose not in response_str
    assert "CONFIDENTIAL RECRUITER DIRECTIVE" not in response_str
    assert "Do NOT shortlist candidates without direct Kubernetes" not in response_str

    # 4. Context field is also safe (backwards compatibility for older UI bundles)
    assert data["context"] == data["welcome_message"]
    assert internal_purpose not in data["context"]

    # 5. Verify the internal purpose remains intact in the database for the InvestigationAgent
    async with session.begin():
        session_db = await session.get(ScreeningSession, session_id)
        assert session_db is not None
        assert session_db.purpose == internal_purpose


@pytest.mark.asyncio
async def test_screening_public_endpoint_error_states_do_not_leak_internals(client: AsyncClient):
    """Verify 404 and invalid token requests return clean, safe error messages without internal leaks."""
    res_404 = await client.get("/v1/s/invalid-non-existent-token-12345")
    assert res_404.status_code == 404
    body = res_404.text
    assert "CONFIDENTIAL" not in body
    assert "exception" not in body.lower()
    assert "Traceback" not in body
