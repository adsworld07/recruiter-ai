"""S3 (D21): the LinkedIn job feed lists published, open roles only, behind a
random token an admin controls."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from uuid import UUID

from tests.conftest import add_must_have, register_user
from recruiter_ai.domain.models.hiring import HiringGoal, Role
from recruiter_ai.sourcing import job_feed


async def _publish(client, session_factory, title: str, *, close: bool = False) -> str:
    from sqlalchemy import select

    goal_id = (await client.post("/v1/hiring-goals", json={"title": title, "description_raw": "x"})).json()["id"]
    async with session_factory() as session:
        (await session.get(HiringGoal, UUID(goal_id))).status = "evaluation_confirmed"
        role = (await session.execute(select(Role).where(Role.hiring_goal_id == UUID(goal_id)))).scalar_one()
        role.function_label = "Software Engineering"
        await session.commit()
    await add_must_have(client, goal_id)
    res = await client.post(f"/v1/hiring-goals/{goal_id}/publish", json={
        "public_title": title, "public_description": "About\n• Build <payment> services\n• Own PostgreSQL",
        "location": "Bengaluru", "work_mode": "hybrid", "employment_type": "full_time",
    })
    assert res.status_code == 201, res.text
    if close:
        await client.post(f"/v1/hiring-goals/{goal_id}/close", json={"outcome": "stopped", "reason": "Budget cut", "acknowledge_loose_ends": True})
    return goal_id


async def test_feed_lists_open_published_roles_in_linkedin_format(client, session_factory) -> None:
    await register_user(client, email="a@feed.example.com", organization_name="Feed & Co")
    await _publish(client, session_factory, "Backend Engineer")
    await _publish(client, session_factory, "Old Role", close=True)
    off = (await client.get("/v1/settings/job-feed")).json()
    assert off["enabled"] is False and off["feed_url"] is None and off["published_jobs"] == 1

    on = (await client.put("/v1/settings/job-feed", json={"enabled": True, "linkedin_company_id": "123456"})).json()
    assert on["enabled"] and on["feed_url"].endswith(".xml")
    path = on["feed_url"].split("/v1/", 1)[1]
    res = await client.get(f"/v1/{path}")
    assert res.status_code == 200 and res.headers["content-type"].startswith("application/xml")
    root = ET.fromstring(res.content)
    jobs = root.findall("job")
    assert [j.findtext("title") for j in jobs] == ["Backend Engineer"]
    job = jobs[0]
    assert root.findtext("publisher") == "Feed & Co" and job.findtext("companyId") == "123456"
    assert job.findtext("workplaceTypes") == "Hybrid" and job.findtext("jobtype") == "FULL_TIME"
    assert job.findtext("applyUrl").endswith("/jobs/" + job.findtext("applyUrl").rsplit("/", 1)[1])
    assert "&lt;payment&gt;" in job.findtext("description")  # escaped HTML, never raw markup


async def test_rotating_or_disabling_kills_the_old_url(client, session_factory) -> None:
    await register_user(client, email="b@feed.example.com", organization_name="RotateCo")
    first = (await client.put("/v1/settings/job-feed", json={"enabled": True})).json()["feed_url"]
    second = (await client.put("/v1/settings/job-feed", json={"enabled": True, "rotate": True})).json()["feed_url"]
    assert first != second
    assert (await client.get("/v1/" + first.split("/v1/", 1)[1])).status_code == 404
    await client.put("/v1/settings/job-feed", json={"enabled": False})
    assert (await client.get("/v1/" + second.split("/v1/", 1)[1])).status_code == 404


async def test_only_admins_change_the_feed(client) -> None:
    await register_user(client, email="c@feed.example.com", organization_name="AdminCo")
    invite = (await client.post("/v1/team/invitations", json={"email": "r@feed.example.com"})).json()
    await client.post("/v1/auth/logout")
    await client.post(f"/v1/invitations/{invite['invite_url'].rsplit('/', 1)[1]}/accept", json={"name": "R", "password": "password123"})
    assert (await client.put("/v1/settings/job-feed", json={"enabled": True})).status_code == 403
    assert (await client.put("/v1/settings/job-feed", json={"enabled": False, "linkedin_company_id": "abc"})).status_code in (403, 422)


def test_description_becomes_simple_escaped_html() -> None:
    html = job_feed.description_html("## About\nWe build things.\n• One <b>\n• Two")
    assert html == "<p><strong>About</strong></p><p>We build things.</p><ul><li>One &lt;b&gt;</li><li>Two</li></ul>"
