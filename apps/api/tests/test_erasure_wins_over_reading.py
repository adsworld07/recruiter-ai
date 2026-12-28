"""F1 (CTO review 2026-12-23): erasing someone while their resume is being read
used to bring them back, because the running read wrote its result afterwards.
The person is erased in the middle of every step; nothing of them may remain."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from tests.safety_support import (
    NAME, Reading, ScriptedModel, docx_bytes, erase, gateways, make_reading, traces_left,
)
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.investigation import InvestigationCommunication, ScreeningQuestion, ScreeningResponse, ScreeningSession
from recruiter_ai.twin.runtime import process_candidate_job

ANSWER = f"I ran Python at Contoso Data, {NAME}"


@pytest.fixture(autouse=True)
def _uploads(tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))


async def _assert_gone(session_factory, r: Reading) -> None:
    async with session_factory() as session:
        cand = await session.get(Candidate, r.candidate_id)
        jobs = (await session.execute(select(CandidateProcessingJob).where(
            CandidateProcessingJob.application_id == r.application_id))).scalars().all()
        open_items = (await session.execute(select(AttentionItem).where(
            AttentionItem.application_id == r.application_id, AttentionItem.status == "open"))).scalars().all()
    left = await traces_left(session_factory)
    assert left == [], f"came back after erasure: {left}"
    assert cand.pii_cleared_at is not None and cand.name is None and cand.email is None and cand.email_hash is None
    assert {j.status for j in jobs} == {"cancelled"}, [(j.status, j.last_error_code) for j in jobs]
    assert open_items == []  # nobody is asked about someone who no longer exists


async def test_erasing_after_a_finished_read_leaves_no_trace(settings, session_factory) -> None:
    r = await make_reading(session_factory)
    llm, emb = gateways(settings, ScriptedModel())
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    assert await traces_left(session_factory)  # the read did store them
    await erase(session_factory, r)
    await _assert_gone(session_factory, r)


@pytest.mark.parametrize("step", ["ExtractResult", "JudgeResult", "SynthesizeResult", "PlanScreeningResult"])
async def test_erased_while_the_model_is_reading(settings, session_factory, step) -> None:
    r = await make_reading(session_factory)
    erased = []

    async def during(schema_name: str) -> None:
        if schema_name == step and not erased:
            erased.append(step)
            await erase(session_factory, r)

    llm, emb = gateways(settings, ScriptedModel(during))
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    assert erased == [step]
    await _assert_gone(session_factory, r)


async def test_erased_during_the_second_opinion(settings, session_factory) -> None:
    """A negative reading gets a second call, made while the write is being prepared."""
    r = await make_reading(session_factory, content=docx_bytes(
        [NAME, "Backend Engineer, Contoso Data", "I have never used Python at Contoso Data in any job."]))
    erased = []

    async def during(schema_name: str) -> None:
        if schema_name not in ("ExtractResult", "JudgeResult", "SynthesizeResult", "PlanScreeningResult") and not erased:
            erased.append(schema_name)
            await erase(session_factory, r)

    model = ScriptedModel(during, state="absent")
    original = model.complete_json

    async def quoting(*, schema_name, **kw):
        return (await original(schema_name=schema_name, **kw)).replace(
            "Built Python payment services at Contoso Data in production for five years.",
            "I have never used Python at Contoso Data in any job.").replace('"partially_supported"', '"absent"')

    model.complete_json = quoting
    llm, emb = gateways(settings, model)
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    if not erased:
        pytest.skip(f"no second reading was asked for: {model.calls}")
    await _assert_gone(session_factory, r)


async def test_erased_while_the_file_is_being_opened(settings, session_factory, monkeypatch) -> None:
    import recruiter_ai.twin.runtime as runtime

    r = await make_reading(session_factory)
    read = runtime.read_file
    loop = asyncio.get_running_loop()

    def slow(key):
        content = read(key)
        # Erase to completion on another connection before the text comes back.
        import threading

        from recruiter_ai.infra.db import create_engine, create_session_factory

        def go():
            async def run():
                engine = create_engine(settings, null_pool=True)
                await erase(create_session_factory(engine), r)
                await engine.dispose()
            asyncio.run(run())

        t = threading.Thread(target=go)
        t.start()
        t.join()
        return content

    assert loop
    monkeypatch.setattr(runtime, "read_file", slow)
    llm, emb = gateways(settings, ScriptedModel())
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    await _assert_gone(session_factory, r)


async def _asked(settings, session_factory) -> Reading:
    """Read, and a screening question sent; the candidate has not answered."""
    r = await make_reading(session_factory)
    llm, emb = gateways(settings, ScriptedModel())
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    async with session_factory() as session:
        comm = (await session.execute(select(InvestigationCommunication))).scalars().one()
        comm.status, comm.sent_at = "sent", datetime.now(UTC)
        await session.commit()
    return r


async def _answer(session_factory, r: Reading) -> None:
    async with session_factory() as session:
        s = (await session.execute(select(ScreeningSession).where(ScreeningSession.application_id == r.application_id))).scalar_one()
        q = (await session.execute(select(ScreeningQuestion).where(ScreeningQuestion.screening_session_id == s.id))).scalar_one()
        session.add(ScreeningResponse(id=uuid4(), screening_question_id=q.id, screening_session_id=s.id,
                                      organization_id=r.organization_id, application_id=r.application_id, response_text=ANSWER))
        s.status = "active"
        job = await session.get(CandidateProcessingJob, r.job_id)
        job.status, job.current_stage = "queued", "evaluating_response"
        await session.commit()


@pytest.mark.parametrize("step", ["ExtractScreeningEvidenceResult", "JudgeResult", "SynthesizeResult"])
async def test_erased_while_a_screening_answer_is_read(settings, session_factory, step) -> None:
    r = await _asked(settings, session_factory)
    await _answer(session_factory, r)
    erased = []

    async def during(schema_name: str) -> None:
        if schema_name == step and not erased:
            erased.append(step)
            await erase(session_factory, r)

    llm, emb = gateways(settings, ScriptedModel(during))
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    assert erased == [step]
    await _assert_gone(session_factory, r)


async def test_an_erased_persons_screening_link_takes_no_answer(client, app, settings, session_factory) -> None:
    from recruiter_ai.communication.screening_links import derive_screening_token

    r = await _asked(settings, session_factory)
    async with session_factory() as session:
        comm = (await session.execute(select(InvestigationCommunication))).scalars().one()
        token = derive_screening_token(comm.id)
    assert (await client.get(f"/v1/s/{token}")).status_code == 200
    await erase(session_factory, r)
    assert (await client.get(f"/v1/s/{token}")).status_code == 404
    res = await client.post(f"/v1/s/{token}", json={"response_text": ANSWER})
    assert res.status_code == 404, res.text
    await _assert_gone(session_factory, r)


async def test_a_failing_read_does_not_reopen_an_erased_person(settings, session_factory) -> None:
    """The error path used to mark the cancelled job failed and ask the recruiter to retry it."""
    r = await make_reading(session_factory)

    async def during(schema_name: str) -> None:
        await erase(session_factory, r)
        raise ValueError(f"model answered about {NAME}")

    llm, emb = gateways(settings, ScriptedModel(during))
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    await _assert_gone(session_factory, r)


async def test_erasure_waits_for_a_write_in_progress_and_then_clears_it(session_factory) -> None:
    """A write that has started but not committed is invisible to erasure; it
    must wait for it rather than miss it."""
    from recruiter_ai.domain.models.evidence import CandidateEvidence

    r = await make_reading(session_factory)
    async with session_factory() as writer:
        writer.add(CandidateEvidence(
            id=uuid4(), organization_id=r.organization_id, application_id=r.application_id, requirement_id=r.requirement_id,
            evidence_type="requirement", source_type="resume", source_id=r.artifact_id, source_locator={}, state="supported", extraction_version="t", verifier_version="t",
            verbatim_text="Contoso Data", verified=True))
        await writer.flush()
        erasing = asyncio.create_task(erase(session_factory, r))
        await asyncio.sleep(0.3)
        await writer.commit()
    await asyncio.wait_for(erasing, 10)
    async with session_factory() as session:
        left = (await session.execute(select(CandidateEvidence.verbatim_text).where(
            CandidateEvidence.application_id == r.application_id))).scalars().all()
        assert (await session.get(CandidateApplication, r.application_id)) is not None
    assert left == ["[erased]"]


async def _chat(session_factory, r: Reading, *messages: dict) -> list:
    from recruiter_ai.domain.models.search_room import TwinConversation, TwinMessage

    async with session_factory() as session:
        c = TwinConversation(id=uuid4(), organization_id=r.organization_id, hiring_goal_id=r.goal_id, user_id=r.user_id,
                             title=f"What did {NAME.split()[0]} do?")
        session.add(c)
        await session.flush()
        rows = [TwinMessage(id=uuid4(), organization_id=r.organization_id, conversation_id=c.id, **m) for m in messages]
        session.add_all(rows)
        await session.commit()
        return [m.id for m in rows]


async def test_the_chat_keeps_no_card_quote_or_title_about_an_erased_person(settings, session_factory) -> None:
    """Cards quote the resume without repeating the name in the message text, so
    looking for the name in the text alone left the quotes behind."""
    from recruiter_ai.domain.models.search_room import TwinMessage

    r = await make_reading(session_factory)
    llm, emb = gateways(settings, ScriptedModel())
    await process_candidate_job(session_factory, llm, emb, r.job_id)
    other = {"type": "candidate_card", "candidate_id": str(uuid4()), "application_id": str(uuid4()), "name": "Omar Else",
             "summary": "Runs payments"}
    card = {"type": "candidate_card", "candidate_id": str(r.candidate_id), "application_id": str(r.application_id),
            "name": NAME, "summary": "Built Python at Contoso Data"}
    mine, mixed = await _chat(
        session_factory, r,
        {"role": "assistant", "content": "They built payment services at Contoso Data.", "blocks": [
            {"type": "text", "content": "They built payment services at Contoso Data."},
            {"type": "evidence", "candidate_name": NAME, "items": [{"text": "Built Python at Contoso Data", "state": "supported"}]}],
         "sources": [{"label": f"{NAME} · Resume", "type": "resume", "id": str(r.application_id)}],
         "tool_calls": {"calls": [], "focus": {"kind": "people", "candidate_ids": [str(r.candidate_id)], "names": [NAME]}}},
        {"role": "assistant", "content": "Two people.", "blocks": [
            {"type": "candidate_list", "title": None, "candidates": [card, other], "total": 2}], "sources": []})
    await erase(session_factory, r)
    await _assert_gone(session_factory, r)
    async with session_factory() as session:
        kept = (await session.get(TwinMessage, mixed)).blocks
        assert (await session.get(TwinMessage, mine)).content == "[erased]"
    assert kept[0]["candidates"] == [other]  # nobody else's card is touched


async def test_an_answer_written_during_the_erasure_is_not_kept(client, app, settings, session_factory, monkeypatch) -> None:
    """A Twin answer composed before the erasure and saved after it named the person again."""
    from tests.conftest import register_user
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.search_room import TwinMessage
    from recruiter_ai.domain.models.user import User
    from recruiter_ai.twin.search_room import engine

    await register_user(client, email="chat@example.com", organization_name="Chat Org")
    goal = (await client.post("/v1/hiring-goals", json={"title": "Engineer", "description_raw": "R."})).json()
    async with session_factory() as session:
        user_id = (await session.execute(select(User.id))).scalars().one()
        org_id = (await session.execute(select(HiringGoal.organization_id))).scalars().one()
        cand = Candidate(id=uuid4(), organization_id=org_id, name=NAME, source="manual")
        session.add(cand)
        await session.commit()

    async def answering(**kw):
        from recruiter_ai.domain.erasure import erase_candidate

        async with session_factory() as session:
            await erase_candidate(session, organization_id=cand.organization_id, candidate_id=cand.id, actor_user_id=user_id)
            await session.commit()
        return engine.TwinResponse(intent="evaluation", blocks=[{"type": "text", "content": f"{NAME} worked at Contoso Data."}])

    monkeypatch.setattr(engine, "process_query", answering)
    goal_id = goal.get("id") or goal.get("hiring_goal_id")
    for path in ("chat", "chat/stream"):
        res = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/{path}", json={"content": f"What did {NAME} do?"})
        assert res.status_code == 200, res.text
        assert NAME not in res.text
        async with session_factory() as session:  # erased again for the second route
            again = await session.get(Candidate, cand.id)
            again.pii_cleared_at = None
            await session.commit()
    async with session_factory() as session:
        assert len((await session.execute(select(TwinMessage))).scalars().all()) == 4
    assert await traces_left(session_factory) == []


async def test_the_nightly_check_finds_and_clears_what_came_back(session_factory, caplog) -> None:
    from recruiter_ai.domain.erasure_check import check_erased_people, leftovers
    from recruiter_ai.domain.models.evidence import CandidateEvidence
    from recruiter_ai.domain.models.twin_run import TimelineEvent

    r = await make_reading(session_factory)
    await erase(session_factory, r)
    async with session_factory() as session:
        assert await leftovers(session) == {}
        # Something outside every guard writes about them again (a restored row, a bug).
        session.add(CandidateEvidence(
            id=uuid4(), organization_id=r.organization_id, application_id=r.application_id, requirement_id=r.requirement_id,
            evidence_type="requirement", source_type="resume", source_id=r.artifact_id, source_locator={}, state="supported",
            verbatim_text="Contoso Data", verified=True, extraction_version="t", verifier_version="t"))
        session.add(TimelineEvent(organization_id=r.organization_id, application_id=r.application_id, title="x",
                                  why="Contoso Data", sort_key=1, actor="twin"))
        (await session.get(Candidate, r.candidate_id)).name = NAME
        await session.commit()
        assert (await leftovers(session))[r.candidate_id] == {
            "candidates.name", "candidate_evidence.verbatim_text", "timeline_events.why"}
    result = await check_erased_people({"session_factory": session_factory})
    assert result == {"people_checked": 1, "held_data": 1, "cleared": 1}
    assert await traces_left(session_factory) == []
    assert "Contoso" not in caplog.text and str(r.candidate_id) in caplog.text  # the alarm names the row, never the data
    assert await check_erased_people({"session_factory": session_factory}) == {"people_checked": 1, "held_data": 0, "cleared": 0}


def test_every_text_column_about_a_person_is_erased_or_known_to_be_impersonal() -> None:
    """A new column that holds someone's words must be added to the erasure (or
    listed here with a reason), so the next one is not forgotten."""
    import importlib
    import pkgutil

    import recruiter_ai.domain.models as models
    from recruiter_ai.domain.erasure import personal_columns
    from recruiter_ai.domain.models.base import Base

    for m in pkgutil.iter_modules(models.__path__):
        importlib.import_module(f"recruiter_ai.domain.models.{m.name}")
    impersonal = {  # states, codes, ids, versions, hashes and our own fixed words
        "status", "state", "stage", "lane", "source", "source_type", "evidence_type", "decision_type", "eligibility_status",
        "next_action", "created_by", "decision_policy_version", "extraction_version", "verifier_version", "evidence_ids",
        "requirement_states", "requirement_id", "kind", "actor", "priority", "reason_code", "runtime_version",
        "model_config_version", "prompt_version", "current_step", "policy_results", "method", "target_type", "timezone",
        "last_error_code", "current_stage", "waiting_for", "current_lane", "channel", "mime_type", "parse_status", "parse_version",
        "content_sha256", "document_version", "idempotency_key", "provider_message_id", "approved_content_hash", "reply_to",
        "stopping_reason", "source_locator", "interview_type", "token_hash", "email_state", "verdict", "reply_state",
        "recommendation", "interview_date", "plan_step", "confirmed_via", "proposed_slots", "location", "meeting_url",
        "calendar_sync_state", "calendar_provider", "calendar_event_id", "calendar_sync_detail", "source_platform",
        "task", "output_schema", "input_hash", "provider", "model", "model_reported", "error_type",
        # people on the hiring side, not the candidate
        "interviewer_name", "interviewer_email", "reviewer_name", "reviewer_email",
        # label review: synthetic benchmark people only (evals), never a customer's candidate
        "candidate_id", "item", "rating", "na_reason", "function_view", "advance", "evidence_refs",
    }
    covered = personal_columns()
    missing = []
    for t in Base.metadata.sorted_tables:
        if not {"application_id", "candidate_id"} & set(t.columns.keys()) or t.name == "label_review_answers":
            continue
        for c in t.columns:
            if type(c.type).__name__ in ("String", "Text", "JSON", "JSONB") and c.name not in impersonal \
                    and f"{t.name}.{c.name}" not in covered:
                missing.append(f"{t.name}.{c.name}")
    # An attention item's "reason" is a code and a timeline title is one of our fixed phrases.
    assert [m for m in missing if m not in ("attention_items.reason", "timeline_events.title")] == []
