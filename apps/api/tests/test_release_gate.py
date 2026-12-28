from uuid import uuid4
import pytest
from httpx import AsyncClient

from recruiter_ai.domain.candidates import CreateCandidateInput, create_candidate_application
from recruiter_ai.domain.enums import (
    CandidateFunctionMatch,
    EligibilityStatus,
    EvidenceState,
    HiringGoalStatus,
    RequirementImportance,
)
from recruiter_ai.domain.models.evidence import CandidateEvidence, RequirementJudgment
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
from recruiter_ai.domain.models.twin_run import TwinRun
from recruiter_ai.domain.models.investigation import (
    Investigation,
    ScreeningQuestion,
    ScreeningResponse,
    ScreeningSession,
)
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.intelligence.eligibility import determine_eligibility
from tests.conftest import register_user


@pytest.mark.asyncio
async def test_characteristic_creation_explicit_source(client: AsyncClient, session_factory):
    await register_user(client, email="recruiter_test@example.com", organization_name="Recruiter Corp")

    # Create hiring goal
    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Staff Backend Engineer", "description_raw": "Seeking staff engineer"},
    )
    assert res.status_code == 201
    goal_id = res.json()["id"]

    # Transition goal to job_confirmed directly in DB to test ideal candidate flow
    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    # Draft ideal candidate
    draft_res = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")
    assert draft_res.status_code == 200

    # Add characteristic with explicit source (verifies TASK-1.1 fix)
    char_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics",
        json={
            "name": "Distributed Systems Mentorship",
            "description": "Mentors junior engineers on distributed systems",
            "importance": "preferred",
            "why_it_matters": "High-leverage engineering culture",
        },
    )
    assert char_res.status_code == 201
    data = char_res.json()
    assert data["name"] == "Distributed Systems Mentorship"
    assert data["source"] == "explicit"


@pytest.mark.asyncio
async def test_investigation_report_endpoint_and_tenancy(client: AsyncClient, session_factory):
    # Org 1 Recruiter
    await register_user(client, email="org1_recruiter@example.com", organization_name="Org 1")

    # Org 1 creates goal
    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Security Lead", "description_raw": "Lead security engineering"},
    )
    goal_id = res.json()["id"]

    # Set published in DB so candidates can be added
    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "published"
        await session.commit()

    # Org 1 adds candidate application
    app_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": "Alex Mercer", "email": "alex@example.com"},
    )
    app_id = app_res.json()["application_id"]

    # Seed investigation session and verified evidence for app
    async with session_factory() as session:
        inv_id = uuid4()
        session_id = uuid4()
        q_id = uuid4()

        # Find org_id from goal
        goal = await session.get(HiringGoal, goal_id)
        org_id = goal.organization_id

        # Create TwinRun for foreign key
        twin_run = TwinRun(
            id=uuid4(),
            organization_id=org_id,
            hiring_goal_id=goal_id,
            application_id=app_id,
            status="completed",
            runtime_version="twin-runtime-v1",
            model_config_version="v1",
            prompt_version="v1",
            context_snapshot={},
            steps=[],
        )
        session.add(twin_run)
        await session.flush()

        inv = Investigation(
            id=inv_id,
            organization_id=org_id,
            hiring_goal_id=goal_id,
            application_id=app_id,
            twin_run_id=twin_run.id,
            target_type="requirement",
            reason="Clarify incident handling",
            question="Can you describe leading an incident?",
            method="screening",
            status="completed",
        )
        session.add(inv)
        await session.flush()

        sc_session = ScreeningSession(
            id=session_id,
            organization_id=org_id,
            hiring_goal_id=goal_id,
            application_id=app_id,
            investigation_id=inv.id,
            twin_run_id=twin_run.id,
            status="complete",
            purpose="Clarify incident handling under pressure",
        )
        session.add(sc_session)
        await session.flush()

        q = ScreeningQuestion(
            id=q_id,
            screening_session_id=session_id,
            organization_id=org_id,
            application_id=app_id,
            question_index=0,
            question_text="Can you describe leading an incident?",
            reason="Need evidence of incident triage",
        )
        session.add(q)

        resp = ScreeningResponse(
            id=uuid4(),
            screening_question_id=q_id,
            screening_session_id=session_id,
            organization_id=org_id,
            application_id=app_id,
            response_text="I was incident commander for a major outage and resolved it in 20 minutes.",
        )
        session.add(resp)

        ev = CandidateEvidence(
            id=uuid4(),
            organization_id=org_id,
            application_id=app_id,
            requirement_id=None,
            evidence_type="screening",
            source_type="screening",
            verbatim_text="incident commander for a major outage",
            state="supported",
            verified=True,
            extraction_version="v1",
            verifier_version="v1",
        )
        session.add(ev)
        await session.commit()

    # 1. Org 1 recruiter can fetch the report
    report_res = await client.get(f"/v1/applications/{app_id}/investigation-report")
    assert report_res.status_code == 200
    report = report_res.json()
    assert report["status"] == "completed"
    assert len(report["turns"]) == 1
    assert "incident commander" in report["turns"][0]["response"]
    assert len(report["findings"]) == 1
    assert report["findings"][0]["verified"] is True
    assert report["findings"][0]["source_type"] == "screening"

    # 2. Org 2 recruiter registers and attempts to access Org 1's investigation report
    await register_user(client, email="org2_recruiter@example.com", organization_name="Org 2")
    cross_org_res = await client.get(f"/v1/applications/{app_id}/investigation-report")
    # Tenancy enforcement: Org 2 receives 404 Not Found (scoped out)
    assert cross_org_res.status_code == 404 or cross_org_res.json().get("status") == "not_found"
