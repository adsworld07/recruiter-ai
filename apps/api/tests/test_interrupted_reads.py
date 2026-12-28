"""F4 (CTO review 2026-12-23): a worker restart or a release failed every read in
progress, and the recruiter had to retry each person by hand.

Founder decision (2026-12-23): a first read that was interrupted is queued again
once, by itself. D13 still stands: nobody already judged is read again unasked."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from tests.safety_support import RESUME_LINES, ScriptedModel, add_person, docx_bytes, gateways, make_reading
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import CandidateProcessingJob
from recruiter_ai.domain.models.evidence import CandidateEvidence, Decision, ResumeChunk
from recruiter_ai.domain.models.twin_run import TwinRun
from recruiter_ai.twin.runtime import process_candidate_job
from recruiter_ai.worker import poll_stalled_jobs


class Queue:
    """Stands in for Redis: remembers what was queued."""

    def __init__(self) -> None:
        self.ids: list = []

    async def enqueue_job(self, name, job_id, *a, **k):
        self.ids.append(job_id)


class Stuck:
    """A model call that hangs the first time a task is asked, until released."""

    def __init__(self, task: str, times: int = 1) -> None:
        self.task, self.times = task, times
        self.reached, self.go = asyncio.Event(), asyncio.Event()

    async def __call__(self, name: str) -> None:
        if name == self.task and self.times > 0:
            self.times -= 1
            self.reached.set()
            await self.go.wait()


async def job_of(session_factory, job_id) -> CandidateProcessingJob:
    async with session_factory() as s:
        return await s.get(CandidateProcessingJob, job_id)


async def count(session_factory, model, *where) -> int:
    async with session_factory() as s:
        return await s.scalar(select(func.count()).select_from(model).where(*where))


async def start(session_factory, settings, r, stuck: Stuck):
    llm, emb = gateways(settings, ScriptedModel(stuck))
    task = asyncio.create_task(process_candidate_job(session_factory, llm, emb, r.job_id))
    await asyncio.wait_for(stuck.reached.wait(), 20)
    return task


async def stop(task) -> None:
    """What the worker does on a release: every job in progress is cancelled."""
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def finish(session_factory, settings, r) -> None:
    llm, emb = gateways(settings, ScriptedModel())
    await process_candidate_job(session_factory, llm, emb, r.job_id)


async def lapse(session_factory, job_id) -> None:
    async with session_factory() as s:
        await s.execute(update(CandidateProcessingJob).where(CandidateProcessingJob.id == job_id).values(
            lease_expires_at=datetime.now(UTC) - timedelta(minutes=1)))
        await s.commit()


@pytest.mark.parametrize("task", ["ExtractResult", "JudgeResult", "SynthesizeResult", "PlanScreeningResult"])
async def test_a_release_in_the_middle_of_a_first_read_loses_nothing(session_factory, settings, task) -> None:
    r = await make_reading(session_factory)
    await stop(await start(session_factory, settings, r, Stuck(task)))
    job = await job_of(session_factory, r.job_id)
    assert (job.status, job.lease_expires_at) == ("queued", None)

    await finish(session_factory, settings, r)
    job = await job_of(session_factory, r.job_id)
    assert job.status == "waiting" and job.attempts == 1  # a question waits for approval, as in any first read
    assert await count(session_factory, Decision, Decision.application_id == r.application_id) == 1
    assert await count(session_factory, TwinRun, TwinRun.application_id == r.application_id) == 1
    assert await count(session_factory, CandidateEvidence, CandidateEvidence.evidence_type == "requirement") == 1
    assert await count(session_factory, AttentionItem, AttentionItem.reason == "processing_failed") == 0


async def test_a_worker_that_dies_without_a_word_is_noticed_and_the_read_goes_on(session_factory, settings) -> None:
    r = await make_reading(session_factory)
    dead = await start(session_factory, settings, r, Stuck("JudgeResult"))
    await lapse(session_factory, r.job_id)
    queue = Queue()
    await poll_stalled_jobs({"session_factory": session_factory, "redis": queue})
    assert queue.ids == [r.job_id]
    await finish(session_factory, settings, r)
    assert (await job_of(session_factory, r.job_id)).status == "waiting"
    dead.cancel()
    await asyncio.gather(dead, return_exceptions=True)


async def test_only_once_then_the_recruiter_is_asked(session_factory, settings) -> None:
    r = await make_reading(session_factory)
    await stop(await start(session_factory, settings, r, Stuck("ExtractResult")))
    await stop(await start(session_factory, settings, r, Stuck("ExtractResult")))
    job = await job_of(session_factory, r.job_id)
    assert (job.status, job.last_error_code) == ("failed", "LEASE_EXPIRED")
    assert "interrupted" in job.last_error_detail
    assert await count(session_factory, AttentionItem, AttentionItem.reason == "processing_failed") == 1


async def test_someone_already_judged_is_not_read_again_by_itself(session_factory, settings) -> None:
    """D13: a re-evaluation the recruiter asked for stops as before; they decide."""
    r = await make_reading(session_factory)
    await finish(session_factory, settings, r)
    async with session_factory() as s:
        again = CandidateProcessingJob(
            id=uuid4(), organization_id=r.organization_id, hiring_goal_id=r.goal_id, application_id=r.application_id,
            resume_artifact_id=r.artifact_id, status="queued", current_stage="received")
        s.add(again)
        await s.commit()
        r.job_id = again.id
    await stop(await start(session_factory, settings, r, Stuck("ExtractResult")))
    assert (await job_of(session_factory, r.job_id)).status == "failed"


async def test_a_worker_that_wakes_up_late_writes_nothing(session_factory, settings) -> None:
    """The machine froze, someone else took over, then the first one carried on."""
    r = await make_reading(session_factory)
    first = Stuck("ExtractResult")
    late = await start(session_factory, settings, r, first)
    await lapse(session_factory, r.job_id)
    await poll_stalled_jobs({"session_factory": session_factory, "redis": Queue()})
    second = Stuck("ExtractResult")
    current = await start(session_factory, settings, r, second)

    first.go.set()
    await asyncio.wait_for(late, 20)
    assert await count(session_factory, CandidateEvidence, CandidateEvidence.application_id == r.application_id) == 0
    assert (await job_of(session_factory, r.job_id)).status == "running"  # still the second worker's

    second.go.set()
    await asyncio.wait_for(current, 20)
    assert (await job_of(session_factory, r.job_id)).status == "waiting"
    assert await count(session_factory, Decision, Decision.application_id == r.application_id) == 1


async def test_a_stop_while_the_resume_is_being_indexed_leaves_no_gap(session_factory, settings) -> None:
    """The text was saved but not yet searchable; the next go used to skip that."""
    r = await make_reading(session_factory)
    llm, emb = gateways(settings, ScriptedModel())
    reached = asyncio.Event()

    async def hang(*a, **k):
        reached.set()
        await asyncio.Event().wait()

    emb.embed_batch = hang
    task = asyncio.create_task(process_candidate_job(session_factory, llm, emb, r.job_id))
    await asyncio.wait_for(reached.wait(), 20)
    await stop(task)
    await finish(session_factory, settings, r)
    assert await count(session_factory, ResumeChunk) > 0
    assert await count(session_factory, ResumeChunk, ResumeChunk.embedding.is_(None)) == 0


async def test_a_restart_during_ten_reads_loses_none(session_factory, settings) -> None:
    r = await make_reading(session_factory)
    people = [r] + [await add_person(session_factory, r.organization_id, r.user_id, r.goal_id, r.requirement_id,
                                     content=docx_bytes([*RESUME_LINES, f"Ref {i}"])) for i in range(9)]
    tasks = [await start(session_factory, settings, p, Stuck("ExtractResult")) for p in people]
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for p in people:
        await finish(session_factory, settings, p)
    assert [(await job_of(session_factory, p.job_id)).status for p in people] == ["waiting"] * 10
    assert await count(session_factory, Decision) == 10
