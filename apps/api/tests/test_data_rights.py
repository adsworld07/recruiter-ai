"""G-15 (D5: India, DPDP Act): a person can get a copy of their data and have
it erased. Erasure stops every pending contact before scrubbing, leaves no
identifying text behind, and keeps a non-identifying skeleton."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from tests.conftest import register_user
from recruiter_ai.domain.erasure import ERASED, erase_candidate, export_candidate

REPO_ROOT = Path(__file__).resolve().parents[3]
NAME = "Priya Testcase"
EMAIL = "priya.testcase@example.com"
RESUME = f"""{NAME}
{EMAIL} | +91 98765 43210
Senior Software Engineer, Northwind Payments (2020 - present)
Built and operated Python (FastAPI) backend services handling card payments in production.
Designed PostgreSQL schemas and tuned slow queries, cutting p95 latency by 40%.
"""


async def _pipeline_candidate(settings, session_factory, tmp_path, monkeypatch):
    """A candidate who went through the whole pipeline (fake model)."""
    from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
    from recruiter_ai.llm.gateway import build_gateway
    from recruiter_ai.llm.providers.fake import FakeProvider

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from evals.twinlab.run import load_cases, run_case

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    quote = "Built and operated Python (FastAPI) backend services handling card payments in production."

    class Scripted(FakeProvider):
        async def complete_json(self, *, schema_name, **kwargs):
            outputs = {
                "ExtractResult": {
                    "candidate_name": NAME, "candidate_name_source_span": NAME,
                    "candidate_function_source_spans": [],
                    "spans": [{"requirement_key": "R1", "verbatim_text": quote, "proposed_state": "supported"}],
                },
                "JudgeResult": {"judgments": [], "function_match": "unknown", "function_reason": f"{NAME} is unclear."},
                "SynthesizeResult": {"decision_type": "promising", "reason": f"{NAME} looks strong.", "next_action": "x"},
                "PlanScreeningResult": {"purpose": "", "first_question": None, "reason": "x"},
            }
            return json.dumps(outputs.get(schema_name, {}))

    case = copy.deepcopy(load_cases(REPO_ROOT / "evals" / "cases" / "j0")["be-01-positive"])
    case["resume"] = RESUME
    llm = build_gateway(settings, {"gemini": Scripted("gemini", {})})
    record = await run_case(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), case, 1)
    assert record["error"] is None, record["error"]

    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication

    async with session_factory() as session:
        app = (await session.execute(
            select(CandidateApplication).order_by(CandidateApplication.created_at.desc()).limit(1)
        )).scalar_one()
        cand = await session.get(Candidate, app.candidate_id)
        cand.name, cand.email = NAME, EMAIL
        await session.commit()
        return app.organization_id, app.candidate_id, app.id, app.hiring_goal_id


async def _actor(session_factory, org_id):
    from recruiter_ai.domain.models.user import Membership

    async with session_factory() as session:
        return (await session.execute(select(Membership.user_id).where(Membership.organization_id == org_id))).scalars().first()


async def _pending_email(session_factory, org_id, app_id, goal_id):
    from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication

    async with session_factory() as session:
        inv = Investigation(
            id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id, application_id=app_id, twin_run_id=uuid4(),
            reason="Confirm PostgreSQL depth", question=f"{NAME}, how did you tune queries?", method="screening",
            status="planned",
        )
        session.add(inv)
        await session.flush()
        comm = InvestigationCommunication(
            id=uuid4(), investigation_id=inv.id, idempotency_key=uuid4().hex, secure_token_hash=uuid4().hex,
            status="approved", approved_recipient_email=EMAIL,
        )
        session.add(comm)
        await session.commit()
        return comm.id


async def test_erasure_stops_contact_and_leaves_no_identifying_text(settings, session_factory, tmp_path, monkeypatch) -> None:
    from recruiter_ai.communication.tasks import send_screening_email
    from recruiter_ai.domain.models.candidate import Candidate
    from recruiter_ai.domain.models.evidence import CandidateEvidence, ResumeArtifact, ResumeChunk, ResumeDocument
    from recruiter_ai.domain.models.investigation import InvestigationCommunication
    from recruiter_ai.infra.storage import delete_file, read_file

    org_id, cand_id, app_id, goal_id = await _pipeline_candidate(settings, session_factory, tmp_path, monkeypatch)
    comm_id = await _pending_email(session_factory, org_id, app_id, goal_id)
    # The recruiter asked the Twin about her by name.
    from recruiter_ai.domain.models.search_room import TwinConversation, TwinMessage

    async with session_factory() as session:
        conv = TwinConversation(id=uuid4(), organization_id=org_id, hiring_goal_id=goal_id,
                                user_id=await _actor(session_factory, org_id), message_count=2)
        session.add(conv)
        await session.flush()
        # Recruiters use first names; the column scan below must still find nothing.
        session.add(TwinMessage(organization_id=org_id, conversation_id=conv.id, role="user",
                                content="Is priya better than the others? Summarise PRIYA in one line."))
        session.add(TwinMessage(organization_id=org_id, conversation_id=conv.id, role="assistant",
                                content=f"{NAME} is the strongest so far.",
                                sources=[{"label": f"{NAME} · Evaluation", "type": "evaluation"}],
                                blocks=[{"type": "text", "content": f"{NAME} has run payments in production."}]))
        await session.commit()
    async with session_factory() as session:
        artifact = (await session.execute(select(ResumeArtifact).where(ResumeArtifact.candidate_id == cand_id))).scalar_one()
        key = artifact.s3_key
    assert read_file(key)  # the file exists before

    async with session_factory() as session:
        before = await export_candidate(session, organization_id=org_id, candidate_id=cand_id)
    assert before["candidate"]["email"] == EMAIL
    assert NAME in json.dumps(before) and "Python (FastAPI)" in json.dumps(before)

    deleted = []

    async def tracking_delete(k):
        deleted.append(k)
        await delete_file(k)

    actor = await _actor(session_factory, org_id)
    # A "Report a problem" message that names the person (audit 2026-12-13);
    # the every-text-column scan below proves it is scrubbed too.
    from recruiter_ai.domain.models.user import PilotFeedback

    async with session_factory() as session:
        session.add(PilotFeedback(
            organization_id=org_id, user_id=actor, message="Priya's resume shows twice",
            internal_note="Asked about Priya's duplicate",
        ))
        # D30: what Recruiter AI staff wrote about the workspace may quote the name too.
        from recruiter_ai.domain.models.platform import PlatformAuditEvent

        session.add(PlatformAuditEvent(
            actor_user_id=actor, action="workspace.account_updated", organization_id=org_id,
            reason="Call about Priya", details={"after": {"account_note": "Priya hire bonus"}},
        ))
        await session.commit()
    async with session_factory() as session:
        result = await erase_candidate(
            session, organization_id=org_id, candidate_id=cand_id, actor_user_id=actor, delete_file=tracking_delete
        )
        await session.commit()
    assert result.emails_stopped == 1 and result.files_deleted == 1 and deleted == [key]

    # Nothing can be sent any more: the send task refuses a non-approved email.
    async with session_factory() as session:
        comm = await session.get(InvestigationCommunication, comm_id)
        assert comm.status == "declined" and comm.approved_recipient_email is None
    sent = []
    monkeypatch.setattr("recruiter_ai.communication.tasks.send_email", lambda *a, **k: sent.append(a), raising=False)
    try:
        await send_screening_email({"session_factory": session_factory}, comm_id)
    except Exception:
        pass
    assert sent == []

    # The file is gone, and no row anywhere still holds the name, email or resume text.
    try:
        read_file(key)
        file_left = True
    except Exception:
        file_left = False
    assert not file_left
    async with session_factory() as session:
        cand = await session.get(Candidate, cand_id)
        assert cand.name is None and cand.email is None and cand.pii_cleared_at is not None
        assert (await session.execute(select(ResumeChunk).join(ResumeDocument, ResumeDocument.id == ResumeChunk.document_id)
                                      .where(ResumeDocument.candidate_id == cand_id))).first() is None
        quotes = (await session.execute(select(CandidateEvidence.verbatim_text).where(CandidateEvidence.application_id == app_id))).scalars().all()
        assert quotes and set(quotes) == {ERASED}
        after = await export_candidate(session, organization_id=org_id, candidate_id=cand_id)
    dumped = json.dumps(after)
    for leak in (NAME, "Priya", EMAIL, "Python (FastAPI)", "p95 latency", "+91 90000"):
        assert leak not in dumped, leak
    assert after["candidate"]["erased_at"] and after["applications"]  # the skeleton remains

    # Every text column in the database, checked directly.
    from sqlalchemy import text as sql

    async with session_factory() as session:
        cols = (await session.execute(sql(
            "select table_name, column_name from information_schema.columns where table_schema='public' "
            "and data_type in ('text','character varying','jsonb') and table_name <> 'alembic_version'"
        ))).all()
        for table, column in cols:
            hit = (await session.execute(sql(
                f'select 1 from "{table}" where organization_id = :org and "{column}"::text ilike :q limit 1'
            ), {"org": org_id, "q": "%Priya%"})).first() if table not in ("organizations",) and await _has_org(session, table) else None
            assert hit is None, f"{table}.{column} still names the person"

    # Erasing again is harmless.
    async with session_factory() as session:
        again = await erase_candidate(session, organization_id=org_id, candidate_id=cand_id, actor_user_id=actor, delete_file=tracking_delete)
        await session.commit()
    assert again.already_erased and again.files_deleted == 0


async def _has_org(session, table) -> bool:
    from sqlalchemy import text as sql

    return (await session.execute(sql(
        "select 1 from information_schema.columns where table_name=:t and column_name='organization_id'"
    ), {"t": table})).first() is not None


async def test_erasure_is_tenant_scoped(settings, session_factory, tmp_path, monkeypatch) -> None:
    import pytest

    from recruiter_ai.domain.erasure import CandidateNotFound

    _org_id, cand_id, _app, _goal = await _pipeline_candidate(settings, session_factory, tmp_path, monkeypatch)
    async with session_factory() as session:
        with pytest.raises(CandidateNotFound):
            await erase_candidate(session, organization_id=uuid4(), candidate_id=cand_id, actor_user_id=uuid4())
        with pytest.raises(CandidateNotFound):
            await export_candidate(session, organization_id=uuid4(), candidate_id=cand_id)


# ------------------------------------------------------------------ HTTP


async def test_only_an_admin_can_export_or_erase_and_erasure_needs_confirmation(app, client, session_factory) -> None:
    from httpx import ASGITransport, AsyncClient

    from recruiter_ai.domain.models.hiring import HiringGoal

    await register_user(client, email="admin@rightsco.example.com", organization_name="RightsCo")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})).json()["id"]
    async with session_factory() as session:
        (await session.get(HiringGoal, goal_id)).status = "published"
        await session.commit()
    created = await client.post(f"/v1/hiring-goals/{goal_id}/candidates", json={"name": NAME, "email": EMAIL})
    assert created.status_code == 201, created.text
    cand_id = created.json()["candidate_id"]

    res = await client.get(f"/v1/candidates/{cand_id}/export")
    assert res.status_code == 200 and EMAIL in res.text
    assert "attachment" in res.headers["content-disposition"]

    assert (await client.post(f"/v1/candidates/{cand_id}/erase", json={})).status_code == 400

    # A recruiter (not admin) is refused both.
    invite = (await client.post("/v1/team/invitations", json={"email": "rec@rightsco.example.com", "role": "recruiter"})).json()
    token = invite["invite_url"].rsplit("/", 1)[-1]
    member = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    assert (await member.post(f"/v1/invitations/{token}/accept", json={"name": "Rec", "password": "password123"})).status_code == 200
    assert (await member.get(f"/v1/candidates/{cand_id}/export")).status_code == 403
    assert (await member.post(f"/v1/candidates/{cand_id}/erase", json={"confirm": True})).status_code == 403

    res = await client.post(f"/v1/candidates/{cand_id}/erase", json={"confirm": True, "request_reference": "email 2026-12-04"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["applications"] == 1 and body["already_erased"] is False
    after = (await client.get(f"/v1/candidates/{cand_id}/export")).json()
    assert after["candidate"]["name"] is None and after["candidate"]["email"] is None

    # Another workspace cannot see or erase the person.
    other = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    await register_user(other, email="admin@elsewhere.example.com", organization_name="Elsewhere")
    assert (await other.get(f"/v1/candidates/{cand_id}/export")).status_code == 404
    assert (await other.post(f"/v1/candidates/{cand_id}/erase", json={"confirm": True})).status_code == 404


async def test_candidate_facing_pages_name_the_employer(client, session_factory) -> None:
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.public_job import PublicJob

    await register_user(client, email="admin@namedco.example.com", organization_name="NamedCo Payments")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})).json()["id"]
    async with session_factory() as session:
        goal = await session.get(HiringGoal, goal_id)
        goal.status = "published"
        session.add(PublicJob(
            id=uuid4(), organization_id=goal.organization_id, hiring_goal_id=goal.id, slug=f"named-{uuid4().hex[:6]}", public_token=uuid4().hex,
            public_title="Backend Engineer", public_description="x", status="published",
        ))
        await session.commit()
        slug = (await session.execute(select(PublicJob.slug).where(PublicJob.hiring_goal_id == goal.id))).scalar_one()
    res = await client.get(f"/v1/public/jobs/{slug}")
    assert res.status_code == 200, res.text
    assert res.json()["organization_name"] == "NamedCo Payments"
