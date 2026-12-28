"""One role from opening to close, over the API a recruiter's browser uses.

Only the model, the email provider and the clock are stood in for. At every
step Home's answer to "who is waiting on whom" must be the candidate list's and
the candidate page's answer too (`everywhere` checks all three).
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import UUID

from docx import Document
from sqlalchemy import select, update

from tests.conftest import register_user
from tests.test_candidate_journey import INTERVIEW, approve, fake_provider, future_slots, run_send
from tests.test_next_steps_api import decide, everywhere
from recruiter_ai.communication import feedback_tasks
from recruiter_ai.domain.enums import ProcessingJobStatus
from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import CandidateMessage, Interview
from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider
from recruiter_ai.llm.schemas import IdealCandidateCharacteristicLLM, IdealCandidateDraftResult
from recruiter_ai.twin.runtime import process_candidate_job

PYTHON_LINE = "Built and ran Python payment services in production for four years."
SQL_LINE = "Designed the PostgreSQL schemas behind the payments ledger."
RESUMES = {
    "Asha Testcase": ["Backend Software Engineer", PYTHON_LINE, SQL_LINE],
    "Bala Testcase": ["Backend Software Engineer", PYTHON_LINE],
}


def resume(name: str) -> bytes:
    doc = Document()
    for line in (name, *RESUMES[name]):
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class Reader(FakeProvider):
    """Reads what the résumé says: a line is evidence only for the skill it names."""

    async def complete_json(self, *, model, system, messages, json_schema, schema_name):
        text = json.dumps(messages, ensure_ascii=False, default=str) + system
        has = {"Python": PYTHON_LINE in text, "PostgreSQL": SQL_LINE in text}
        name = next((n for n in RESUMES if n in text), None)
        if schema_name == "ExtractResult":
            lines = {"Python": PYTHON_LINE, "PostgreSQL": SQL_LINE}
            return json.dumps({
                "candidate_name": name, "candidate_name_source_span": name,
                "candidate_function_source_spans": ["Backend Software Engineer"],
                "spans": [{"requirement_name": k, "verbatim_text": lines[k], "proposed_state": "supported"} for k, v in has.items() if v],
            })
        if schema_name == "JudgeResult":
            return json.dumps({
                "function_match": "known_match", "function_reason": "Same work.",
                "judgments": [{"requirement_name": k, "state": "supported" if v else "unknown", "reason": "From the resume.",
                               "unknowns": [], "contradictions": []} for k, v in has.items()],
            })
        if schema_name == "SynthesizeResult":
            return json.dumps({"decision_type": "promising", "reason": "Read the resume.", "next_action": "Decide."})
        return json.dumps({"investigate": False, "reason": "Nothing to ask."})


async def test_one_role_from_opening_to_close(client, session_factory, settings) -> None:
    llm = build_gateway(settings, {"gemini": Reader("gemini", {})})

    async def read_everyone() -> None:
        async with session_factory() as ss:
            jobs = (await ss.execute(select(CandidateProcessingJob.id).where(
                CandidateProcessingJob.status == ProcessingJobStatus.QUEUED.value))).scalars().all()
        assert jobs
        pool = type("Pool", (), {"enqueue_job": staticmethod(lambda *a, **k: _nothing())})()
        for job_id in jobs:
            await process_candidate_job(session_factory, llm, EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), job_id, arq_pool=pool)
            async with session_factory() as ss:
                job = await ss.get(CandidateProcessingJob, job_id)
                assert job.status == "completed", job.last_error_detail

    # ── Open the role ─────────────────────────────────────────────────────────
    user = await register_user(client, email="rina@walk.example.com", organization_name="Walk", name="Rina Recruiter")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "Payments backend."})).json()["id"]
    s = {"org_id": user["organization_id"], "goal_id": goal_id}
    async with session_factory() as ss:  # the conversation that gets here is covered by its own tests
        (await ss.get(HiringGoal, UUID(goal_id))).status = "job_drafted"
        await ss.commit()
    base = f"/v1/hiring-goals/{goal_id}"
    job = {"public_title": "Backend Engineer", "public_description": "Payments.", "location": "Bengaluru", "work_mode": "hybrid",
           "employment_type": "full_time", "pay": "₹30–40 lakh a year"}
    assert (await client.post(f"{base}/public-job/confirm", json=job)).status_code == 200
    scorecard = IdealCandidateDraftResult(narrative="Runs Python services.", characteristics=[IdealCandidateCharacteristicLLM(
        name="Python", description="Runs Python services in production.", importance="must_have", why_it_matters="The stack.", source="explicit")])
    with patch("recruiter_ai.intelligence.generate_job.synthesize_ideal_candidate", return_value=scorecard):
        assert (await client.post(f"{base}/ideal-candidate/draft")).status_code == 200
    assert (await client.post(f"{base}/ideal-candidate/confirm")).status_code == 200
    await client.put(f"{base}/function", json={"function_label": "Software Engineering"})
    live = await client.post(f"{base}/publish")
    assert live.status_code == 201, live.text
    slug = live.json()["public_job"]["slug"]
    page = (await client.get(f"/v1/public/jobs/{slug}")).json()
    assert (page["location"], page["work_mode"], page["pay"]) == ("Bengaluru", "hybrid", "₹30–40 lakh a year")

    # ── Plan the rounds, and approve what applicants hear (B-07, B-08) ────────
    plan = (await client.get(f"{base}/interview-plan")).json()
    assert plan["steps"] == [] and plan["suggested"]
    plan = await client.put(f"{base}/interview-plan", json={"steps": [{
        "name": "Technical", "duration_minutes": 45, "interviewer_name": "Dev Interviewer", "interviewer_email": "dev@example.com",
        "covers": [r["stable_id"] for r in plan["requirements"]]}]})
    assert plan.status_code == 200, plan.text
    [technical] = plan.json()["steps"]
    words = (await client.get(f"{base}/acknowledgement")).json()
    assert (await client.put(f"{base}/acknowledgement", json={"enabled": True, "subject": words["subject"], "body": words["body"]})).status_code == 200

    # ── Two people apply, and the Twin reads them ─────────────────────────────
    for name in RESUMES:
        res = await client.post(f"/v1/public/jobs/{slug}/apply", data={"name": name, "email": f"{name.split()[0].lower()}@example.com"},
                                files={"resume": (f"{name}.docx", resume(name), "application/octet-stream")})
        assert res.status_code == 201, res.text
    people = {a["candidate"]["name"]: a for a in (await client.get(f"{base}/applications")).json()}
    asha, bala = people["Asha Testcase"]["application_id"], people["Bala Testcase"]["application_id"]
    [ack] = (await client.get(f"/v1/applications/{asha}/messages")).json()
    assert ack["kind"] == "acknowledgement"
    assert "Hi Asha," in (await run_send(session_factory, ack["id"])).send_email.await_args.kwargs["text"]
    assert (await everywhere(client, s, asha))["next_step"]["who"] == "twin"
    await read_everyone()
    for app_id in (asha, bala):
        assert (await everywhere(client, s, app_id))["next_step"]["kind"] == "decide"

    # ── A must-have is added while the role is live; people are read again ────
    [python] = (await client.get(base)).json()["requirements"]
    res = await client.put(f"{base}/criteria", json={"criteria": [
        {"stable_id": python["stable_id"], "name": "Python", "description": python["description"], "importance": "must_have"},
        {"name": "PostgreSQL", "description": "Designs schemas.", "importance": "must_have"}]})
    assert res.status_code == 200, res.text
    stale = (await client.get(f"{base}/re-evaluation")).json()
    assert stale["stale_count"] == 2
    assert (await client.post(f"{base}/re-evaluation")).status_code in (200, 202)
    await read_everyone()
    assert (await client.get(f"{base}/re-evaluation")).json()["stale_count"] == 0
    assert (await everywhere(client, s, asha))["twin_lane"] == "1"
    # The résumé doesn't mention PostgreSQL. That is a question, not a "no" (FD-3).
    assert (await everywhere(client, s, bala))["twin_lane"] not in ("1", "3")

    # ── Interview: approved by the recruiter, picked by the candidate ─────────
    res = await client.post(f"{base}/decisions", json={"application_ids": [asha], "action": "advance", "reason": "Strong on both."})
    assert [d["application_id"] for d in res.json()["decided"]] == [asha]
    assert (await everywhere(client, s, asha))["next_step"]["who"] == "you"
    with patch("recruiter_ai.http.routes.role_reviews.ResendEmailProvider", return_value=(manager := fake_provider())):
        assert (await client.post(f"{base}/reviews", json={"name": "Mina", "email": "mina@example.com"})).status_code == 201
    shared = manager.send_email.await_args.kwargs["text"].split("/r/")[1].split()[0]
    [seen] = (await client.get(f"/v1/public/reviews/{shared}")).json()["people"]
    assert seen["application_id"] == asha and {r["verdict"] for r in seen["requirements"]} == {"shown"}
    assert (await client.post(f"/v1/public/reviews/{shared}/responses", json={"application_id": asha, "verdict": "yes"})).status_code == 200
    assert (await everywhere(client, s, asha))["next_step"]["kind"] == "schedule"  # an opinion, not a decision
    made = (await client.post(f"/v1/applications/{asha}/interviews", json={**INTERVIEW, "slots": future_slots(1), "plan_step": technical["id"]})).json()
    assert {m["kind"] for m in made["followups"]} == {"interview_confirmation", "interview_reminder"}
    approved = await client.post("/v1/messages/approve", json={"items": [
        {"message_id": m["id"], "recipient_email": m["recipient_email"], "content_hash": m["content_hash"]}
        for m in (made["invitation"], *made["followups"])]})
    assert approved.status_code == 200, approved.text
    mail = (await run_send(session_factory, made["invitation"]["id"])).send_email.await_args.kwargs
    assert mail["to_email"] == "asha@example.com"
    assert (await everywhere(client, s, asha))["next_step"]["who"] == "candidate"
    token = mail["text"].rsplit("/i/", 1)[1].split()[0]
    slot = (await client.get(f"/v1/i/{token}")).json()["slots"][0]["start"]
    assert (await client.post(f"/v1/i/{token}", json={"slot_start": slot})).status_code == 200
    later = {m["kind"]: m["id"] for m in made["followups"]}
    confirmed = (await run_send(session_factory, later["interview_confirmation"])).send_email.await_args.kwargs
    assert confirmed["to_email"] == "asha@example.com"

    # ── It ends; feedback is asked for and arrives without the recruiter ──────
    async with session_factory() as ss:
        iv = await ss.get(Interview, UUID(made["interview"]["id"]))
        now = datetime.now(iv.confirmed_start.tzinfo)
        await ss.execute(update(Interview).where(Interview.id == iv.id).values(confirmed_start=now - timedelta(minutes=50)))
        await ss.commit()
    provider = fake_provider()
    await feedback_tasks.run(session_factory, settings, provider=provider)
    assert provider.send_email.await_args.kwargs["to_email"] == "dev@example.com"
    assert (await everywhere(client, s, asha))["next_step"]["who"] == "interviewer"
    form = provider.send_email.await_args.kwargs["text"].split("/f/")[1].split()[0]
    asked = (await client.get(f"/v1/public/feedback/{form}")).json()["requirements"]
    assert {r["name"] for r in asked} == {"Python", "PostgreSQL"}
    res = await client.post(f"/v1/public/feedback/{form}", json={
        "recommendation": "recommend", "strengths": "Clear on failure modes.", "ratings": [{"requirement_id": r["id"], "name": r["name"], "rating": 4} for r in asked]})
    assert res.status_code == 201, res.text
    assert (await everywhere(client, s, asha))["next_step"]["who"] == "you"
    story = (await client.get(f"/v1/applications/{asha}/story")).json()
    assert {r["name"]: (r["verdict"], [x["interviewer"] for x in r["ratings"]]) for r in story["requirements"]} == {
        "Python": ("shown", ["Dev Interviewer"]), "PostgreSQL": ("shown", ["Dev Interviewer"])}

    # ── Hire one, decline the other, close the role ───────────────────────────
    for action in ("offer_made", "offer_accepted", "hired"):
        await decide(client, asha, action)
        await everywhere(client, s, asha)
    await decide(client, bala, "reject", "Asha was stronger.")
    check = (await client.get(f"{base}/close-check")).json()
    assert [e["kind"] for e in check["loose_ends"]] == ["not_told"]
    assert (await client.post(f"{base}/close", json={"outcome": "filled"})).status_code == 409
    closed = await client.post(f"{base}/close", json={"outcome": "filled", "acknowledge_loose_ends": True})
    assert closed.status_code == 200
    assert closed.json()["close_outcome"] == "filled" and [h["name"] for h in closed.json()["hired"]] == ["Asha Testcase"]
    assert (await client.get(f"/v1/public/jobs/{slug}")).json()["is_closed"] is True

    # The role is closed, but Bala isn't forgotten, and can still be told.
    assert (await everywhere(client, s, bala))["next_step"]["kind"] == "not_told"
    [role] = (await client.get("/v1/next-steps")).json()["roles"]
    assert role["not_told"] == 1
    draft = (await client.post(f"/v1/applications/{bala}/messages/rejection")).json()
    assert (await approve(client, draft)).status_code == 200
    assert (await run_send(session_factory, draft["id"])).send_email.await_args.kwargs["to_email"] == "bala@example.com"
    assert (await client.get(f"{base}/close-check")).json()["loose_ends"] == []
    home = (await client.get("/v1/next-steps")).json()
    assert home["people"] == [] and home["roles"][0]["not_told"] == 0 and home["roles"][0]["needs_you"] == 0

    # Every email to a candidate was approved by the recruiter.
    async with session_factory() as ss:
        sent = (await ss.execute(select(CandidateMessage).where(CandidateMessage.organization_id == UUID(s["org_id"])))).scalars().all()
    sent = [m for m in sent if m.status == "sent"]
    assert {m.recipient_email for m in sent} == {"asha@example.com", "bala@example.com"} and all(m.approved_at for m in sent)


async def _nothing() -> None:
    return None
