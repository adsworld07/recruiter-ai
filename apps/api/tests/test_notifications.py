"""The Settings → Notifications toggles send real emails (recruiter simulation).

They used to be stored and read by nothing. Digests are hourly, say only what is
new, never repeat, respect every toggle, never cross workspaces, and retry a
send the provider refused.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from tests.conftest import register_user
from recruiter_ai.communication import notifications
from recruiter_ai.communication.email import EmailNotSent
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.hiring import HiringGoal


class Outbox:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.fail = False

    async def send_email(self, **kwargs) -> None:
        if self.fail:
            raise EmailNotSent("Email provider rejected the request (HTTP 422)")
        self.sent.append(kwargs)


async def _workspace(client, session_factory, org: str, *, name: str = "Priya Synthetic") -> dict:
    user = await register_user(client, email=f"r@{org}.example.com", organization_name=org)
    org_id = UUID(user["organization_id"])
    goal_id = UUID(
        (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})).json()["id"]
    )
    async with session_factory() as session:
        (await session.get(HiringGoal, goal_id)).status = "published"
        await session.commit()
    res = await client.post(f"/v1/hiring-goals/{goal_id}/candidates", json={"name": name, "email": f"p@{org}.example.com"})
    app_id = UUID(res.json()["application_id"])
    now = datetime.now(UTC)
    async with session_factory() as session:
        app = await session.get(CandidateApplication, app_id)
        app.source = "public_application"
        decision = Decision(
            id=uuid4(), organization_id=org_id, application_id=app_id, hiring_goal_id=goal_id,
            decision_type="promising", lane="1", eligibility_status="eligible", reason="All must-haves shown.",
            evidence_ids=[], requirement_states={}, function_state={}, next_action="review",
            decision_policy_version="t", created_by="twin", created_at=now - timedelta(minutes=5),
        )
        session.add(decision)
        await session.flush()
        app.current_decision_id = decision.id
        session.add(AttentionItem(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id, status="open",
            priority="attention", reason="screening_approval_required",
            context={"kind": "screening_approval", "title": "Approve screening question"},
        ))
        await session.commit()
    return {"org_id": org_id, "goal_id": goal_id, "app_id": app_id, "email": f"r@{org}.example.com"}


@pytest.fixture
def outbox() -> Outbox:
    return Outbox()


async def test_hourly_digest_says_what_is_new_once(client, session_factory, settings, outbox) -> None:
    ws = await _workspace(client, session_factory, "digestco")
    stats = await notifications.run(session_factory, settings, provider=outbox)
    assert stats["sent"] == 1
    mail = outbox.sent[0]
    assert mail["to_email"] == ws["email"]
    assert mail["subject"] == "1 strong match from your assistant"
    assert "1 new application through your job page" in mail["text"]
    assert "Strong match: Priya Synthetic" in mail["text"]
    assert "1 screening question to approve" in mail["text"]
    assert f"/goals/{ws['goal_id']}" in mail["text"]
    # Nothing new: no second email.
    later = datetime.now(UTC) + timedelta(hours=1)
    assert (await notifications.run(session_factory, settings, provider=outbox, now=later))["nothing_new"] == 1
    assert len(outbox.sent) == 1


async def test_each_toggle_is_respected(client, session_factory, settings, outbox) -> None:
    await _workspace(client, session_factory, "toggleco")
    res = await client.put(
        "/v1/settings/notifications",
        json={"email_candidate_applied": False, "email_promising_candidate": True,
              "email_attention_required": False, "email_weekly_summary": False},
    )
    assert res.status_code == 200
    await notifications.run(session_factory, settings, provider=outbox)
    text = outbox.sent[0]["text"]
    assert "Strong match: " in text
    assert "new application" not in text and "screening question" not in text

    await client.put(
        "/v1/settings/notifications",
        json={"email_candidate_applied": False, "email_promising_candidate": False,
              "email_attention_required": False, "email_weekly_summary": False},
    )
    stats = await notifications.run(session_factory, settings, provider=outbox, now=datetime.now(UTC) + timedelta(hours=2))
    assert stats["off"] == 1 and len(outbox.sent) == 1


async def test_a_refused_send_is_retried_next_hour(client, session_factory, settings, outbox) -> None:
    await _workspace(client, session_factory, "retryco")
    outbox.fail = True
    assert (await notifications.run(session_factory, settings, provider=outbox))["not_sent"] == 1
    outbox.fail = False
    stats = await notifications.run(session_factory, settings, provider=outbox, now=datetime.now(UTC) + timedelta(hours=1))
    assert stats["sent"] == 1
    assert "Priya Synthetic" in outbox.sent[0]["text"]


async def test_digests_never_cross_workspaces_or_name_erased_people(client, session_factory, settings, outbox) -> None:
    a = await _workspace(client, session_factory, "alphaco", name="Alpha Person")
    await client.post("/v1/auth/logout")
    b = await _workspace(client, session_factory, "betaco", name="Beta Person")
    async with session_factory() as session:
        app = await session.get(CandidateApplication, b["app_id"])
        cand = await session.get(Candidate, app.candidate_id)
        cand.name, cand.pii_cleared_at = None, datetime.now(UTC)
        await session.commit()
    await notifications.run(session_factory, settings, provider=outbox)
    by_to = {m["to_email"]: m["text"] for m in outbox.sent}
    assert "Alpha Person" in by_to[a["email"]] and "Beta" not in by_to[a["email"]]
    assert "Alpha" not in by_to.get(b["email"], "")
    assert "Strong match" not in by_to.get(b["email"], "")


async def test_weekly_summary_is_opt_in_and_sent_once_a_week(client, session_factory, settings, outbox) -> None:
    await _workspace(client, session_factory, "weeklyco")
    assert (await notifications.run(session_factory, settings, provider=outbox, kind=notifications.WEEKLY))["off"] == 1
    await client.put(
        "/v1/settings/notifications",
        json={"email_candidate_applied": True, "email_promising_candidate": True,
              "email_attention_required": True, "email_weekly_summary": True},
    )
    await notifications.run(session_factory, settings, provider=outbox, kind=notifications.WEEKLY)
    mail = outbox.sent[0]
    assert mail["subject"] == "Your week in weeklyco"
    assert "1 item waiting for you" in mail["text"]
    assert "decision" not in mail["text"]  # no recruiter decisions yet
    again = await notifications.run(
        session_factory, settings, provider=outbox, kind=notifications.WEEKLY, now=datetime.now(UTC) + timedelta(days=1)
    )
    assert again["already_sent"] == 1 and len(outbox.sent) == 1


def test_email_html_escapes_role_titles() -> None:
    news = [notifications.RoleNews(title="<script>x</script>", hiring_goal_id=uuid4(), applied=1)]
    _, html, _ = notifications.compose(app_url="https://app.example", organization_name="O", news=news, weekly=False)
    assert "<script>" not in html and "&lt;script&gt;" in html


async def test_the_digest_agrees_with_home(client, session_factory, settings, outbox) -> None:
    """B-01: what needs the recruiter is decided in one place, so feedback that
    has come in is news, and an open question about someone already turned down
    is not."""
    from tests.test_candidate_journey import seed
    from tests.test_next_steps_api import decide, twin_says

    s = await seed(client, session_factory, "digesthome")
    org_id, goal_id, app_id = UUID(s["org_id"]), UUID(s["goal_id"]), UUID(s["app_id"])
    await twin_says(session_factory, s, s["app_id"], "4")
    await notifications.run(session_factory, settings, provider=outbox)
    assert "1 candidate to decide on" in outbox.sent[-1]["text"]

    res = await client.post(f"/v1/applications/{app_id}/feedback", json={
        "interviewer_name": "Dev", "interview_type": "Technical", "recommendation": "recommend", "strengths": "Clear.", "submit": True})
    assert res.status_code == 201, res.text
    await notifications.run(session_factory, settings, provider=outbox)
    assert "1 candidate with interview feedback in" in outbox.sent[-1]["text"]

    await decide(client, s["app_id"], "reject")
    async with session_factory() as session:
        session.add(AttentionItem(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id, status="open",
            priority="attention", reason="must_haves_open", context={"kind": "must_haves_open", "title": "Review must-haves"}))
        await session.commit()
    before = len(outbox.sent)
    await notifications.run(session_factory, settings, provider=outbox)
    assert len(outbox.sent) == before


async def test_what_went_unanswered_is_news_when_the_wait_runs_out(client, session_factory, settings, outbox) -> None:
    from tests.test_auto_feedback import held
    from tests.test_candidate_journey import seed
    from recruiter_ai.communication import feedback_tasks

    s = await seed(client, session_factory, "digestlate")
    friday = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    await held(client, session_factory, s, ended=friday)
    await feedback_tasks.run(session_factory, settings, provider=outbox, now=friday)
    await notifications.run(session_factory, settings, provider=outbox, now=friday + timedelta(days=3))
    told = len(outbox.sent)
    await notifications.run(session_factory, settings, provider=outbox, now=friday + timedelta(days=4, minutes=30))  # Tuesday
    assert len(outbox.sent) == told + 1 and "1 interviewer who still owes feedback" in outbox.sent[-1]["text"]
