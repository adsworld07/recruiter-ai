"""B-14: one owner per role, and a hiring manager's link to the shortlist.

The link shows evidence, never contact details. What the manager says is an
opinion for the recruiter: it decides nothing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, update

from tests.conftest import register_user
from tests.test_candidate_journey import fake_provider, seed
from tests.test_candidate_story import quoted
from tests.test_interviewer_link import judged
from recruiter_ai.communication import notifications
from recruiter_ai.domain.models.journey import RoleReviewLink, RoleReviewResponse
from recruiter_ai.domain.models.user import Membership, User


async def advance(client, s, *ids):
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/decisions", json={"application_ids": list(ids or [s["app_id"]]), "action": "advance", "reason": "Good"})
    assert res.status_code in (200, 201), res.text


@pytest.fixture
def mail(monkeypatch):
    provider = fake_provider()
    monkeypatch.setattr("recruiter_ai.http.routes.role_reviews.ResendEmailProvider", lambda _s: provider)
    return provider


async def share(client, s, mail, **over):
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/reviews", json={"name": "Priya", "email": "priya@example.com", **over})
    assert res.status_code == 201, res.text
    return mail.send_email.await_args.kwargs["text"].split("/r/")[1].split()[0], res.json()


async def test_the_shortlist_is_shared_without_contact_details(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "rev1")
    await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Not Shortlisted", "email": "n@example.com"})
    await judged(session_factory, s, "supported")
    await quoted(session_factory, s, "Built billing in Python, asha@example.com, +91 98765 43210")
    await advance(client, s)
    token, made = await share(client, s, mail)
    assert token not in str(made)  # shown to nobody but the person it was sent to
    async with session_factory() as ss:
        assert token != (await ss.execute(select(RoleReviewLink.token_hash))).scalar_one()
    page = (await client.get(f"/v1/public/reviews/{token}")).json()
    assert page["status"] == "open" and page["role"] == "Backend Engineer" and page["reviewer"] == "Priya"
    [p] = page["people"]
    assert p["name"] == "Asha Testcase" and p["requirements"][0]["verdict"] == "shown"
    assert "Built billing in Python" in p["requirements"][0]["quotes"][0]
    assert "asha@" not in str(page) and "98765" not in str(page) and "resume_file" not in str(page)


async def test_yes_no_and_a_question_reach_the_recruiter_and_decide_nothing(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "rev2")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    url = f"/v1/public/reviews/{token}/responses"
    assert (await client.post(url, json={"application_id": s["app_id"], "verdict": "question"})).status_code == 422
    assert (await client.post(url, json={"application_id": s["app_id"], "verdict": "question", "note": "Can they start in March?"})).status_code == 200
    app = (await client.get(f"/v1/applications/{s['app_id']}")).json()
    assert app["next_step"]["kind"] == "reviewer_question" and app["next_step"]["who"] == "you"
    assert "Priya" in app["next_step"]["label"]
    assert (await client.post(url, json={"application_id": s["app_id"], "verdict": "yes", "note": "Good"})).status_code == 200
    app = (await client.get(f"/v1/applications/{s['app_id']}")).json()
    assert app["next_step"]["kind"] == "schedule"  # the question is settled; the decision is still the recruiter's
    [link] = (await client.get(f"/v1/hiring-goals/{s['goal_id']}/reviews")).json()
    [r] = link["responses"]
    assert r == {**r, "application_id": s["app_id"], "candidate_name": "Asha Testcase", "verdict": "yes", "note": "Good"}
    async with session_factory() as ss:
        assert len((await ss.execute(select(RoleReviewResponse))).scalars().all()) == 1
    events = [e["title"] for e in (await client.get(f"/v1/applications/{s['app_id']}/timeline")).json()]
    assert "Hiring Manager Said Yes" in events


async def test_a_link_stops_working_when_it_should(client, session_factory, mail) -> None:
    s = await seed(client, session_factory, "rev3")
    await advance(client, s)
    other = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "B", "email": "b@example.com"})).json()["application_id"]
    token, made = await share(client, s, mail)
    url = f"/v1/public/reviews/{token}/responses"
    assert (await client.post(url, json={"application_id": other, "verdict": "yes"})).status_code == 404  # not on the shortlist
    assert (await client.get("/v1/public/reviews/nonsense")).status_code == 404
    assert (await client.post(f"/v1/role-reviews/{made['id']}/revoke")).status_code == 200
    gone = (await client.get(f"/v1/public/reviews/{token}")).json()
    assert gone["status"] == "closed" and gone["people"] == []
    assert (await client.post(url, json={"application_id": s["app_id"], "verdict": "yes"})).status_code == 409
    token, _ = await share(client, s, mail)
    async with session_factory() as ss:
        await ss.execute(update(RoleReviewLink).values(expires_at=datetime.now(UTC) - timedelta(days=1)))
        await ss.commit()
    assert (await client.get(f"/v1/public/reviews/{token}")).json()["status"] == "closed"
    await register_user(client, email="o@rev3o.example.com", organization_name="rev3o")
    assert (await client.get(f"/v1/hiring-goals/{s['goal_id']}/reviews")).status_code == 404
    assert (await client.post(f"/v1/role-reviews/{made['id']}/revoke")).status_code == 404


async def test_erasing_a_person_takes_what_was_said_about_them(client, session_factory, mail) -> None:
    from recruiter_ai.domain.models.candidate import CandidateApplication

    s = await seed(client, session_factory, "rev4")
    await advance(client, s)
    token, _ = await share(client, s, mail)
    await client.post(f"/v1/public/reviews/{token}/responses", json={"application_id": s["app_id"], "verdict": "no", "note": "Asha is too junior"})
    async with session_factory() as ss:
        cid = (await ss.get(CandidateApplication, UUID(s["app_id"]))).candidate_id
    assert "too junior" in str((await client.get(f"/v1/candidates/{cid}/export")).json())
    assert (await client.post(f"/v1/candidates/{cid}/erase", json={"confirm": True})).status_code == 200
    async with session_factory() as ss:
        assert "junior" not in (await ss.execute(select(RoleReviewResponse.note))).scalar_one()
    assert (await client.get(f"/v1/public/reviews/{token}")).json()["people"] == []


async def second_member(session_factory, s) -> UUID:
    async with session_factory() as ss:
        u = User(email="second@example.com", name="Sam Second", password_hash="x", email_verified_at=datetime.now(UTC))
        ss.add(u)
        await ss.flush()
        ss.add(Membership(user_id=u.id, organization_id=UUID(s["org_id"]), role="recruiter"))
        await ss.commit()
        return u.id


async def test_emails_follow_the_owner(client, session_factory, settings) -> None:
    s = await seed(client, session_factory, "own1")
    sam = await second_member(session_factory, s)
    goal = (await client.get(f"/v1/hiring-goals/{s['goal_id']}")).json()
    assert goal["owner"]["name"] == "Rina Recruiter"  # whoever made it

    async def told(hours: int) -> set[str]:
        async with session_factory() as ss:
            from recruiter_ai.domain.models.candidate import CandidateApplication
            now = datetime.now(UTC) + timedelta(hours=hours)
            await ss.execute(update(CandidateApplication).values(source="public_application", created_at=now - timedelta(minutes=5)))
            await ss.commit()
        provider = fake_provider()
        await notifications.run(session_factory, settings, provider=provider, now=now)
        return {c.kwargs["to_email"] for c in provider.send_email.await_args_list}

    assert await told(0) == {"r@own1.example.com"}
    url = f"/v1/hiring-goals/{s['goal_id']}/owner"
    assert (await client.put(url, json={"user_id": str(sam)})).json()["owner"]["name"] == "Sam Second"
    assert await told(2) == {"second@example.com"}
    assert (await client.put(url, json={"user_id": None})).json()["owner"] is None
    assert await told(4) == {"r@own1.example.com", "second@example.com"}
    await client.put(url, json={"user_id": str(sam)})
    async with session_factory() as ss:  # they left: nobody's mail may fall on the floor
        await ss.execute(Membership.__table__.delete().where(Membership.user_id == sam))
        await ss.commit()
    assert await told(6) == {"r@own1.example.com"}
    stranger = await register_user(client, email="z@own1z.example.com", organization_name="own1z")
    assert (await client.put(url, json={"user_id": None})).status_code == 404
    assert stranger


async def test_each_shortlist_sent_has_a_subject_of_its_own(client, session_factory, mail) -> None:
    """Finding 196: a second shortlist with the same subject was stacked on the first, its link folded away."""
    s = await seed(client, session_factory, "rev196")
    await judged(session_factory, s, "supported")
    await advance(client, s)
    await share(client, s, mail)
    now = datetime.now(UTC)
    assert mail.send_email.await_args.kwargs["subject"] == f"Your view on 1 person for Backend Engineer, {now.day} {now:%b}"
