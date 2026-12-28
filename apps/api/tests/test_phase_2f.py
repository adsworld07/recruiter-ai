import pytest
from httpx import AsyncClient
import uuid
import json
from sqlalchemy.ext.asyncio import AsyncSession
from recruiter_ai.domain.models import HiringGoal, Candidate, CandidateApplication
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.http.deps import get_llm
from sqlalchemy import select

# This is an integration test suite for Phase 2F
@pytest.fixture
def fake_llm_gateway(app):
    # Base fallback
    provider = FakeProvider("gemini", {})
    gateway = build_gateway(app.state.settings, {"gemini": provider})
    return gateway

@pytest.fixture
def search_room_override(app, fake_llm_gateway):
    app.dependency_overrides[get_llm] = lambda: fake_llm_gateway
    yield fake_llm_gateway
    app.dependency_overrides.clear()

@pytest.mark.asyncio
async def test_search_room_routing_and_execution(client: AsyncClient, session_factory, search_room_override, app):
    # Setup test data
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.hiring import HiringGoal, Role, Requirement
    
    org_id = uuid.uuid4()
    goal_id = uuid.uuid4()
    
    async with session_factory() as session:
        from recruiter_ai.domain.models.user import User
        org = Organization(id=org_id, name="Test Org")
        user = User(id=uuid.uuid4(), email="test@ex.example", password_hash="hash", name="Test User")
        session.add_all([org, user])
        await session.flush()
        goal = HiringGoal(id=goal_id, organization_id=org_id, title="Backend Engineer", description_raw="Desc", created_by=user.id, status="published")
        session.add(goal)
        role = Role(organization_id=org_id, hiring_goal_id=goal_id, function_label="Backend Engineer")
        session.add(role)
        req = Requirement(id=uuid.uuid4(), stable_id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id, version=1, name="Python", description="Python dev", importance="must_have", type="skill", source="recruiter", confirmation_state="confirmed")
        session.add(req)
        await session.commit()
        
        # Add candidates and evaluations
        from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
        from recruiter_ai.domain.models.evidence import CandidateEvaluation, RequirementJudgment
        c1_id = uuid.uuid4()
        app1_id = uuid.uuid4()
        c1 = Candidate(id=c1_id, organization_id=org_id, name="Priya Patel", email="priya@ex.example", source="import")
        app1 = CandidateApplication(id=app1_id, organization_id=org_id, candidate_id=c1_id, hiring_goal_id=goal_id, source="import")
        session.add_all([c1, app1])
        
        c2_id = uuid.uuid4()
        app2_id = uuid.uuid4()
        c2 = Candidate(id=c2_id, organization_id=org_id, name="Rohan Mehta", email="rohan@ex.example", source="import")
        app2 = CandidateApplication(id=app2_id, organization_id=org_id, candidate_id=c2_id, hiring_goal_id=goal_id, source="import")
        
        from recruiter_ai.domain.models.twin_run import TwinRun
        run = TwinRun(id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id, status="completed", runtime_version="v1", model_config_version="v1", prompt_version="v1", context_snapshot={})
        session.add_all([c2, app2, run])
        await session.flush()
        
        ev1 = CandidateEvaluation(
            id=uuid.uuid4(), organization_id=org_id, candidate_id=c1_id, application_id=app1_id, hiring_goal_id=goal_id,
            evaluation_version=1
        )
        j1 = RequirementJudgment(
            organization_id=org_id, evaluation_id=ev1.id, application_id=app1_id, twin_run_id=run.id,
            requirement_id=req.id, state="supported", reason="yes", evidence_ids=[]
        )
        session.add_all([ev1, j1])
        
        ev2 = CandidateEvaluation(
            id=uuid.uuid4(), organization_id=org_id, candidate_id=c2_id, application_id=app2_id, hiring_goal_id=goal_id,
            evaluation_version=1
        )
        j2 = RequirementJudgment(
            organization_id=org_id, evaluation_id=ev2.id, application_id=app2_id, twin_run_id=run.id,
            requirement_id=req.id, state="unknown", reason="no", evidence_ids=[]
        )
        session.add_all([ev2, j2])
        await session.commit()

    # Define fake LLM responses for the classifier
    def mock_plan(is_complex=False, steps=None):
        return json.dumps({
            "is_complex": is_complex,
            "steps": steps or []
        })

    def mock_classify(intent, names=None, ids=None, filters=None, states=None):
        return json.dumps({
            "intent": intent,
            "candidate_names": names or [],
            "candidate_ids": ids or [],
            "characteristic_names": [],
            "characteristic_states": states or {},
            "filters": filters or [],
            "evidence_request": False
        })
        
    def mock_synthesize():
        return json.dumps({"text": "Mocked answer", "key_insight": "Insight"})

    from recruiter_ai.http.deps import get_principal
    from recruiter_ai.http.principal import Principal
    
    async def override_principal():
        return Principal(user_id=user.id, organization_id=org_id, email=user.email, name=user.name, membership_role="admin", email_verified=True)
    
    app.dependency_overrides[get_principal] = override_principal

    # Test 1: Hiring bar
    search_room_override.providers["gemini"].responses = [
        mock_classify("hiring_bar"),
    ]
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": "What is the criteria for this position?"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["message"]["intent"] == "hiring_bar"
    assert any(b["type"] == "hiring_bar" for b in data["message"]["blocks"])

    # Test 2: Structured Candidate Search (Who has Python?)
    search_room_override.providers["gemini"].responses = [
        mock_classify("candidate_search", states={"Python": "supported"}),
        mock_synthesize()
    ]
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": "I need to see candidates with Python"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["message"]["intent"] == "candidate_search"
    # Should only return Priya because Rohan is unknown
    assert len(data["message"]["blocks"]) > 1

    # Test 3: Ambiguous Candidate Reference
    search_room_override.providers["gemini"].responses = [
        mock_classify("evidence_query", names=["Bob"])
    ]
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": "Show me Bob's evidence"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["message"]["intent"] == "clarification"
    
    # Test 4: Candidate Detail (Who has unknowns?)
    search_room_override.providers["gemini"].responses = [
        mock_classify("candidate_search", states={"Python": "unknown"}),
        mock_synthesize()
    ]
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": "I need candidates with unknowns for Python"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["message"]["intent"] == "candidate_search"
    
    # Test 5: Candidate Comparison (Compare strongest)
    search_room_override.providers["gemini"].responses = [
        mock_classify("candidate_comparison"),
        mock_synthesize()
    ]
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": "Please analyze the top candidates together"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["message"]["intent"] == "candidate_comparison"
    assert any(b["type"] == "comparison_table" for b in data["message"]["blocks"])

    # Test 6: Statistics
    search_room_override.providers["gemini"].responses = [
        mock_classify("statistical_query")
    ]
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": "What is the total number of applicants?"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["message"]["intent"] == "statistical_query"
    assert any(b["type"] == "statistic" for b in data["message"]["blocks"])
    
    # Test 7: Ad hoc Resume Query (No Candidate specified)
    search_room_override.providers["gemini"].responses = [
        mock_classify("resume_query")
    ]
    resp = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": "Extract their education details from the CV"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["message"]["blocks"][0]["type"] == "clarification"
    assert "Which candidate" in data["message"]["blocks"][0]["message"]
