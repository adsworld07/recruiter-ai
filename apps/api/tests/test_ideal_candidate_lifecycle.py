from uuid import uuid4
from unittest.mock import patch
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from tests.conftest import register_user
from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, EvaluationMethod
from recruiter_ai.domain.models.ideal_candidates import IdealCandidate, CandidateCharacteristic
from recruiter_ai.llm.schemas import IdealCandidateDraftResult, IdealCandidateCharacteristicLLM


def make_mock_draft_result():
    return IdealCandidateDraftResult(
        narrative="A senior backend engineer specializing in high-throughput payments systems.",
        characteristics=[
            IdealCandidateCharacteristicLLM(
                name="Python & FastAPI Backend Engineering",
                description="Has strong background in building backend services using Python and FastAPI.",
                importance="must_have",
                why_it_matters="Core technology stack for the payments platform.",
                source="explicit",
            ),
            IdealCandidateCharacteristicLLM(
                name="Production Reliability & Payment Processing",
                description="Proven experience working on production systems with high reliability.",
                importance="must_have",
                why_it_matters="Ensures payment uptime.",
                source="explicit",
            ),
            IdealCandidateCharacteristicLLM(
                name="Fintech Compliance (PCI-DSS)",
                description="Familiar with PCI-DSS compliance.",
                importance="preferred",
                why_it_matters="Helpful for audit readiness.",
                source="explicit",
            ),
        ],
    )


@pytest.mark.asyncio
async def test_01_draft_creation_from_confirmed_hiring_goal(client: AsyncClient, session_factory):
    """Test 1: Draft creation from a confirmed hiring goal with LLM synthesis."""
    await register_user(client, email="recruiter_lifecycle@example.com", organization_name="Lifecycle Corp")

    # 1. Create hiring goal
    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Senior Backend Engineer", "description_raw": "Seeking payment backend engineer"},
    )
    assert res.status_code == 201
    goal_id = res.json()["id"]

    # 2. Transition goal to job_confirmed in DB
    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    # 3. Request Ideal Candidate draft with mocked synthesizer
    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        draft_res = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")
        assert draft_res.status_code == 200
        data = draft_res.json()
        assert data["version"] == 1
        assert data["status"] == "draft"
        assert "senior backend engineer" in data["narrative"].lower()
        assert len(data["characteristics"]) == 3

    # 4. Assert DB state
    async with session_factory() as session:
        candidate_res = await session.execute(
            select(IdealCandidate).where(IdealCandidate.hiring_goal_id == goal_id)
        )
        candidate = candidate_res.scalar_one()
        assert candidate.version == 1
        assert candidate.status == "draft"

        chars_res = await session.execute(
            select(CandidateCharacteristic).where(CandidateCharacteristic.ideal_candidate_id == candidate.id)
        )
        chars = chars_res.scalars().all()
        assert len(chars) == 3

        # Assert goal transitioned to evaluation_drafted
        fresh_goal = await session.get(HiringGoal, goal_id)
        assert fresh_goal.status == "evaluation_drafted"


@pytest.mark.asyncio
async def test_02_characteristic_crud_and_importance_changes(client: AsyncClient, session_factory):
    """Test 2-5: Updating characteristic name/description, importance toggles, custom add, and delete."""
    await register_user(client, email="recruiter_crud@example.com", organization_name="CRUD Corp")

    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Platform Engineer", "description_raw": "Platform role"},
    )
    goal_id = res.json()["id"]

    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        draft_res = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")
        assert draft_res.status_code == 200

    draft_data = draft_res.json()
    char_1 = draft_data["characteristics"][0]
    char_2 = draft_data["characteristics"][1]
    char_3 = draft_data["characteristics"][2]

    # PATCH characteristic 1 (name and description update)
    patch_res = await client.patch(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics/{char_1['stable_id']}",
        json={
            "name": "Python & Distributed Systems",
            "description": "Architects resilient distributed systems using Python and asyncio.",
        },
    )
    assert patch_res.status_code == 200
    patched_data = patch_res.json()
    assert patched_data["name"] == "Python & Distributed Systems"
    assert "asyncio" in patched_data["description"]

    # PATCH characteristic 3 (change importance from preferred to must_have)
    importance_res = await client.patch(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics/{char_3['stable_id']}",
        json={"importance": "must_have"},
    )
    assert importance_res.status_code == 200
    assert importance_res.json()["importance"] == "must_have"

    # POST add a custom characteristic
    custom_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics",
        json={
            "name": "AWS Cloud Architecture",
            "description": "Designs scalable ECS and Aurora infrastructure.",
            "importance": "preferred",
            "why_it_matters": "Cloud ownership is essential.",
        },
    )
    assert custom_res.status_code == 201
    custom_data = custom_res.json()
    assert custom_data["name"] == "AWS Cloud Architecture"
    assert custom_data["source"] == "explicit"
    assert custom_data["importance"] == "preferred"

    # DELETE characteristic 2
    del_res = await client.delete(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics/{char_2['stable_id']}"
    )
    assert del_res.status_code == 200
    assert del_res.json() == {"status": "ok"}

    # Verify final profile state via GET
    get_res = await client.get(f"/v1/hiring-goals/{goal_id}/ideal-candidate")
    assert get_res.status_code == 200
    current_chars = get_res.json()["characteristics"]
    assert len(current_chars) == 3  # (char_1 updated, char_3 updated, custom added, char_2 deleted)
    names = [c["name"] for c in current_chars]
    assert "Python & Distributed Systems" in names
    assert "AWS Cloud Architecture" in names
    assert char_2["name"] not in names


@pytest.mark.asyncio
async def test_03_confirmation_and_evaluation_compiler_integration(client: AsyncClient, session_factory):
    """Test 6-7: Confirming profile compiles EvaluationMethod and Requirements with strict evidence semantics."""
    await register_user(client, email="recruiter_compile@example.com", organization_name="Compile Corp")

    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Lead Engineer", "description_raw": "Lead engineering"},
    )
    goal_id = res.json()["id"]

    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")

    # Confirm ideal candidate
    confirm_res = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm")
    assert confirm_res.status_code == 200
    assert confirm_res.json() == {"status": "ok"}

    # Assert database state
    async with session_factory() as session:
        candidate_res = await session.execute(
            select(IdealCandidate).where(IdealCandidate.hiring_goal_id == goal_id)
        )
        candidate = candidate_res.scalar_one()
        assert candidate.status == "confirmed"

        # Assert EvaluationMethod record
        em_res = await session.execute(
            select(EvaluationMethod).where(EvaluationMethod.hiring_goal_id == goal_id)
        )
        em = em_res.scalar_one()
        assert em.status == "ready"
        assert em.compiled_from_ideal_candidate_id == candidate.id
        assert em.compiled_from_ideal_candidate_version == candidate.version

        # Assert Requirements compiled from characteristics
        reqs_res = await session.execute(
            select(Requirement).where(Requirement.compiled_from_ideal_candidate_id == candidate.id)
        )
        reqs = reqs_res.scalars().all()
        assert len(reqs) == 3
        for req in reqs:
            assert req.unknown_policy == "Insufficient evidence = Unknown"
            assert req.adjacent_policy == "Related experience does not automatically satisfy the requirement."
            assert req.confirmation_state == "confirmed"
            assert req.compiled_from_characteristic_stable_id is not None

        # Assert HiringGoal transitioned to evaluation_confirmed
        fresh_goal = await session.get(HiringGoal, goal_id)
        assert fresh_goal.status == "evaluation_confirmed"


@pytest.mark.asyncio
async def test_04_confirmation_idempotency_no_duplicate_requirements(client: AsyncClient, session_factory):
    """Test 8-9: Repeated confirmation calls are idempotent and do not duplicate active requirements."""
    await register_user(client, email="recruiter_idempotent@example.com", organization_name="Idempotent Corp")

    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Data Engineer", "description_raw": "Data pipeline role"},
    )
    goal_id = res.json()["id"]

    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")

    # Confirm once
    res1 = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm")
    assert res1.status_code == 200

    # Confirm second time (repeated click / retry scenario)
    res2 = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm")
    assert res2.status_code == 200

    # Confirm third time
    res3 = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm")
    assert res3.status_code == 200

    # Verify database has exactly 1 EvaluationMethod and no duplicate requirements
    async with session_factory() as session:
        em_res = await session.execute(
            select(EvaluationMethod).where(EvaluationMethod.hiring_goal_id == goal_id)
        )
        all_ems = em_res.scalars().all()
        assert len(all_ems) == 1

        reqs_res = await session.execute(
            select(Requirement).where(Requirement.hiring_goal_id == goal_id)
        )
        all_reqs = reqs_res.scalars().all()
        assert len(all_reqs) == 3


@pytest.mark.asyncio
async def test_05_draft_retry_idempotency_preserves_single_draft(client: AsyncClient, session_factory):
    """Test 5 & 8: Re-triggering draft generation updates existing draft rather than creating duplicate candidate records."""
    await register_user(client, email="recruiter_retry@example.com", organization_name="Retry Corp")

    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "ML Engineer", "description_raw": "ML systems role"},
    )
    goal_id = res.json()["id"]

    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    # First draft
    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")

    # Second draft (e.g. user clicked Retry after transient error)
    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        retry_res = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")
        assert retry_res.status_code == 200

    # Assert exactly 1 IdealCandidate row exists with version 1
    async with session_factory() as session:
        candidates_res = await session.execute(
            select(IdealCandidate).where(IdealCandidate.hiring_goal_id == goal_id)
        )
        candidates = candidates_res.scalars().all()
        assert len(candidates) == 1
        assert candidates[0].version == 1
        assert candidates[0].status == "draft"


@pytest.mark.asyncio
async def test_06_version_increment_on_drafting_after_confirmed(client: AsyncClient, session_factory):
    """Test 10: Re-synthesizing after confirmation bumps IdealCandidate version to 2 and compiler references version 2."""
    await register_user(client, email="recruiter_versions@example.com", organization_name="Versions Corp")

    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "DevOps Lead", "description_raw": "DevOps lead role"},
    )
    goal_id = res.json()["id"]

    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    # Version 1 draft & confirm
    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")
        await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm")

    # Version 2 re-draft
    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        v2_res = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")
        assert v2_res.status_code == 200
        assert v2_res.json()["version"] == 2

    # Confirm version 2
    v2_confirm = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm")
    assert v2_confirm.status_code == 200

    # Verify EvaluationMethod tracks version 2
    async with session_factory() as session:
        latest_em_res = await session.execute(
            select(EvaluationMethod)
            .where(EvaluationMethod.hiring_goal_id == goal_id)
            .order_by(EvaluationMethod.version.desc())
        )
        latest_em = latest_em_res.scalars().first()
        assert latest_em.compiled_from_ideal_candidate_version == 2


@pytest.mark.asyncio
async def test_07_multitenancy_isolation_blocks_cross_organization_access(client: AsyncClient, session_factory):
    """Test 11: Rejecting unauthorized cross-organization access on all Ideal Candidate endpoints."""
    # Org 1 creates goal and draft
    await register_user(client, email="org1_user@example.com", organization_name="Org One")
    res1 = await client.post(
        "/v1/hiring-goals",
        json={"title": "Security Architect", "description_raw": "Org 1 security"},
    )
    org1_goal_id = res1.json()["id"]

    async with session_factory() as session:
        goal = await session.get(HiringGoal, org1_goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        draft1 = await client.post(f"/v1/hiring-goals/{org1_goal_id}/ideal-candidate/draft")
        char_stable_id = draft1.json()["characteristics"][0]["stable_id"]

    # Org 2 registers and attempts cross-tenant modifications
    await register_user(client, email="org2_user@example.com", organization_name="Org Two")

    # GET
    cross_get = await client.get(f"/v1/hiring-goals/{org1_goal_id}/ideal-candidate")
    assert cross_get.status_code == 404

    # POST characteristic
    cross_post = await client.post(
        f"/v1/hiring-goals/{org1_goal_id}/ideal-candidate/characteristics",
        json={"name": "Hacked Criterion", "importance": "must_have"},
    )
    assert cross_post.status_code == 404

    # PATCH characteristic
    cross_patch = await client.patch(
        f"/v1/hiring-goals/{org1_goal_id}/ideal-candidate/characteristics/{char_stable_id}",
        json={"name": "Compromised Name"},
    )
    assert cross_patch.status_code == 404

    # DELETE characteristic
    cross_delete = await client.delete(
        f"/v1/hiring-goals/{org1_goal_id}/ideal-candidate/characteristics/{char_stable_id}"
    )
    assert cross_delete.status_code == 404

    # POST confirm
    cross_confirm = await client.post(f"/v1/hiring-goals/{org1_goal_id}/ideal-candidate/confirm")
    assert cross_confirm.status_code == 404

    # Assert Org 1 data remained untouched
    async with session_factory() as session:
        char = await session.execute(
            select(CandidateCharacteristic).where(CandidateCharacteristic.stable_id == char_stable_id)
        )
        assert char.scalar_one().name == "Python & FastAPI Backend Engineering"


@pytest.mark.asyncio
async def test_08_error_handling_invalid_payloads_and_missing_ids(client: AsyncClient, session_factory):
    """Test 12 & 14: Handling missing characteristic IDs (404) and invalid payloads (422) cleanly."""
    await register_user(client, email="recruiter_errors@example.com", organization_name="Error Corp")

    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "QA Architect", "description_raw": "QA architecture"},
    )
    goal_id = res.json()["id"]

    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        draft_res = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")
        valid_stable_id = draft_res.json()["characteristics"][0]["stable_id"]

    # 1. Non-existent characteristic stable_id
    fake_stable_id = uuid4()
    del_fake = await client.delete(f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics/{fake_stable_id}")
    assert del_fake.status_code == 404

    patch_fake = await client.patch(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics/{fake_stable_id}",
        json={"name": "New Name"},
    )
    assert patch_fake.status_code == 404

    # 2. Invalid payload (empty name min_length=1)
    invalid_post = await client.post(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics",
        json={"name": "", "importance": "must_have"},
    )
    assert invalid_post.status_code == 422

    # 3. Invalid importance enum value
    invalid_importance = await client.patch(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics/{valid_stable_id}",
        json={"importance": "invalid_importance_value"},
    )
    assert invalid_importance.status_code == 422


@pytest.mark.asyncio
async def test_09_cannot_modify_confirmed_ideal_candidate(client: AsyncClient, session_factory):
    """Test 14: Confirmed ideal candidate cannot be modified; mutations return 409 Conflict."""
    await register_user(client, email="recruiter_conflict@example.com", organization_name="Conflict Corp")

    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Site Reliability Engineer", "description_raw": "SRE role"},
    )
    goal_id = res.json()["id"]

    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        draft_res = await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")
        char_stable_id = draft_res.json()["characteristics"][0]["stable_id"]
        await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/confirm")

    # Attempt to add characteristic after confirmation -> 409
    add_attempt = await client.post(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics",
        json={"name": "Post Confirm Characteristic"},
    )
    assert add_attempt.status_code == 409

    # Attempt to patch characteristic after confirmation -> 409
    patch_attempt = await client.patch(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics/{char_stable_id}",
        json={"name": "Changed Post Confirm"},
    )
    assert patch_attempt.status_code == 409

    # Attempt to delete characteristic after confirmation -> 409
    delete_attempt = await client.delete(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics/{char_stable_id}"
    )
    assert delete_attempt.status_code == 409


@pytest.mark.asyncio
async def test_10_persistence_and_reload(client: AsyncClient, session_factory):
    """Test 13: Verifying persistence after reloading the profile via GET."""
    await register_user(client, email="recruiter_reload@example.com", organization_name="Reload Corp")

    res = await client.post(
        "/v1/hiring-goals",
        json={"title": "Solutions Architect", "description_raw": "Solutions architect role"},
    )
    goal_id = res.json()["id"]

    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "job_confirmed"
        await session.commit()

    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=make_mock_draft_result()):
        await client.post(f"/v1/hiring-goals/{goal_id}/ideal-candidate/draft")

    # Add custom characteristic
    await client.post(
        f"/v1/hiring-goals/{goal_id}/ideal-candidate/characteristics",
        json={
            "name": "Customer Advisory Experience",
            "description": "Experienced presenting architectures to enterprise customers.",
            "importance": "preferred",
            "why_it_matters": "Direct client engagement required.",
        },
    )

    # Reload profile via GET
    reload_res = await client.get(f"/v1/hiring-goals/{goal_id}/ideal-candidate")
    assert reload_res.status_code == 200
    reloaded = reload_res.json()

    assert reloaded["status"] == "draft"
    assert reloaded["version"] == 1
    assert len(reloaded["characteristics"]) == 4
    names = [c["name"] for c in reloaded["characteristics"]]
    assert "Customer Advisory Experience" in names
