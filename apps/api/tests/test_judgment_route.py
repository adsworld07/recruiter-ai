"""Regression tests for GET /v1/applications/{id}/judgment (G-25).

The no-decision branch (an evaluation exists but the Twin has not recorded a
Decision yet) referenced an undefined name and raised NameError.
"""

from uuid import UUID

from httpx import ASGITransport, AsyncClient

from tests.conftest import register_user
from recruiter_ai.http.app import create_app


async def _application_with_evaluation_only(client: AsyncClient, session_factory, *, email: str, org: str) -> str:
    await register_user(client, email=email, organization_name=org)
    goal = await client.post(
        "/v1/hiring-goals",
        json={"title": "Backend engineer", "description_raw": "Python services in production."},
    )
    assert goal.status_code == 201, goal.text
    goal_id = goal.json()["id"]

    from recruiter_ai.domain.models.hiring import HiringGoal

    async with session_factory() as session:
        goal_record = await session.get(HiringGoal, UUID(goal_id))
        goal_record.status = "published"
        await session.commit()

    person = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": "Robin Synthetic", "email": "robin@example.com"},
    )
    assert person.status_code == 201, person.text
    body = person.json()

    from recruiter_ai.domain.models.candidate import CandidateApplication
    from recruiter_ai.domain.models.evidence import CandidateEvaluation

    async with session_factory() as session:
        application = await session.get(CandidateApplication, UUID(body["application_id"]))
        session.add(
            CandidateEvaluation(
                organization_id=application.organization_id,
                candidate_id=UUID(body["candidate_id"]),
                application_id=application.id,
                hiring_goal_id=UUID(goal_id),
            )
        )
        await session.commit()
    return body["application_id"]


async def test_judgment_without_decision_uses_application_eligibility(client: AsyncClient, session_factory) -> None:
    application_id = await _application_with_evaluation_only(
        client, session_factory, email="judge-a@example.com", org="Judgment Org A"
    )

    response = await client.get(f"/v1/applications/{application_id}/judgment")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert "traceback" not in response.text
    # A new application is pending, and with no Decision there is no reason text.
    assert payload["summary"]["text"] == "Not decided yet."
    assert payload["summary"]["at"] is None  # the Twin has written nothing to date
    assert payload["decision_type"] is None
    assert payload["eligibility_status"] is None


async def test_judgment_without_decision_is_tenant_scoped(
    client: AsyncClient, session_factory, settings, engine
) -> None:
    application_id = await _application_with_evaluation_only(
        client, session_factory, email="judge-b@example.com", org="Judgment Org B"
    )

    other_app = create_app(settings, engine=engine, session_factory=session_factory)
    async with AsyncClient(transport=ASGITransport(app=other_app), base_url="http://test") as other:
        await register_user(other, email="judge-c@example.com", organization_name="Judgment Org C")
        response = await other.get(f"/v1/applications/{application_id}/judgment")
        assert response.status_code == 404
