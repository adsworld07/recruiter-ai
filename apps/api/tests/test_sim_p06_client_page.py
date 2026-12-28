"""Recruiter simulation, problem 6: the recruiter sees what the client will see, chooses who is
on it, and pay stays hidden, inside quotes too, unless it is shared the same way for everybody."""

from __future__ import annotations

from uuid import UUID

import pytest
from sqlalchemy import select

from tests.conftest import register_user
from tests.test_candidate_journey import fake_provider, seed
from tests.test_candidate_story import quoted
from tests.test_interviewer_link import judged
from tests.test_role_review import advance, share
from recruiter_ai.domain import compensation
from recruiter_ai.domain.models.journey import RoleReviewLink


@pytest.fixture
def mail(monkeypatch):
    provider = fake_provider()
    monkeypatch.setattr("recruiter_ai.http.routes.role_reviews.ResendEmailProvider", lambda _s: provider)
    return provider


@pytest.mark.parametrize("quote, kept", [
    ("Built billing in Python. Current CTC: 18 LPA, Expected CTC: 24 LPA", "Built billing in Python"),
    ("Python, 6 years | CCTC 18.5 lakhs | Notice period: 60 days", "Python, 6 years"),
    ("Python developer, CTC ₹32,00,000 per annum", "Python developer"),
    ("Python lead on 32L fixed + 4L variable", "Python lead"),
    ("Drawing 28 LPA at Acme for Python work", "at Acme for Python work"),
    ("Currently serving notice, Python at Acme", "Python at Acme"),
    # Pounds, euros and dollars are hidden the same way (D88).
    ("Built billing in Python. Current salary: £18,000, Expected salary: £24k", "Built billing in Python"),
    ("Python lead on £32k fixed + £4L variable", "Python lead"),
    ("Python, 6 years, €28,000 p.a.", "Python, 6 years"),
    ("Python, 6 years, 28.000 € p.a.", "Python, 6 years"),
    ("Python, 6 years | Salary expectation: 24,000 - 28,000 EUR per year", "Python, 6 years"),
    ("Python developer, $32,000 per annum", "Python developer"),
])
def test_pay_never_shows_inside_a_quote(quote, kept) -> None:
    out = compensation.without_pay(quote)
    assert kept in out and "[hidden]" in out
    for figure in ("18", "24", "32", "28", "4L", "60 days", "serving notice"):
        assert figure not in out, out


@pytest.mark.parametrize("quote", [
    "Reduced costs by 18% over 24 months", "Processed 3 million payments a day", "Handled 5 lakh transactions daily in Python",
    "Grew revenue to 40 crore", "Processed £4.2 million a day", "Cut costs by £120,000", "Halewood Pay (March 2022 - Present)",
    "Moved the €3bn ledger", "Set up alerts, with notice to on-call within 5 minutes",
])
def test_work_is_not_mistaken_for_pay(quote) -> None:
    assert compensation.without_pay(quote) == quote


async def two(client, session_factory, name):
    s = await seed(client, session_factory, name)
    await judged(session_factory, s, "supported")
    await quoted(session_factory, s, "Built billing in Python, Current CTC: 18 LPA, notice period 60 days")
    other = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "Bela", "email": "b@example.com"})).json()["application_id"]
    await client.put(f"/v1/applications/{s['app_id']}/pay", json={"current_ctc": "18 LPA"})
    await advance(client, s, s["app_id"], other)
    return s, other


async def test_the_preview_is_the_page_they_get(client, session_factory, mail) -> None:
    s, other = await two(client, session_factory, "cp1")
    chosen = {"application_ids": [s["app_id"]], "show_pay": False}
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/reviews/preview", json={"name": "Priya", "email": "priya@example.com", **chosen})
    assert res.status_code == 200, res.text
    preview = res.json()
    mail.send_email.assert_not_awaited()
    async with session_factory() as ss:
        assert (await ss.execute(select(RoleReviewLink))).first() is None  # looking makes nothing
    token, _ = await share(client, s, mail, **chosen)
    page = (await client.get(f"/v1/public/reviews/{token}")).json()
    assert preview["people"] == page["people"]
    sent = mail.send_email.await_args.kwargs
    assert preview["email"]["subject"] == sent["subject"] and preview["email"]["to"] == "priya@example.com"
    assert preview["email"]["text"].split("\n\n")[1] == sent["text"].split("\n\n")[1]


async def test_only_the_people_chosen_are_sent(client, session_factory, mail) -> None:
    s, other = await two(client, session_factory, "cp2")
    token, made = await share(client, s, mail, application_ids=[other])
    page = (await client.get(f"/v1/public/reviews/{token}")).json()
    assert [p["name"] for p in page["people"]] == ["Bela"] and made["people"] == 1
    url = f"/v1/public/reviews/{token}/responses"
    assert (await client.post(url, json={"application_id": s["app_id"], "verdict": "yes"})).status_code == 404
    new = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/candidates", json={"name": "New", "email": "n@example.com"})).json()["application_id"]
    for ids in ([], [new], [str(UUID(int=1))]):  # nobody, not shortlisted, unknown
        res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/reviews", json={"name": "P", "email": "p@example.com", "application_ids": ids})
        assert res.status_code == 409, ids


async def test_pay_is_hidden_unless_shared_and_then_for_everybody(client, session_factory, mail) -> None:
    s, _ = await two(client, session_factory, "cp3")
    token, _ = await share(client, s, mail)
    page = (await client.get(f"/v1/public/reviews/{token}")).json()
    assert "Built billing in Python" in str(page) and "18 LPA" not in str(page) and "60 days" not in str(page)
    assert all(p["pay"] is None for p in page["people"])
    token, _ = await share(client, s, mail, show_pay=True)
    page = (await client.get(f"/v1/public/reviews/{token}")).json()
    [asha, bela] = page["people"]
    assert asha["pay"]["current_ctc"] == "18 LPA" and bela["pay"] == {"current_ctc": None, "expected_ctc": None, "notice_period": None, "mentioned": None}


async def test_what_they_said_before_is_kept_on_a_new_link(client, session_factory, mail) -> None:
    s, other = await two(client, session_factory, "cp4")
    token, _ = await share(client, s, mail, application_ids=[other])
    await client.post(f"/v1/public/reviews/{token}/responses", json={"application_id": other, "verdict": "yes"})
    token, _ = await share(client, s, mail)
    people = {p["name"]: p for p in (await client.get(f"/v1/public/reviews/{token}")).json()["people"]}
    assert people["Bela"]["answer"]["verdict"] == "yes" and people["Asha Testcase"]["answer"] is None


async def test_another_workspace_cannot_preview(client, session_factory, mail) -> None:
    s, _ = await two(client, session_factory, "cp5")
    await register_user(client, email="o@cp5o.example.com", organization_name="cp5o")
    res = await client.post(f"/v1/hiring-goals/{s['goal_id']}/reviews/preview", json={"name": "P", "email": "p@example.com"})
    assert res.status_code == 404
