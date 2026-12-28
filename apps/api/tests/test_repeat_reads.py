"""F3 (CTO review 2026-12-23): someone who was read more than once (a retry, a
new resume, changed criteria) has several reading jobs. Code that expected one
failed with a 500, and a candidate's screening answer was lost."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from tests.safety_support import Reading, ScriptedModel, docx_bytes, gateways, make_reading
from tests.test_d32_invitations import add_without_resume, setup
from recruiter_ai.communication.screening_links import derive_screening_token
from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision, ResumeArtifact
from recruiter_ai.domain.models.investigation import InvestigationCommunication, ScreeningResponse, ScreeningSession
from recruiter_ai.twin.runtime import process_candidate_job

ANSWER = "I ran Python at Contoso Data in production for five years."


@pytest.fixture(autouse=True)
def _uploads(tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))


async def _asked(settings, session_factory) -> tuple[Reading, str]:
    r = await make_reading(session_factory)
    llm, emb = gateways(settings, ScriptedModel())
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    async with session_factory() as session:
        comm = (await session.execute(select(InvestigationCommunication))).scalars().one()
        comm.status, comm.sent_at = "sent", datetime.now(UTC)
        await session.commit()
        return r, derive_screening_token(comm.id)


async def _another_job(session_factory, r: Reading, *, older: bool = False, **values) -> UUID:
    async with session_factory() as session:
        first = await session.get(CandidateProcessingJob, r.job_id)
        job = CandidateProcessingJob(
            id=uuid4(), organization_id=r.organization_id, hiring_goal_id=r.goal_id, application_id=r.application_id,
            resume_artifact_id=r.artifact_id, **{"status": "queued", "current_stage": "received", **values},
            created_at=first.created_at + (-1 if older else 1) * timedelta(minutes=5))
        session.add(job)
        await session.commit()
        return job.id


async def _state(session_factory, r: Reading):
    async with session_factory() as session:
        jobs = {j.id: j for j in (await session.execute(select(CandidateProcessingJob).where(
            CandidateProcessingJob.application_id == r.application_id))).scalars()}
        answers = (await session.execute(select(ScreeningResponse.response_text))).scalars().all()
        screening = (await session.execute(select(ScreeningSession))).scalars().one()
        quoted = (await session.execute(select(CandidateEvidence.id).where(CandidateEvidence.source_type == "screening"))).scalars().all()
    return jobs, answers, screening, quoted


async def test_an_answer_is_saved_and_read_after_a_repeat_read(client, app, settings, session_factory) -> None:
    r, token = await _asked(settings, session_factory)
    again = await _another_job(session_factory, r)
    llm, emb = gateways(settings, ScriptedModel(state="supported"))
    await process_candidate_job(session_factory, llm, emb, again)  # the repeat read is finished

    assert (await client.get(f"/v1/s/{token}")).status_code == 200
    res = await client.post(f"/v1/s/{token}", json={"response_text": ANSWER})
    assert res.status_code == 200, res.text
    jobs, answers, _, _ = await _state(session_factory, r)
    assert answers == [ANSWER]
    assert (jobs[again].status, jobs[again].current_stage) == ("queued", "evaluating_response")
    assert jobs[r.job_id].status == "completed"  # the first reading waits for nothing any more

    await process_candidate_job(session_factory, llm, emb, again)
    jobs, _, screening, quoted = await _state(session_factory, r)
    assert jobs[again].status == "completed" and screening.status == "complete" and quoted


async def test_an_answer_that_arrives_during_a_repeat_read_is_read_when_it_ends(client, app, settings, session_factory) -> None:
    """Waking that job would have thrown away the read in progress."""
    r, token = await _asked(settings, session_factory)
    again = await _another_job(session_factory, r)
    sent = []

    async def during(schema_name: str) -> None:
        if schema_name == "JudgeResult" and not sent:
            sent.append(await client.post(f"/v1/s/{token}", json={"response_text": ANSWER}))
            jobs, _, _, _ = await _state(session_factory, r)
            assert (jobs[again].status, jobs[again].current_stage) == ("running", "judging")

    model = ScriptedModel(during, state="supported")
    llm, emb = gateways(settings, model)
    await process_candidate_job(session_factory, llm, emb, again)
    assert sent[0].status_code == 200, sent[0].text
    jobs, answers, screening, quoted = await _state(session_factory, r)
    assert answers == [ANSWER] and "ExtractScreeningEvidenceResult" in model.calls
    assert jobs[again].status == "completed" and screening.status == "complete" and quoted
    async with session_factory() as session:
        assert (await session.get(CandidateApplication, r.application_id)).current_decision_id is not None
        assert (await session.execute(select(Decision.id))).scalars().all()


async def test_an_answer_is_read_by_the_newest_job_that_read_the_resume(client, app, settings, session_factory) -> None:
    """A newer job that never got as far as reading has nothing to judge the answer against."""
    r, token = await _asked(settings, session_factory)
    failed = await _another_job(session_factory, r, status="failed")
    res = await client.post(f"/v1/s/{token}", json={"response_text": ANSWER})
    assert res.status_code == 200, res.text
    jobs, answers, _, _ = await _state(session_factory, r)
    assert answers == [ANSWER] and jobs[failed].status == "failed"
    assert (jobs[r.job_id].status, jobs[r.job_id].current_stage) == ("queued", "evaluating_response")


async def _old_file(session, app: CandidateApplication) -> UUID:
    art = ResumeArtifact(id=uuid4(), organization_id=app.organization_id, candidate_id=app.candidate_id, application_id=app.id,
                         s3_key="old", content_sha256="0" * 64, mime_type="application/pdf", parse_status="success")
    session.add(art)
    await session.flush()
    return art.id


async def test_a_repeated_import_is_a_replay_after_a_repeat_read(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    first = await add_without_resume(client, ctx, idempotency_key="sourcing_linkedin_twice-read")
    async with session_factory() as session:
        app = await session.get(CandidateApplication, UUID(first["application_id"]))
        old = await _old_file(session, app)
        jobs = [CandidateProcessingJob(
            id=uuid4(), resume_artifact_id=old, organization_id=app.organization_id, hiring_goal_id=app.hiring_goal_id, application_id=app.id,
            status="completed", current_stage="completed", created_at=datetime.now(UTC) - timedelta(minutes=m)) for m in (9, 3, 6)]
        session.add_all(jobs)
        await session.commit()
    again = await add_without_resume(client, ctx, idempotency_key="sourcing_linkedin_twice-read")
    assert again["application_id"] == first["application_id"]
    assert again["job_id"] == str(jobs[1].id)  # the newest


async def test_applying_after_repeat_reads_keeps_the_new_resume(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    app_id = UUID((await add_without_resume(client, ctx, candidate_email="asha@example.com"))["application_id"])
    async with session_factory() as session:
        app = await session.get(CandidateApplication, app_id)
        old = await _old_file(session, app)
        session.add_all([CandidateProcessingJob(
            id=uuid4(), resume_artifact_id=old, organization_id=app.organization_id, hiring_goal_id=app.hiring_goal_id, application_id=app.id,
            status="completed", current_stage="completed") for _ in range(2)])
        await session.commit()
    cv = docx_bytes(["Asha Synthetic", "Built Python services at Northwind for five years."])
    res = await client.post(
        f"/v1/public/jobs/{ctx['slug']}/apply", data={"name": "Asha Synthetic", "email": "asha@example.com"},
        files={"resume": ("cv.docx", io.BytesIO(cv), "application/octet-stream")})
    assert res.status_code == 201, res.text
    async with session_factory() as session:
        artifact = (await session.execute(select(ResumeArtifact).where(ResumeArtifact.application_id == app_id, ResumeArtifact.s3_key != "old"))).scalars().one()
        job = (await session.execute(select(CandidateProcessingJob).where(
            CandidateProcessingJob.resume_artifact_id == artifact.id))).scalars().one()
    assert job.status == "queued"


async def test_uploading_the_same_file_after_a_retry_says_it_is_here(client, session_factory) -> None:
    ctx = await setup(client, session_factory)
    app_id = (await add_without_resume(client, ctx))["application_id"]
    cv = docx_bytes(["Asha Synthetic", "Built Python services at Northwind for five years."])

    async def upload():
        return await client.post(f"/v1/applications/{app_id}/resume", headers=ctx["headers"], files={"file": ("cv.docx", io.BytesIO(cv))})

    first = (await upload()).json()
    async with session_factory() as session:
        job = await session.get(CandidateProcessingJob, UUID(first["processing_job_id"]))
        retry = CandidateProcessingJob(
            id=uuid4(), organization_id=job.organization_id, hiring_goal_id=job.hiring_goal_id, application_id=job.application_id,
            resume_artifact_id=job.resume_artifact_id, status="completed", current_stage="completed",
            created_at=job.created_at + timedelta(minutes=1))
        session.add(retry)
        await session.commit()
    res = await upload()
    assert res.status_code == 200, res.text
    assert res.json()["already_here"] is True and res.json()["processing_job_id"] == str(retry.id)


async def test_an_answer_is_not_forgotten_when_the_new_resume_cannot_be_read(client, app, settings, session_factory) -> None:
    from tests.hostile_files import damaged_pdf
    from recruiter_ai.domain.recovery import requeue_stale_queued_jobs
    from recruiter_ai.infra.storage import store_file

    r, token = await _asked(settings, session_factory)
    async with session_factory() as session:
        app_row = await session.get(CandidateApplication, r.application_id)
        art = ResumeArtifact(id=uuid4(), organization_id=r.organization_id, candidate_id=app_row.candidate_id, application_id=app_row.id,
                             s3_key=await store_file("d" * 64, damaged_pdf(), organization_id=r.organization_id),
                             content_sha256="d" * 64, mime_type="application/pdf", parse_status="pending")
        session.add(art)
        await session.commit()
    newer = await _another_job(session_factory, r)
    async with session_factory() as session:
        (await session.get(CandidateProcessingJob, newer)).resume_artifact_id = art.id
        await session.commit()
    assert (await client.post(f"/v1/s/{token}", json={"response_text": ANSWER})).status_code == 200  # the newer job is waiting to start
    llm, emb = gateways(settings, ScriptedModel(state="supported"))
    await process_candidate_job(session_factory, llm, emb, newer)
    jobs, _, _, _ = await _state(session_factory, r)
    assert jobs[newer].last_error_code == "UNREADABLE_RESUME"
    assert (jobs[r.job_id].status, jobs[r.job_id].current_stage) == ("queued", "evaluating_response")

    class Queue:
        jobs: list = []

        async def enqueue_job(self, name, job_id, **kw):
            self.jobs.append(job_id)
            return object()

    await requeue_stale_queued_jobs(session_factory, Queue())
    assert Queue.jobs == [r.job_id]


@pytest.mark.parametrize(("quoted", "says_so"), [("I ran Python at Contoso Data", True), ("I invented Python", False)])
async def test_the_timeline_claims_evidence_only_when_there_is_some(client, settings, session_factory, quoted, says_so) -> None:
    """Found on the running stack: an answer nothing could be quoted from was
    recorded as "I took verified evidence from their answer"."""
    import json

    from recruiter_ai.domain.models.twin_run import TimelineEvent

    r, token = await _asked(settings, session_factory)
    assert (await client.post(f"/v1/s/{token}", json={"response_text": ANSWER})).status_code == 200

    class Quoting(ScriptedModel):
        async def complete_json(self, *, schema_name, **kwargs):
            reply = json.loads(await super().complete_json(schema_name=schema_name, **kwargs))
            for span in reply.get("evidence_spans", []):
                span["verbatim_text"] = quoted
            return json.dumps(reply)

    llm, emb = gateways(settings, Quoting(state="supported"))
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    _, _, _, stored = await _state(session_factory, r)
    async with session_factory() as session:
        whys = (await session.execute(select(TimelineEvent.why).where(TimelineEvent.application_id == r.application_id))).scalars().all()
    assert bool(stored) is says_so
    assert ("I took verified evidence from their answer." in whys) is says_so
