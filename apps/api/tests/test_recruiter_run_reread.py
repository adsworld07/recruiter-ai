"""Recruiter run 2026-12-23, findings 39 and 49: reading someone again used to
withdraw the question I had drafted and never write another, because a draft
nobody was sent still counted as "already asked"."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, update

from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication
from recruiter_ai.infra.embeddings import EmbeddingGateway, FakeEmbeddingProvider

from tests.test_investigation_routing import run_investigation_scenario

JUDGED = {"candidate_function": "Software Engineering", "target_function": "Software Engineering", "function_match": "known_match",
          "function_reason": "OK", "judgments": [{"requirement_name": "Requirement 1", "state": "unknown", "reason": "Not stated",
                                                  "unknowns": [], "contradictions": []}]}
PLAN = {"investigate": True, "reason": "Need to know", "question": "Which services did you run yourself?"}


async def questions(session_factory, app_id) -> list[str]:
    async with session_factory() as session:
        return list((await session.execute(
            select(InvestigationCommunication.status).join(Investigation, Investigation.id == InvestigationCommunication.investigation_id)
            .where(Investigation.application_id == app_id).order_by(InvestigationCommunication.created_at))).scalars())


async def read_again(client, app, session_factory, app_id) -> None:
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.twin.runtime import process_candidate_job

    async with session_factory() as session:
        application = await session.get(CandidateApplication, app_id)
        goal = await session.get(HiringGoal, application.hiring_goal_id)
        goal.requirements_version += 1
        from recruiter_ai.domain.models.hiring import Requirement
        for r in (await session.execute(select(Requirement).where(Requirement.hiring_goal_id == goal.id))).scalars():
            r.version = goal.requirements_version
        (await session.execute(select(ResumeArtifact).where(ResumeArtifact.application_id == app_id))).scalar_one().parse_status = "success"
        await session.commit()
        goal_id = goal.id
    app.state.arq_pool = AsyncMock()
    out = (await client.post(f"/v1/hiring-goals/{goal_id}/re-evaluation")).json()
    assert out["queued"] == 1, out
    async with session_factory() as session:
        job = (await session.execute(select(CandidateProcessingJob).where(
            CandidateProcessingJob.application_id == app_id, CandidateProcessingJob.status == "queued"))).scalar_one()
        job.current_stage = "parsed"  # the file itself isn't in this test's storage
        await session.commit()
        job_id = job.id
    await process_candidate_job(session_factory, app.dependency_overrides[get_llm](),
                                EmbeddingGateway(provider=FakeEmbeddingProvider(), model="fake"), job_id, arq_pool=AsyncMock())


@pytest.mark.asyncio
async def test_reading_again_drafts_a_fresh_question(client, app, session_factory) -> None:
    _, app_id = await run_investigation_scenario(client, app, session_factory, JUDGED, PLAN)
    assert await questions(session_factory, app_id) == ["pending_approval"]
    await read_again(client, app, session_factory, app_id)
    assert await questions(session_factory, app_id) == ["declined", "pending_approval"]


@pytest.mark.asyncio
async def test_a_question_the_recruiter_chose_not_to_send_stays_unasked(client, app, session_factory) -> None:
    """D16: "Don't send" is final, also after a new read."""
    _, app_id = await run_investigation_scenario(client, app, session_factory, JUDGED, PLAN)
    comm = (await client.get(f"/v1/applications/{app_id}/screening-communications")).json()[0]
    assert (await client.post(f"/v1/applications/{app_id}/screening-communications/{comm['communication_id']}/decline")).status_code == 200
    async with session_factory() as session:
        for job in (await session.execute(select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == app_id))).scalars():
            job.status = "completed"
        await session.commit()
    await read_again(client, app, session_factory, app_id)
    assert await questions(session_factory, app_id) == ["declined"]


def test_one_answer_is_answered_in_plain_words() -> None:
    from recruiter_ai.agents.investigation import answered_words

    assert answered_words(1) == "They answered my screening question."
    assert answered_words(2) == "They answered 2 of my screening questions."


def test_the_next_step_says_when_an_answer_is_part_of_the_read() -> None:
    from datetime import UTC, datetime

    from recruiter_ai.domain.next_step import Facts, next_step

    now = datetime(2026, 12, 23, tzinfo=UTC)
    facts = {"now": now, "created_at": now, "role_open": True, "applied": True, "has_resume": True, "read_at": now}
    assert next_step(Facts(**facts, twin_lane="1", after_answer=True)).label == "Meets every must-have, with their answer to my question. Shortlist?"
    assert next_step(Facts(**facts, twin_lane="2", after_answer=True)).label == "The resume and their answer leave something open. Your call."
    assert next_step(Facts(**facts, twin_lane="1")).label == "Meets every must-have. Shortlist?"


@pytest.mark.asyncio
async def test_someone_read_before_the_list_changed_is_not_said_to_meet_it(client, session_factory) -> None:
    from tests.test_recruiter_control import _seed
    from tests.test_stale_reevaluation import _bump_criteria, _link_run
    from recruiter_ai.domain.models.attention import AttentionItem
    from recruiter_ai.domain.models.evidence import Decision

    s = await _seed(client, session_factory, "earlierlist")
    await _link_run(session_factory, s, version=1)
    async with session_factory() as session:
        (await session.get(Decision, s["twin_id"])).lane = "1"
        await session.execute(update(AttentionItem).where(AttentionItem.application_id == s["app_id"]).values(status="resolved"))
        await session.commit()
    url = f"/v1/applications/{s['app_id']}"
    assert (await client.get(url)).json()["next_step"]["label"] == "Meets every must-have. Shortlist?"
    await _bump_criteria(session_factory, s)
    step = (await client.get(url)).json()["next_step"]
    assert step["label"] == "Met every must-have on your earlier list. Read them again, or decide."
    assert (step["who"], step["kind"]) == ("you", "decide")
