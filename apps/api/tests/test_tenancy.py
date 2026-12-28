from sqlalchemy import text
from httpx import ASGITransport, AsyncClient

from tests.conftest import register_user
from recruiter_ai.http.app import create_app


async def test_cross_tenant_goal_is_not_found(client: AsyncClient, app, settings, engine, session_factory) -> None:
    await register_user(client, email="a@example.com", organization_name="Org A")
    created = await client.post(
        "/v1/hiring-goals",
        json={"title": "Backend engineer", "description_raw": "Node and Postgres, production ownership."},
    )
    assert created.status_code == 201
    goal_id = created.json()["id"]

    other_app = create_app(settings, engine=engine, session_factory=session_factory)
    async with AsyncClient(transport=ASGITransport(app=other_app), base_url="http://test") as other:
        await register_user(other, email="b@example.com", organization_name="Org B")
        leaked = await other.get(f"/v1/hiring-goals/{goal_id}")
        assert leaked.status_code == 404
        listed = await other.get("/v1/hiring-goals")
        assert listed.status_code == 200
        assert listed.json() == []


async def test_cross_tenant_candidate_is_not_found(client: AsyncClient, settings, engine, session_factory) -> None:
    await register_user(client, email="c@example.com", organization_name="Org C")
    goal = await client.post(
        "/v1/hiring-goals",
        json={"title": "PM", "description_raw": "Hire a product manager."},
    )
    goal_id = goal.json()["id"]
    async with session_factory() as session:
        from recruiter_ai.domain.models.hiring import HiringGoal
        goal_record = await session.get(HiringGoal, goal_id)
        goal_record.status = "published"
        await session.commit()
    person = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": "Sam", "email": "sam@example.com"},
    )
    assert person.status_code == 201
    application_id = person.json()["application_id"]
    candidate_id = person.json()["candidate_id"]

    other_app = create_app(settings, engine=engine, session_factory=session_factory)
    async with AsyncClient(transport=ASGITransport(app=other_app), base_url="http://test") as other:
        await register_user(other, email="d@example.com", organization_name="Org D")
        assert (await other.get(f"/v1/applications/{application_id}")).status_code == 404
        assert (await other.get(f"/v1/candidates/{candidate_id}")).status_code == 404
