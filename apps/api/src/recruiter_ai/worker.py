import asyncio
import logging
from typing import Any
from uuid import UUID

from arq import Worker
from arq.connections import RedisSettings
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from recruiter_ai.infra import heartbeat
from recruiter_ai.infra.db import create_engine, create_session_factory
from recruiter_ai.infra.settings import assert_production_ready, get_settings
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.domain.models.candidate import CandidateProcessingJob

logger = logging.getLogger(__name__)

from recruiter_ai.infra.embeddings import (
    EmbeddingProviderNotConfigured, build_embedding_gateway, unconfigured_embedding_gateway,
)

async def startup(ctx: dict[str, Any]) -> None:
    from recruiter_ai.infra import logging as recruiter_ai_logging

    settings = get_settings()
    recruiter_ai_logging.configure_logging(settings.app_env)
    # G-18: the worker builds candidate-facing links; refuse unsafe production config.
    assert_production_ready(settings)
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    llm_gateway = build_gateway(settings, session_factory=session_factory)
    try:
        embedding_gateway = build_embedding_gateway(settings)
    except EmbeddingProviderNotConfigured:
        # Email, reminders and interviews need no AI key, so a local worker
        # still starts without one. Production refuses to.
        if settings.app_env == "production":
            raise
        logger.warning("No AI key is set: reading resumes and search will not work")
        embedding_gateway = unconfigured_embedding_gateway()
    
    ctx["engine"] = engine
    ctx["session_factory"] = session_factory
    ctx["llm_gateway"] = llm_gateway
    ctx["embedding_gateway"] = embedding_gateway
    if ctx.get("redis") is not None:
        await heartbeat.beat(ctx["redis"])
        ctx["heartbeat"] = asyncio.create_task(heartbeat.keep_beating(ctx["redis"]))
    logger.info("Worker started")


async def shutdown(ctx: dict[str, Any]) -> None:
    if (beating := ctx.get("heartbeat")) is not None:
        beating.cancel()
    # If startup failed before creating the engine, say nothing more: a
    # KeyError here used to hide the real startup error in the logs.
    engine: AsyncEngine | None = ctx.get("engine")
    if engine is not None:
        await engine.dispose()
    logger.info("Worker shutdown")


async def process_candidate(ctx: dict[str, Any], job_id: UUID) -> None:
    from recruiter_ai.twin.runtime import process_candidate_job
    
    session_factory = ctx["session_factory"]
    llm_gateway = ctx["llm_gateway"]
    embedding_gateway = ctx["embedding_gateway"]
    
    async with session_factory() as session:
        # Load job
        job = await session.get(CandidateProcessingJob, job_id)
        if not job:
            logger.error(f"Job {job_id} not found")
            return
            
    # Process job through the state machine
    arq_pool = ctx.get("redis")
    await process_candidate_job(session_factory, llm_gateway, embedding_gateway, job_id, arq_pool=arq_pool)


from recruiter_ai.communication.tasks import send_screening_email
from recruiter_ai.communication.message_tasks import (
    notify_interview_confirmed, notify_interview_ended, send_candidate_message, send_due_reminders,
)
from recruiter_ai.calendar.sync import reconcile_calendar_events, sync_interview_calendar
from arq import cron
from recruiter_ai.communication.inbound import read_inbound_email, requeue_lost_emails
from recruiter_ai.domain import retention
from recruiter_ai.domain.erasure_check import check_erased_people
from recruiter_ai.domain.erasure_log import sync_erasure_log
from recruiter_ai.intelligence.interview_brief import build_interview_brief, requeue_stuck_briefs
from recruiter_ai.twin.interview_rejudge import rejudge_from_interview
from recruiter_ai.infra.outbox import process_outbox_events
from recruiter_ai.domain.recovery import flag_unanswered_screenings, recover_stalled_candidate_jobs, requeue_stale_queued_jobs

async def poll_outbox(ctx: dict[str, Any]) -> None:
    session_factory = ctx["session_factory"]
    arq_pool = ctx.get("redis")
    await process_outbox_events(session_factory, arq_pool)

async def poll_stalled_jobs(ctx: dict[str, Any]) -> None:
    session_factory = ctx["session_factory"]
    await recover_stalled_candidate_jobs(session_factory)
    # G-08: jobs committed but never queued (queue down) or lost from the queue.
    if ctx.get("redis") is not None:
        await requeue_stale_queued_jobs(session_factory, ctx["redis"])

async def poll_unanswered_screenings(ctx: dict[str, Any]) -> None:
    await flag_unanswered_screenings(ctx["session_factory"])


async def send_notification_digests(ctx: dict[str, Any]) -> None:
    from recruiter_ai.communication import notifications

    await notifications.run(ctx["session_factory"], get_settings(), kind=notifications.DIGEST)


async def send_weekly_summaries(ctx: dict[str, Any]) -> None:
    from recruiter_ai.communication import notifications

    await notifications.run(ctx["session_factory"], get_settings(), kind=notifications.WEEKLY)


async def read_pay_from_older_resumes(ctx: dict[str, Any]) -> None:
    from recruiter_ai.domain import compensation

    await compensation.read_older_resumes(ctx["session_factory"])


async def ask_for_interview_feedback(ctx: dict[str, Any]) -> None:
    from recruiter_ai.communication import feedback_tasks

    await feedback_tasks.run(ctx["session_factory"], get_settings())


_worker_settings = get_settings()

class WorkerSettings:
    functions = [
        process_candidate, send_screening_email, send_candidate_message, notify_interview_confirmed, notify_interview_ended,
        sync_interview_calendar, build_interview_brief, rejudge_from_interview, read_inbound_email,
    ]
    cron_jobs = [
        cron(poll_outbox, second=set(range(0, 60, 5))),       # Run outbox every 5 seconds
        cron(poll_stalled_jobs, second=set(range(0, 60, 15))),  # Run stalled job recovery every 15 seconds
        cron(poll_unanswered_screenings, minute=set(range(0, 60, 10)), second={30}),  # every 10 minutes
        # Recruiter emails (Settings → Notifications): hourly digest, Monday summary (09:00 IST).
        cron(send_notification_digests, minute={5}, second={0}),
        cron(send_weekly_summaries, weekday=0, hour=3, minute={30}, second={0}),
        # B-04: ask interviewers for feedback when an interview ends; one reminder.
        cron(ask_for_interview_feedback, minute=set(range(2, 60, 10)), second={15}),
        # Pay and notice period from resumes read before those fields existed; nothing to do once caught up.
        cron(read_pay_from_older_resumes, minute=set(range(1, 60, 5)), second={35}),
        # B-06: approved interview reminders, a day before.
        cron(send_due_reminders, minute=set(range(4, 60, 5)), second={20}),
        # B-10: transcripts the queue lost, or that waited for tomorrow's AI limit.
        cron(requeue_stuck_briefs, minute=set(range(3, 60, 10)), second={40}),
        cron(requeue_lost_emails, minute=set(range(6, 60, 10)), second={50}),
        # People past the time the workspace chose to keep them; nightly (01:40 IST).
        cron(retention.run, name="erase_past_retention", hour=20, minute={10}, second={0}),
        # F13: the list of erasures kept outside the database, and this database, agree.
        cron(sync_erasure_log, name="sync_erasure_log", hour=20, minute={30}, second={0}),
        # F1: after the nightly erasures, look for anything still held about erased people.
        cron(check_erased_people, name="check_erased_people", hour=20, minute={40}, second={0}),
        # D28: calendar events still owed (retries after an uncertain or failed call).
        cron(reconcile_calendar_events, minute=set(range(0, 60, 5)), second={45}),
    ]
    on_startup = startup
    on_shutdown = shutdown
    # G-09: explicit limits. A whole pipeline run (several model calls) gets 15
    # minutes; ARQ's own try budget is above the runtime's MAX_JOB_ATTEMPTS (8)
    # so the runtime, not ARQ, decides when a job has failed.
    job_timeout = 900
    max_tries = 12
    redis_settings = RedisSettings(host=_worker_settings.redis_host, port=_worker_settings.redis_port)
