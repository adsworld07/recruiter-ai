"""Comprehensive Multi-Tenant Isolation & Authorization Matrix Tests.

Validates that:
1. Organization A cannot access Organization B's hiring goals (HTTP 404).
2. Organization A cannot add candidates to Organization B's hiring goals (HTTP 404).
3. Organization A cannot read Organization B's candidate applications (HTTP 404).
4. Organization A cannot read Organization B's candidate evidence (HTTP 404).
5. Organization A cannot read Organization B's candidate timeline (HTTP 404).
6. Organization A cannot read Organization B's candidate investigation report (HTTP 404).
7. Modifying UUIDs in URL paths strictly yields HTTP 404, never cross-tenant data leaks.
"""

from uuid import uuid4
import pytest
from httpx import AsyncClient

from tests.conftest import register_user


@pytest.mark.asyncio
async def test_cross_tenant_hiring_goal_isolation(client: AsyncClient, session_factory):
    # Org A
    await register_user(client, email="org_a_user@example.com", organization_name="Tenant Org A")
    res_a = await client.post(
        "/v1/hiring-goals",
        json={"title": "Org A Goal", "description_raw": "Private role for Org A."},
    )
    goal_id_a = res_a.json()["id"]

    # Org B
    await register_user(client, email="org_b_user@example.com", organization_name="Tenant Org B")

    # Org B attempts to read Org A's goal
    get_res = await client.get(f"/v1/hiring-goals/{goal_id_a}")
    assert get_res.status_code == 404

    # Org B attempts to close Org A's goal
    close_res = await client.post(f"/v1/hiring-goals/{goal_id_a}/close", json={"outcome": "stopped", "reason": "Budget cut", "acknowledge_loose_ends": True})
    assert close_res.status_code == 404

    # Org B attempts to add candidates to Org A's goal
    cand_res = await client.post(
        f"/v1/hiring-goals/{goal_id_a}/candidates",
        json={"name": "Attacker Candidate", "email": "attacker@example.com"},
    )
    assert cand_res.status_code == 404


@pytest.mark.asyncio
async def test_cross_tenant_candidate_and_application_isolation(client: AsyncClient, session_factory):
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication

    # Setup Org A with published goal and candidate application
    await register_user(client, email="recruiter_alpha@example.com", organization_name="Alpha Corp")
    res_a = await client.post(
        "/v1/hiring-goals",
        json={"title": "Alpha Role", "description_raw": "Confidential hiring."},
    )
    goal_id_a = res_a.json()["id"]

    async with session_factory() as session:
        goal_record = await session.get(HiringGoal, goal_id_a)
        goal_record.status = "published"

        cand_a = Candidate(
            id=uuid4(),
            organization_id=goal_record.organization_id,
            name="Confidential Candidate",
            email="secret@example.com",
            source="manual",
        )
        session.add(cand_a)
        await session.flush()

        app_a = CandidateApplication(
            id=uuid4(),
            organization_id=goal_record.organization_id,
            hiring_goal_id=goal_record.id,
            candidate_id=cand_a.id,
            stage="applied",
            source="manual",
        )
        session.add(app_a)
        await session.commit()
        app_id_a = app_a.id

    # Switch to Org B
    await register_user(client, email="recruiter_beta@example.com", organization_name="Beta Corp")

    # Org B attempts to access Org A's application evidence
    res_ev = await client.get(f"/v1/applications/{app_id_a}/evidence")
    assert res_ev.status_code == 404

    # Org B attempts to access Org A's application timeline
    res_tl = await client.get(f"/v1/applications/{app_id_a}/timeline")
    assert res_tl.status_code == 404

    # Org B attempts to access Org A's investigation report
    res_rep = await client.get(f"/v1/applications/{app_id_a}/investigation-report")
    assert res_rep.status_code == 404

    # Org B attempts to access Org A's judgment
    res_jdg = await client.get(f"/v1/applications/{app_id_a}/judgment")
    assert res_jdg.status_code == 404

    # Org B attempts to access Org A's resume metadata and original file
    res_resume = await client.get(f"/v1/applications/{app_id_a}/resume")
    assert res_resume.status_code == 404
    res_file = await client.get(f"/v1/applications/{app_id_a}/resume/file")
    assert res_file.status_code == 404


@pytest.mark.asyncio
async def test_non_existent_uuid_yields_404(client: AsyncClient):
    await register_user(client, email="dummy_recruiter@example.com", organization_name="Dummy Corp")
    fake_id = uuid4()

    assert (await client.get(f"/v1/hiring-goals/{fake_id}")).status_code == 404
    assert (await client.get(f"/v1/applications/{fake_id}/evidence")).status_code == 404
    assert (await client.get(f"/v1/applications/{fake_id}/timeline")).status_code == 404
    assert (await client.get(f"/v1/applications/{fake_id}/investigation-report")).status_code == 404
    assert (await client.get(f"/v1/applications/{fake_id}/judgment")).status_code == 404
    assert (await client.get(f"/v1/applications/{fake_id}/resume")).status_code == 404
    assert (await client.get(f"/v1/applications/{fake_id}/resume/file")).status_code == 404

