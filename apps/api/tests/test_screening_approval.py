"""T4 (G-04, G-26): recruiter approval gate for screening emails.

Covers: what the recruiter is shown, approval bound to question + recipient,
the send task as final gate, concurrency, queue failure and recovery, delivery
outcomes (sent / not sent / unconfirmed), decline, tenant isolation, the
screening-page gate and HTML escaping.
"""

from __future__ import annotations

import asyncio
import re
from contextlib import contextmanager
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pytest

from recruiter_ai.communication.screening_links import derive_screening_token, hash_screening_token
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from recruiter_ai.communication import tasks as tasks_module
from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider
from recruiter_ai.domain.enums import CommunicationStatus, InvestigationStatus, ScreeningSessionStatus
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.investigation import (
    Investigation,
    InvestigationCommunication,
    ScreeningQuestion,
    ScreeningSession,
)
from recruiter_ai.domain.models.twin_run import TwinRun

from tests.conftest import register_user

QUESTION = "Which production services were you personally accountable for?"
REASON = "Ownership of production services is not established by the resume."


class _Settings:
    resend_api_key = SecretStr("re_test_not_real")
    from_email = "noreply@example.com"
    app_url = "http://app.test"


@contextmanager
def provider(side_effect=None):
    """Patch settings + the provider call; yields the mock."""
    with patch.object(tasks_module, "get_settings", return_value=_Settings()):
        with patch.object(ResendEmailProvider, "send_screening_email", new=AsyncMock(side_effect=side_effect)) as mock:
            yield mock


async def _seed(client, session_factory, *, org: str, candidate_email: str | None = "asha.testcase@example.com") -> dict:
    """Registered recruiter + one application with a pending screening communication."""
    domain = "".join(ch for ch in org.lower() if ch.isalnum())
    user = await register_user(client, email=f"recruiter@{domain}.example.com", organization_name=org)
    org_id = UUID(user["organization_id"])
    goal_res = await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "Role."})
    goal_id = UUID(goal_res.json()["id"])
    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "published"
        await session.commit()
    cand_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates",
        json={"name": "Asha Testcase", "email": candidate_email or "placeholder@example.com"},
    )
    app_id = UUID(cand_res.json()["application_id"])
    cand_id = UUID(cand_res.json()["candidate_id"])

    async with session_factory() as session:
        if candidate_email is None:
            (await session.get(Candidate, cand_id)).email = None
        artifact = ResumeArtifact(
            id=uuid4(), organization_id=org_id, candidate_id=cand_id, application_id=app_id,
            s3_key="t4/none.pdf", content_sha256="1" * 64, file_name="r.pdf",
            mime_type="application/pdf", parse_status="success",
        )
        session.add(artifact)
        run = TwinRun(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id,
            status="completed", runtime_version="t", model_config_version="t", prompt_version="t",
            context_snapshot={},
        )
        session.add(run)
        await session.flush()
        job = CandidateProcessingJob(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id,
            resume_artifact_id=artifact.id, twin_run_id=run.id, status="waiting",
        )
        inv = Investigation(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id,
            twin_run_id=run.id, reason=REASON, question=QUESTION, method="screening",
            status=InvestigationStatus.WAITING.value,
        )
        session.add_all([job, inv])
        await session.flush()
        sess = ScreeningSession(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id,
            investigation_id=inv.id, twin_run_id=run.id, status=ScreeningSessionStatus.WAITING.value,
            purpose="Clarify ownership", max_questions=1,
        )
        session.add(sess)
        await session.flush()
        question = ScreeningQuestion(
            id=uuid4(), screening_session_id=sess.id, organization_id=org_id, application_id=app_id,
            question_index=0, question_text=QUESTION, reason=REASON,
        )
        comm_id = uuid4()
        comm = InvestigationCommunication(
            id=comm_id, investigation_id=inv.id, idempotency_key=f"{inv.id}-initial",
            secure_token_hash=hash_screening_token(derive_screening_token(comm_id)),
            status=CommunicationStatus.PENDING_APPROVAL.value,
        )
        session.add_all([question, comm])
        session.add(AttentionItem(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id,
            status="open", priority="attention", reason="screening_approval_required",
            context={"kind": "screening_approval", "communication_id": str(comm.id)},
        ))
        await session.commit()
        return {
            "org_id": org_id, "app_id": app_id, "cand_id": cand_id, "comm_id": comm.id,
            "inv_id": inv.id, "session_id": sess.id, "question_id": question.id, "job_id": job.id,
            "token": derive_screening_token(comm_id), "email": candidate_email,
        }


def _base(s: dict) -> str:
    return f"/v1/applications/{s['app_id']}/screening-communications"


async def _approve(client, s: dict, **override):
    body = {"recipient_email": s["email"], "question_id": str(s["question_id"])} | override
    return await client.post(f"{_base(s)}/{s['comm_id']}/approve", json=body)


async def _comm(session_factory, comm_id) -> InvestigationCommunication:
    async with session_factory() as session:
        return await session.get(InvestigationCommunication, comm_id)


async def _open_items(session_factory, app_id) -> list[AttentionItem]:
    async with session_factory() as session:
        return list((await session.execute(
            select(AttentionItem).where(AttentionItem.application_id == app_id, AttentionItem.status == "open")
        )).scalars().all())


# ------------------------------------------------------------------ display


async def test_listing_shows_exactly_what_would_be_sent(client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Show Org")
    res = await client.get(_base(s))
    assert res.status_code == 200
    [item] = res.json()
    assert item["candidate_name"] == "Asha Testcase"
    assert item["recipient_email"] == "asha.testcase@example.com"
    assert item["role_title"] == "Backend Engineer"
    assert item["question"] == QUESTION
    assert item["question_id"] == str(s["question_id"])
    assert item["reason"] == REASON
    assert item["delivery_state"] == "awaiting_approval"


# ------------------------------------------------------------------ final gate


@pytest.mark.parametrize("status", ["pending_approval", "prepared", "declined", "sent", "failed", "sending"])
async def test_send_task_refuses_everything_but_approved(client, session_factory, status) -> None:
    s = await _seed(client, session_factory, org=f"Gate {status}")
    async with session_factory() as session:
        (await session.get(InvestigationCommunication, s["comm_id"])).status = status
        await session.commit()
    with provider() as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        mock.assert_not_called()
    assert (await _comm(session_factory, s["comm_id"])).status == status


async def test_send_task_refuses_approved_status_without_recorded_approval(client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Forged Org")
    async with session_factory() as session:
        (await session.get(InvestigationCommunication, s["comm_id"])).status = "approved"  # no approver fields
        await session.commit()
    with provider() as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        mock.assert_not_called()


# ------------------------------------------------------------------ approval


async def test_approve_records_binding_queues_once_and_closes_item(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Approve Org")
    app.state.arq_pool = AsyncMock()
    res = await _approve(client, s)
    assert res.status_code == 200, res.text
    assert res.json()["queued"] is True
    comm = await _comm(session_factory, s["comm_id"])
    assert comm.status == "approved"
    assert comm.approved_by_user_id is not None and comm.approved_at is not None
    assert comm.approved_recipient_email == s["email"]
    assert comm.approved_question_id == s["question_id"]
    app.state.arq_pool.enqueue_job.assert_awaited_once()
    args, kwargs = app.state.arq_pool.enqueue_job.call_args
    assert args == ("send_screening_email", s["comm_id"])
    assert kwargs["_job_id"] == f"screening-email:{s['comm_id']}"
    assert await _open_items(session_factory, s["app_id"]) == []

    again = await _approve(client, s)
    assert again.status_code == 409
    app.state.arq_pool.enqueue_job.assert_awaited_once()


async def test_approve_refuses_when_recipient_or_question_changed_since_viewed(client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Stale Org")
    wrong_email = await _approve(client, s, recipient_email="someone.else@example.com")
    wrong_question = await _approve(client, s, question_id=str(uuid4()))
    assert wrong_email.status_code == 409 and wrong_question.status_code == 409
    assert (await _comm(session_factory, s["comm_id"])).status == "pending_approval"


async def test_approve_requires_an_email_address(client, session_factory) -> None:
    s = await _seed(client, session_factory, org="No Email Org", candidate_email=None)
    res = await client.post(
        f"{_base(s)}/{s['comm_id']}/approve",
        json={"recipient_email": "x@example.com", "question_id": str(s["question_id"])},
    )
    assert res.status_code == 422
    assert (await _comm(session_factory, s["comm_id"])).status == "pending_approval"


async def test_concurrent_approvals_only_one_succeeds(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Race Org")
    app.state.arq_pool = AsyncMock()
    results = await asyncio.gather(_approve(client, s), _approve(client, s))
    assert sorted(r.status_code for r in results) == [200, 409]
    app.state.arq_pool.enqueue_job.assert_awaited_once()


# ------------------------------------------------------------------ queue failure


async def test_queue_failure_keeps_approval_visible_and_recoverable(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Queue Down Org")
    app.state.arq_pool = AsyncMock()
    app.state.arq_pool.enqueue_job.side_effect = ConnectionError("redis down")
    res = await _approve(client, s)
    assert res.status_code == 200
    assert res.json()["queued"] is False
    comm = await _comm(session_factory, s["comm_id"])
    assert comm.status == "approved" and comm.approved_by_user_id is not None
    [item] = await _open_items(session_factory, s["app_id"])
    assert item.context["title"] == "Approved but not sent"
    assert (await client.get(_base(s))).json()[0]["delivery_state"] == "approved_not_sent"

    # Recovery: retry only re-queues; approval fields are unchanged.
    app.state.arq_pool = AsyncMock()
    retry = await client.post(f"{_base(s)}/{s['comm_id']}/send")
    assert retry.status_code == 200 and retry.json()["queued"] is True
    after = await _comm(session_factory, s["comm_id"])
    assert (after.approved_by_user_id, after.approved_at, after.approved_question_id, after.approved_recipient_email) == (
        comm.approved_by_user_id, comm.approved_at, comm.approved_question_id, comm.approved_recipient_email
    )
    assert await _open_items(session_factory, s["app_id"]) == []


async def test_retry_is_refused_for_unapproved_communication(client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Retry Unapproved Org")
    res = await client.post(f"{_base(s)}/{s['comm_id']}/send")
    assert res.status_code == 409


# ------------------------------------------------------------------ delivery outcomes


async def _approved(app, client, session_factory, org) -> dict:
    s = await _seed(client, session_factory, org=org)
    app.state.arq_pool = AsyncMock()
    assert (await _approve(client, s)).status_code == 200
    return s


async def test_send_success_is_final(app, client, session_factory) -> None:
    s = await _approved(app, client, session_factory, "Sent Org")
    with provider() as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])  # duplicate job
        mock.assert_awaited_once()
        kwargs = mock.call_args.kwargs
        assert kwargs["to_email"] == s["email"]
        assert kwargs["idempotency_key"] == f"{s['inv_id']}-initial"
    comm = await _comm(session_factory, s["comm_id"])
    assert comm.status == "sent" and comm.sent_at is not None
    async with session_factory() as session:
        assert (await session.get(CandidateApplication, s["app_id"])).waiting_for == "screening_response"
    assert (await client.post(f"{_base(s)}/{s['comm_id']}/send")).status_code == 409
    assert (await client.post(f"{_base(s)}/{s['comm_id']}/decline")).status_code == 409


async def test_confirmed_rejection_is_retryable(app, client, session_factory) -> None:
    s = await _approved(app, client, session_factory, "Rejected Org")
    with provider(side_effect=EmailNotSent("Email provider rejected the request (HTTP 422)")) as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        mock.assert_awaited_once()
    assert (await _comm(session_factory, s["comm_id"])).status == "failed"
    assert (await client.get(_base(s))).json()[0]["delivery_state"] == "not_sent"
    assert (await client.post(f"{_base(s)}/{s['comm_id']}/send")).status_code == 200
    with provider() as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        mock.assert_awaited_once()
    assert (await _comm(session_factory, s["comm_id"])).status == "sent"


async def test_uncertain_delivery_is_never_retried_without_a_recruiter_decision(app, client, session_factory) -> None:
    s = await _approved(app, client, session_factory, "Unconfirmed Org")
    with provider(side_effect=EmailDeliveryUncertain("No definite response (ReadTimeout)")) as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        # A duplicate or retried job must not call the provider again.
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        mock.assert_awaited_once()
    comm = await _comm(session_factory, s["comm_id"])
    assert comm.status == "sending"
    assert (await client.get(_base(s))).json()[0]["delivery_state"] == "unconfirmed"
    assert (await client.post(f"{_base(s)}/{s['comm_id']}/send")).status_code == 409
    assert (await client.post(f"{_base(s)}/{s['comm_id']}/decline")).status_code == 409

    # The recruiter decides: not sent -> retryable.
    res = await client.post(f"{_base(s)}/{s['comm_id']}/delivery-confirmation", json={"outcome": "not_sent"})
    assert res.status_code == 200 and res.json()["status"] == "failed"
    assert (await client.post(f"{_base(s)}/{s['comm_id']}/send")).status_code == 200


async def test_recruiter_can_confirm_an_unconfirmed_delivery_as_sent(app, client, session_factory) -> None:
    s = await _approved(app, client, session_factory, "Confirm Sent Org")
    with provider(side_effect=EmailDeliveryUncertain("HTTP 503")):
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
    res = await client.post(f"{_base(s)}/{s['comm_id']}/delivery-confirmation", json={"outcome": "sent"})
    assert res.status_code == 200 and res.json()["status"] == "sent"
    assert (await client.post(f"{_base(s)}/{s['comm_id']}/send")).status_code == 409


async def test_in_flight_send_cannot_be_manually_resolved(app, client, session_factory) -> None:
    s = await _approved(app, client, session_factory, "In Flight Org")
    from datetime import UTC, datetime

    async with session_factory() as session:
        comm = await session.get(InvestigationCommunication, s["comm_id"])
        comm.status = "sending"
        comm.error_detail = f"{tasks_module.SENDING_STARTED_PREFIX}{datetime.now(UTC).isoformat()}"
        await session.commit()
    assert (await client.get(_base(s))).json()[0]["delivery_state"] == "sending"
    res = await client.post(f"{_base(s)}/{s['comm_id']}/delivery-confirmation", json={"outcome": "not_sent"})
    assert res.status_code == 409


async def test_recipient_change_after_approval_blocks_send(app, client, session_factory) -> None:
    s = await _approved(app, client, session_factory, "Changed Email Org")
    async with session_factory() as session:
        (await session.get(Candidate, s["cand_id"])).email = "different.person@example.com"
        await session.commit()
    with provider() as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        mock.assert_not_called()
    comm = await _comm(session_factory, s["comm_id"])
    assert comm.status == "failed"
    assert "email changed after approval" in comm.error_detail
    # Retry cannot change the recipient; the task refuses again.
    assert (await client.post(f"{_base(s)}/{s['comm_id']}/send")).status_code == 200
    with provider() as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        mock.assert_not_called()


# ------------------------------------------------------------------ decline


async def test_decline_is_terminal_and_scoped_to_one_application(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Decline Org")
    async with session_factory() as session:
        job_before = (await session.get(CandidateProcessingJob, s["job_id"])).status

    res = await client.post(f"{_base(s)}/{s['comm_id']}/decline")
    assert res.status_code == 200
    # "Declined" read as the candidate declining; the button says "Don't send".
    assert res.json()["message"].startswith("Not sent.") and "Declined" not in res.json()["message"]
    comm = await _comm(session_factory, s["comm_id"])
    assert comm.status == "declined"
    assert comm.declined_by_user_id is not None and comm.declined_at is not None
    async with session_factory() as session:
        assert (await session.get(Investigation, s["inv_id"])).status == "cancelled"
        assert (await session.get(ScreeningSession, s["session_id"])).status == "cancelled"
        assert (await session.get(CandidateApplication, s["app_id"])).waiting_for == "recruiter"
        # The processing job is not completed or otherwise touched.
        assert (await session.get(CandidateProcessingJob, s["job_id"])).status == job_before
    assert await _open_items(session_factory, s["app_id"]) == []

    app.state.arq_pool = AsyncMock()
    assert (await _approve(client, s)).status_code == 409
    assert (await client.post(f"{_base(s)}/{s['comm_id']}/send")).status_code == 409
    assert (await client.post(f"{_base(s)}/{s['comm_id']}/decline")).status_code == 409
    app.state.arq_pool.enqueue_job.assert_not_called()
    with provider() as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        mock.assert_not_called()
    assert (await client.get(f"/v1/s/{s['token']}")).status_code == 404


async def test_decline_does_not_affect_other_applications(client, session_factory) -> None:
    s1 = await _seed(client, session_factory, org="Two Apps Org")
    # A second application in the same organization with its own pending question.
    s2 = await _seed_same_org(client, session_factory, s1)
    assert (await client.post(f"{_base(s1)}/{s1['comm_id']}/decline")).status_code == 200
    assert (await _comm(session_factory, s2["comm_id"])).status == "pending_approval"
    assert len(await _open_items(session_factory, s2["app_id"])) == 1
    async with session_factory() as session:
        assert (await session.get(Investigation, s2["inv_id"])).status == "waiting"


async def _seed_same_org(client, session_factory, s1: dict) -> dict:
    goal_res = await client.post("/v1/hiring-goals", json={"title": "Data Engineer", "description_raw": "Role."})
    goal_id = UUID(goal_res.json()["id"])
    async with session_factory() as session:
        (await session.get(HiringGoal, goal_id)).status = "published"
        await session.commit()
    cand_res = await client.post(
        f"/v1/hiring-goals/{goal_id}/candidates", json={"name": "Second Candidate", "email": "second@example.com"}
    )
    app_id = UUID(cand_res.json()["application_id"])
    org_id = s1["org_id"]
    async with session_factory() as session:
        run = TwinRun(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id, status="completed",
            runtime_version="t", model_config_version="t", prompt_version="t", context_snapshot={},
        )
        session.add(run)
        await session.flush()
        inv = Investigation(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id, twin_run_id=run.id,
            reason=REASON, question=QUESTION, method="screening", status="waiting",
        )
        session.add(inv)
        await session.flush()
        sess = ScreeningSession(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id,
            investigation_id=inv.id, twin_run_id=run.id, status="waiting", purpose="p", max_questions=1,
        )
        session.add(sess)
        await session.flush()
        comm = InvestigationCommunication(
            id=uuid4(), investigation_id=inv.id, idempotency_key=f"{inv.id}-initial",
            secure_token_hash=hash_screening_token(uuid4().hex), status="pending_approval",
        )
        session.add_all([
            ScreeningQuestion(
                id=uuid4(), screening_session_id=sess.id, organization_id=org_id, application_id=app_id,
                question_index=0, question_text=QUESTION, reason=REASON,
            ),
            comm,
            AttentionItem(
                id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id,
                status="open", priority="attention", reason="screening_approval_required",
                context={"communication_id": str(comm.id)},
            ),
        ])
        await session.commit()
    return {"app_id": app_id, "comm_id": comm.id, "inv_id": inv.id}


# ------------------------------------------------------------------ authorization


async def test_cross_tenant_access_is_404_and_changes_nothing(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Owner Org T4")
    await register_user(client, email="intruder@intruder.example.com", organization_name="Intruder Org T4")
    app.state.arq_pool = AsyncMock()
    assert (await client.get(_base(s))).status_code == 404
    for action, body in (
        ("approve", {"recipient_email": s["email"], "question_id": str(s["question_id"])}),
        ("send", None),
        ("decline", None),
        ("delivery-confirmation", {"outcome": "sent"}),
    ):
        res = await client.post(f"{_base(s)}/{s['comm_id']}/{action}", json=body)
        assert res.status_code == 404, (action, res.status_code)
    app.state.arq_pool.enqueue_job.assert_not_called()
    assert (await _comm(session_factory, s["comm_id"])).status == "pending_approval"


async def test_unauthenticated_requests_are_rejected(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Anon Org T4")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anonymous:
        assert (await anonymous.get(_base(s))).status_code == 401
        for action in ("approve", "send", "decline", "delivery-confirmation"):
            assert (await anonymous.post(f"{_base(s)}/{s['comm_id']}/{action}", json={})).status_code == 401


# ------------------------------------------------------------------ screening page gate


async def test_screening_link_works_only_after_release(app, client, session_factory) -> None:
    s = await _approved(app, client, session_factory, "Link Org")
    assert (await client.get(f"/v1/s/{s['token']}")).status_code == 404  # approved, not sent
    assert (await client.post(f"/v1/s/{s['token']}", json={"response_text": "x"})).status_code == 404
    with provider():
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
    assert (await client.get(f"/v1/s/{s['token']}")).status_code == 200


# ------------------------------------------------------------------ email content (G-26)


class _Capture:
    def __init__(self, response=None, exc=None):
        self.response, self.exc, self.calls = response, exc, []

    def __call__(self, *args, **kwargs):
        capture = self

        class _Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, headers=None, json=None):
                capture.calls.append({"url": url, "headers": headers, "json": json})
                if capture.exc:
                    raise capture.exc
                return capture.response

        return _Client()


def _response(status: int) -> httpx.Response:
    return httpx.Response(status, request=httpx.Request("POST", "https://api.resend.com/emails"))


async def test_email_html_is_escaped_and_carries_idempotency_key(monkeypatch) -> None:
    capture = _Capture(response=_response(200))
    monkeypatch.setattr(httpx, "AsyncClient", capture)
    await ResendEmailProvider(_Settings()).send_screening_email(
        to_email="c@example.com",
        candidate_name='<script>alert("x")</script> Smith',
        role_title='Engineer <img src=x onerror=alert(1)>',
        token="tok123",
        idempotency_key="inv-1-initial",
    )
    [call] = capture.calls
    html = call["json"]["html"]
    assert "<script>" not in html and "&lt;script&gt;" in html
    # The only image is our own mark in the footer.
    [image] = re.findall(r"<img[^>]*>", html)
    assert re.search(r' src="[^"]*/email/recruiter-ai-mark\.png"', image) and "onerror" not in image
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert call["headers"]["Idempotency-Key"] == "inv-1-initial"


@pytest.mark.parametrize(
    ("response", "exc", "expected"),
    [
        (_response(422), None, EmailNotSent),
        (_response(401), None, EmailNotSent),
        (_response(409), None, EmailDeliveryUncertain),
        (_response(500), None, EmailDeliveryUncertain),
        (None, httpx.ConnectError("refused"), EmailNotSent),
        (None, httpx.ReadTimeout("slow"), EmailDeliveryUncertain),
        (None, httpx.RemoteProtocolError("dropped"), EmailDeliveryUncertain),
    ],
)
async def test_provider_outcomes_are_classified(monkeypatch, response, exc, expected) -> None:
    monkeypatch.setattr(httpx, "AsyncClient", _Capture(response=response, exc=exc))
    with pytest.raises(expected):
        await ResendEmailProvider(_Settings()).send_screening_email(
            to_email="c@example.com", candidate_name="A B", role_title="R", token="t", idempotency_key="k"
        )


async def test_missing_api_key_is_not_sent() -> None:
    class _NoKey(_Settings):
        resend_api_key = None

    with pytest.raises(EmailNotSent):
        await ResendEmailProvider(_NoKey()).send_screening_email(
            to_email="c@example.com", candidate_name="A", role_title="R", token="t", idempotency_key="k"
        )


# ------------------------------------------------------------------ review follow-ups (F1, F2)


async def test_listing_distinguishes_queued_from_unsent(app, client, session_factory) -> None:
    from datetime import UTC, datetime, timedelta

    from recruiter_ai.domain.models.twin_run import TimelineEvent

    s = await _approved(app, client, session_factory, "Queued State Org")
    [item] = (await client.get(_base(s))).json()
    assert item["delivery_state"] == "queued"  # no retry offered while the worker should pick it up

    # A queue that never ran becomes recoverable after the in-flight window.
    async with session_factory() as session:
        events = (await session.execute(
            select(TimelineEvent).where(TimelineEvent.application_id == s["app_id"])
        )).scalars().all()
        for e in events:
            e.created_at = datetime.now(UTC) - timedelta(minutes=30)
        await session.commit()
    assert (await client.get(_base(s))).json()[0]["delivery_state"] == "approved_not_sent"


async def test_failed_requeue_reopens_the_recruiter_item(app, client, session_factory) -> None:
    s = await _approved(app, client, session_factory, "Requeue Fail Org")
    with provider(side_effect=EmailNotSent("HTTP 422")):
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
    assert await _open_items(session_factory, s["app_id"]) == []  # closed after the first queue

    app.state.arq_pool = AsyncMock()
    app.state.arq_pool.enqueue_job.side_effect = ConnectionError("redis down")
    res = await client.post(f"{_base(s)}/{s['comm_id']}/send")
    assert res.status_code == 200 and res.json()["queued"] is False
    [item] = await _open_items(session_factory, s["app_id"])
    assert item.context["title"] == "Approved but not sent"
    assert (await client.get(_base(s))).json()[0]["delivery_state"] == "approved_not_sent"


async def test_investigation_report_never_implies_contact_before_sending(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, org="Report Org")
    report = (await client.get(f"/v1/applications/{s['app_id']}/investigation-report")).json()
    assert report["turns"] == [{"question": QUESTION, "response": "", "answered_at": ""}]
    assert "has not been sent" in report["summary"]
    assert "completed" not in report["summary"].lower()

    assert (await client.post(f"{_base(s)}/{s['comm_id']}/decline")).status_code == 200
    report = (await client.get(f"/v1/applications/{s['app_id']}/investigation-report")).json()
    assert report["status"] == "cancelled"
    assert "not used" in report["summary"]


# ------------------------------------------------------------------ G-30 token hashing


async def test_token_is_never_stored_and_link_is_stable_across_retries(app, client, session_factory) -> None:
    """G-30: the DB keeps only a hash; the emailed token is derived, so a retry
    after an uncertain delivery sends the same link."""
    s = await _seed(client, session_factory, org="Hash Org")
    # Simulate a pre-G-30 row: its stored hash is of a random, never-sent token.
    async with session_factory() as session:
        (await session.get(InvestigationCommunication, s["comm_id"])).secure_token_hash = hash_screening_token("legacy-random")
        await session.commit()
    assert (await _approve(client, s)).status_code == 200
    with provider() as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        sent_token = mock.call_args.kwargs["token"]
    comm = await _comm(session_factory, s["comm_id"])
    assert sent_token == derive_screening_token(s["comm_id"])
    assert comm.secure_token_hash == hash_screening_token(sent_token)
    assert sent_token not in comm.secure_token_hash
    # The emailed link opens; the raw hash does not.
    assert (await client.get(f"/v1/s/{sent_token}")).status_code == 200
    assert (await client.get(f"/v1/s/{sent_token.upper()}")).status_code == 200  # click-tracker case changes
    assert (await client.get(f"/v1/s/{comm.secure_token_hash}")).status_code == 404
    assert derive_screening_token(s["comm_id"]) == sent_token  # deterministic for retries


async def test_screening_email_names_the_company_and_replies_reach_the_approver(app, client, session_factory) -> None:
    """D27: From shows the company; Reply-To is the recruiter who approved."""
    s = await _approved(app, client, session_factory, "Acme Labs")
    with provider() as mock:
        await tasks_module.send_screening_email({"session_factory": session_factory}, s["comm_id"])
        kwargs = mock.call_args.kwargs
    assert kwargs["from_name"] == "Acme Labs Hiring"
    assert kwargs["reply_to"] == "recruiter@acmelabs.example.com"
    assert kwargs["organization"] == "Acme Labs"
