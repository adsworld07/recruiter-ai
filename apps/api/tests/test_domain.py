from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import register_user
from recruiter_ai.domain.enums import (
    ConfirmationState,
    RequirementImportance,
    RequirementSource,
    RequirementType,
)
from recruiter_ai.domain.requirements import RequirementDraft, normalize_twin_extracted


async def test_twin_extracted_stays_proposed() -> None:
    draft = RequirementDraft(
        name="Node.js",
        description="Production Node.js ownership",
        importance=RequirementImportance.MUST_HAVE,
        type=RequirementType.SKILL,
        source=RequirementSource.TWIN_EXTRACTED,
        confirmation_state=ConfirmationState.CONFIRMED,
    )
    normalized = normalize_twin_extracted(draft)
    assert normalized.confirmation_state == ConfirmationState.PROPOSED
    assert normalized.source == RequirementSource.TWIN_EXTRACTED
    assert normalized.importance == RequirementImportance.MUST_HAVE


async def test_requirement_version_bump_keeps_prior_rows(client: AsyncClient) -> None:
    await register_user(client, email="req@example.com", organization_name="Req Org")
    created = await client.post(
        "/v1/hiring-goals",
        json={"title": "Backend", "description_raw": "Hire a senior backend engineer."},
    )
    goal_id = created.json()["id"]
    assert created.json()["requirements_version"] == 1
    assert created.json()["requirements"] == []
    assert created.json()["role"] is not None

    stable = str(uuid4())
    v2 = await client.put(
        f"/v1/hiring-goals/{goal_id}/requirements",
        json={
            "requirements": [
                {
                    "stable_id": stable,
                    "name": "Node.js",
                    "description": "Production Node.js",
                    "importance": "preferred",
                    "type": "skill",
                    "source": "twin_extracted",
                    "confirmation_state": "proposed",
                }
            ]
        },
    )
    assert v2.status_code == 200
    assert v2.json()["requirements_version"] == 2
    assert v2.json()["requirements"][0]["confirmation_state"] == "proposed"
    assert v2.json()["requirements"][0]["source"] == "twin_extracted"

    v3 = await client.put(
        f"/v1/hiring-goals/{goal_id}/requirements",
        json={
            "requirements": [
                {
                    "stable_id": stable,
                    "name": "Node.js",
                    "description": "Production Node.js",
                    "importance": "must_have",
                    "type": "skill",
                    "source": "twin_extracted",
                    "confirmation_state": "confirmed",
                }
            ]
        },
    )
    assert v3.status_code == 200
    assert v3.json()["requirements_version"] == 3
    body = v3.json()["requirements"][0]
    assert body["confirmation_state"] == "confirmed"
    assert body["source"] == "confirmed"
    assert body["importance"] == "must_have"
    assert body["stable_id"] == stable


async def test_invalid_importance_rejected_by_schema(client: AsyncClient) -> None:
    await register_user(client, email="bad@example.com", organization_name="Bad Org")
    created = await client.post(
        "/v1/hiring-goals",
        json={"title": "X", "description_raw": "Y"},
    )
    goal_id = created.json()["id"]
    response = await client.put(
        f"/v1/hiring-goals/{goal_id}/requirements",
        json={
            "requirements": [
                {
                    "name": "Whatever",
                    "description": "Nope",
                    "importance": "critical",
                    "type": "skill",
                    "source": "recruiter",
                    "confirmation_state": "confirmed",
                }
            ]
        },
    )
    assert response.status_code == 422


async def test_intake_does_not_set_eligibility(client: AsyncClient, session_factory) -> None:
    await register_user(client, email="cand@example.com", organization_name="Cand Org")
    goal = await client.post(
        "/v1/hiring-goals",
        json={"title": "Role", "description_raw": "Hire someone."},
    )
    goal_id = goal.json()["id"]
    async with session_factory() as session:
        from recruiter_ai.domain.models.hiring import HiringGoal
        goal_record = await session.get(HiringGoal, goal_id)
        goal_record.status = "published"
        await session.commit()
    person = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": "Jordan", "email": "jordan@example.com"},
    )
    assert person.status_code == 201
    assert person.json()["eligibility_status"] == "pending"
    application_id = person.json()["application_id"]
    fetched = await client.get(f"/v1/applications/{application_id}")
    assert fetched.json()["eligibility_status"] == "pending"
    assert fetched.json()["stage"] == "applied"


async def test_unknown_function_creates_attention_item(client: AsyncClient, session_factory) -> None:
    await register_user(client, email="fn@example.com", organization_name="Fn Org")
    goal = await client.post(
        "/v1/hiring-goals",
        json={"title": "GTM", "description_raw": "Hire brand lead."},
    )
    goal_id = goal.json()["id"]
    async with session_factory() as session:
        from recruiter_ai.domain.models.hiring import HiringGoal
        goal_record = await session.get(HiringGoal, goal_id)
        goal_record.status = "published"
        await session.commit()
    person = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": "Alex"},
    )
    application_id = person.json()["application_id"]
    attention = await client.post(
        f"/v1/applications/{application_id}/unknown-function",
        json={"detail": "Resume does not establish function"},
    )
    assert attention.status_code == 200
    again = await client.post(
        f"/v1/applications/{application_id}/unknown-function",
        json={},
    )
    assert again.json()["attention_item_id"] == attention.json()["attention_item_id"]


async def test_check_constraint_on_status(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        with pytest.raises(IntegrityError):
            await conn.execute(
                text(
                    """
                    INSERT INTO organizations (id, name, created_at)
                    VALUES ('00000000-0000-0000-0000-000000000001', 'X', now())
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO users (id, email, password_hash, created_at)
                    VALUES ('00000000-0000-0000-0000-000000000002', 'z@z.test', 'x', now())
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO hiring_goals (
                      id, organization_id, created_by, title, description_raw,
                      goal_type, target_hires, status, intent_version,
                      requirements_version, policy_version, created_at, updated_at
                    ) VALUES (
                      '00000000-0000-0000-0000-000000000003',
                      '00000000-0000-0000-0000-000000000001',
                      '00000000-0000-0000-0000-000000000002',
                      'T', 'D', 'hire', 1, 'not-a-status', 1, 1, 1, now(), now()
                    )
                    """
                )
            )
