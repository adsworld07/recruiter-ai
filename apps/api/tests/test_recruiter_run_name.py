"""Recruiter run (23 Dec 2026), 80: a scan I couldn't read stayed "Unnamed
candidate" with no way to type who they are."""

from __future__ import annotations

from sqlalchemy import select

from tests.conftest import register_user
from tests.test_candidate_journey import seed
from recruiter_ai.domain.models.candidate import Candidate
from recruiter_ai.domain.models.twin_run import TimelineEvent


async def test_a_person_the_file_did_not_name_can_be_named(client, session_factory) -> None:
    s = await seed(client, session_factory, "nm1")
    async with session_factory() as ss:
        (await ss.execute(select(Candidate))).scalar_one().name = None
        await ss.commit()
    res = await client.put(f"/v1/applications/{s['app_id']}/name", json={"name": "  Farhan   Qureshi "})
    assert res.status_code == 200, res.text
    assert res.json() == {"name": "Farhan Qureshi", "changed": True}
    assert (await client.get(f"/v1/applications/{s['app_id']}")).json()["name"] == "Farhan Qureshi"
    assert (await client.put(f"/v1/applications/{s['app_id']}/name", json={"name": "Farhan Qureshi"})).json()["changed"] is False
    async with session_factory() as ss:
        [event] = (await ss.execute(select(TimelineEvent).where(TimelineEvent.title == "Name Added"))).scalars().all()
    assert event.actor == "recruiter" and "Farhan" not in event.why  # erasure has nothing left to find


async def test_a_blank_or_oversized_name_is_refused_and_so_is_another_workspace(client, session_factory) -> None:
    s = await seed(client, session_factory, "nm2")
    for bad in ("", "   ", "x" * 201):
        assert (await client.put(f"/v1/applications/{s['app_id']}/name", json={"name": bad})).status_code == 422
    await client.post("/v1/auth/logout")
    await register_user(client, email="other@nm3.example.com", organization_name="nm3")
    assert (await client.put(f"/v1/applications/{s['app_id']}/name", json={"name": "Someone Else"})).status_code == 404
