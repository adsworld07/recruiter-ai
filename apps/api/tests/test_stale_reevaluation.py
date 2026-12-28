"""G-28: assessments made against older criteria are flagged; re-evaluation is
recruiter-triggered only (D13), reuses the parsed resume and never doubles up."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

from sqlalchemy import select

from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import Decision, ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.twin_run import TwinRun

from tests.conftest import register_user
from tests.test_recruiter_control import _seed


async def _link_run(session_factory, s, *, version: int, readable: bool = True) -> None:
    async with session_factory() as session:
        app = await session.get(CandidateApplication, s["app_id"])
        run = TwinRun(id=uuid4(), organization_id=s["org_id"], hiring_goal_id=s["goal_id"], application_id=s["app_id"],
                      status="completed", runtime_version="t", model_config_version="t", prompt_version="t",
                      context_snapshot={"requirements_version": version})
        session.add(run)
        await session.flush()
        (await session.get(Decision, s["twin_id"])).twin_run_id = run.id
        session.add(ResumeArtifact(id=uuid4(), organization_id=s["org_id"], candidate_id=app.candidate_id, application_id=app.id,
                                   s3_key="x", content_sha256=uuid4().hex, file_name="cv.pdf", mime_type="application/pdf",
                                   parse_status="success" if readable else "unreadable", extracted_text="text"))
        await session.commit()


async def _bump_criteria(session_factory, s) -> None:
    async with session_factory() as session:
        (await session.get(HiringGoal, s["goal_id"])).requirements_version = 2
        await session.commit()


async def test_stale_assessments_are_flagged_and_reevaluated_on_request(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, "staleorg")
    await _link_run(session_factory, s, version=1)
    url = f"/v1/hiring-goals/{s['goal_id']}/re-evaluation"
    assert (await client.get(url)).json()["stale_count"] == 0
    await _bump_criteria(session_factory, s)
    summary = (await client.get(url)).json()
    assert summary["stale_count"] == 1 and summary["application_ids"] == [str(s["app_id"])]

    app.state.arq_pool = AsyncMock()
    first = (await client.post(url)).json()
    assert first["queued"] == 1
    app.state.arq_pool.enqueue_job.assert_awaited_once()
    async with session_factory() as session:
        jobs = (await session.execute(select(CandidateProcessingJob).where(CandidateProcessingJob.application_id == s["app_id"]))).scalars().all()
    assert len(jobs) == 1 and jobs[0].current_stage == "received"

    second = (await client.post(url)).json()  # job still queued: no double run
    assert second["queued"] == 0 and second["skipped"][0]["reason"] == "already in progress or waiting"


async def test_candidates_without_a_readable_resume_are_skipped(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, "unreadablestale")
    await _link_run(session_factory, s, version=1, readable=False)
    await _bump_criteria(session_factory, s)
    app.state.arq_pool = AsyncMock()
    result = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/re-evaluation")).json()
    assert result["queued"] == 0 and result["skipped"][0]["reason"] == "no readable resume"
    app.state.arq_pool.enqueue_job.assert_not_called()


async def test_re_evaluation_is_tenant_scoped(client, session_factory) -> None:
    s = await _seed(client, session_factory, "staleowner")
    await register_user(client, email="x@staleintruder.example.com", organization_name="Stale Intruder")
    assert (await client.get(f"/v1/hiring-goals/{s['goal_id']}/re-evaluation")).status_code == 404
    assert (await client.post(f"/v1/hiring-goals/{s['goal_id']}/re-evaluation")).status_code == 404


async def test_eligible_with_an_absent_must_have_is_offered_for_re_evaluation(app, client, session_factory) -> None:
    """Decisions made before 'an absent must-have never yields ELIGIBLE' carry the
    bug's exact signature. The criteria did not change, so version staleness
    cannot see them; the recruiter must still be offered a re-evaluation."""
    from recruiter_ai.domain.enums import RequirementImportance, RequirementType
    from recruiter_ai.domain.models.hiring import Requirement

    s = await _seed(client, session_factory, "absentorg")
    await _link_run(session_factory, s, version=1)
    url = f"/v1/hiring-goals/{s['goal_id']}/re-evaluation"
    async with session_factory() as session:
        goal = await session.get(HiringGoal, s["goal_id"])
        req = Requirement(
            id=uuid4(), organization_id=s["org_id"], hiring_goal_id=s["goal_id"], version=goal.requirements_version,
            name="Go or Java in production", description="x",
            importance=RequirementImportance.MUST_HAVE.value, type=RequirementType.OTHER.value,
            source="recruiter", confirmation_state="confirmed",
        )
        session.add(req)
        await session.flush()
        d = await session.get(Decision, s["twin_id"])
        d.eligibility_status = "eligible"
        d.requirement_states = {str(req.id): "supported"}
        await session.commit()
    assert (await client.get(url)).json()["stale_count"] == 0  # a sound eligible decision is left alone

    async with session_factory() as session:
        d = await session.get(Decision, s["twin_id"])
        d.requirement_states = {str(req.id): "absent"}
        await session.commit()
    summary = (await client.get(url)).json()
    assert summary["stale_count"] == 1 and summary["application_ids"] == [str(s["app_id"])]


async def _link_run_with_intent(session_factory, s, *, intent: int) -> None:
    await _link_run(session_factory, s, version=1)
    async with session_factory() as session:
        decision = await session.get(Decision, s["twin_id"])
        run = await session.get(TwinRun, decision.twin_run_id)
        run.context_snapshot = {"requirements_version": 1, "intent_version": intent}
        await session.commit()


async def test_setting_the_role_function_offers_re_evaluation(client, session_factory) -> None:
    """A search read without a function judged everyone "function unknown".
    Once the recruiter sets it, those candidates must be offered again."""
    s = await _seed(client, session_factory, "fnstale")
    async with session_factory() as session:
        goal = await session.get(HiringGoal, s["goal_id"])
        goal.status = "published"
        intent = goal.intent_version
    await _link_run_with_intent(session_factory, s, intent=intent)
    url = f"/v1/hiring-goals/{s['goal_id']}/re-evaluation"
    assert (await client.get(url)).json()["stale_count"] == 0
    res = await client.put(f"/v1/hiring-goals/{s['goal_id']}/function", json={"function_label": "Software Engineering"})
    assert res.status_code == 200, res.text
    assert (await client.get(url)).json()["application_ids"] == [str(s["app_id"])]


async def test_erased_people_are_never_offered_for_re_evaluation(client, session_factory) -> None:
    from recruiter_ai.domain.models.candidate import Candidate

    s = await _seed(client, session_factory, "erasedstale")
    await _link_run(session_factory, s, version=1)
    await _bump_criteria(session_factory, s)
    url = f"/v1/hiring-goals/{s['goal_id']}/re-evaluation"
    assert (await client.get(url)).json()["stale_count"] == 1
    async with session_factory() as session:
        app = await session.get(CandidateApplication, s["app_id"])
        cand_id = app.candidate_id
    res = await client.post(f"/v1/candidates/{cand_id}/erase", json={"confirm": True})
    assert res.status_code == 200, res.text
    assert (await client.get(url)).json()["stale_count"] == 0


async def test_function_mismatch_left_in_investigation_is_offered_again(client, session_factory) -> None:
    """Decisions made before policy v6 put a different background in lane 2."""
    s = await _seed(client, session_factory, "v6stale")
    await _link_run(session_factory, s, version=1)
    url = f"/v1/hiring-goals/{s['goal_id']}/re-evaluation"
    assert (await client.get(url)).json()["stale_count"] == 0
    async with session_factory() as session:
        decision = await session.get(Decision, s["twin_id"])
        decision.function_state = {"function_match": "known_mismatch"}
        await session.commit()
    assert (await client.get(url)).json()["application_ids"] == [str(s["app_id"])]


async def _waiting_on_question(session_factory, s, *, comm_status: str):
    from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication

    async with session_factory() as session:
        app = await session.get(CandidateApplication, s["app_id"])
        artifact = (await session.execute(select(ResumeArtifact).where(ResumeArtifact.application_id == app.id))).scalar_one()
        session.add(CandidateProcessingJob(
            id=uuid4(), organization_id=s["org_id"], hiring_goal_id=s["goal_id"], application_id=app.id,
            resume_artifact_id=artifact.id, status="waiting", current_stage="investigation_planning",
        ))
        inv = Investigation(id=uuid4(), organization_id=s["org_id"], hiring_goal_id=s["goal_id"], application_id=app.id,
                            twin_run_id=uuid4(), reason="r", question="q?", method="screening", status="waiting")
        session.add(inv)
        await session.flush()
        comm = InvestigationCommunication(id=uuid4(), investigation_id=inv.id, idempotency_key=uuid4().hex,
                                          secure_token_hash=uuid4().hex, status=comm_status)
        session.add(comm)
        await session.commit()
        return comm.id


async def test_a_draft_question_does_not_block_re_evaluation(app, client, session_factory) -> None:
    from recruiter_ai.domain.models.investigation import InvestigationCommunication

    s = await _seed(client, session_factory, "draftrelease")
    await _link_run(session_factory, s, version=1)
    await _bump_criteria(session_factory, s)
    comm_id = await _waiting_on_question(session_factory, s, comm_status="pending_approval")
    app.state.arq_pool = AsyncMock()
    result = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/re-evaluation")).json()
    assert result == {"queued": 1, "skipped": []}
    async with session_factory() as session:
        comm = await session.get(InvestigationCommunication, comm_id)
        assert comm.status == "declined" and comm.declined_by_user_id is not None
        open_items = (await session.execute(
            select(AttentionItem).where(AttentionItem.application_id == s["app_id"], AttentionItem.status == "open")
        )).scalars().all()
        assert all((i.context or {}).get("kind") != "screening_approval" for i in open_items)


async def test_an_approved_question_still_blocks_re_evaluation(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, "approvedblock")
    await _link_run(session_factory, s, version=1)
    await _bump_criteria(session_factory, s)
    await _waiting_on_question(session_factory, s, comm_status="approved")
    app.state.arq_pool = AsyncMock()
    result = (await client.post(f"/v1/hiring-goals/{s['goal_id']}/re-evaluation")).json()
    assert result["queued"] == 0 and result["skipped"][0]["reason"] == "already in progress or waiting"


async def test_on_hold_only_because_of_function_is_offered_again(client, session_factory) -> None:
    """Before policy v7, answering a question put someone who met every
    must-have on hold when only their function was open (simulation, problem 3)."""
    from recruiter_ai.domain.models.hiring import Requirement

    s = await _seed(client, session_factory, "v7stale")
    await _link_run(session_factory, s, version=1)
    url = f"/v1/hiring-goals/{s['goal_id']}/re-evaluation"
    async with session_factory() as session:
        goal = await session.get(HiringGoal, s["goal_id"])
        req = Requirement(id=uuid4(), organization_id=s["org_id"], hiring_goal_id=s["goal_id"], version=goal.requirements_version,
                          name="SQL", description="x", importance="must_have", type="skill", source="recruiter", confirmation_state="confirmed")
        session.add(req)
        await session.flush()
        d = await session.get(Decision, s["twin_id"])
        d.lane, d.function_state = "5", {"function_match": "unknown"}
        d.requirement_states = {str(req.id): "unknown"}
        await session.commit()
    assert (await client.get(url)).json()["stale_count"] == 0  # on hold over a must-have: left alone
    async with session_factory() as session:
        d = await session.get(Decision, s["twin_id"])
        d.requirement_states = {str(req.id): "supported"}
        await session.commit()
    assert (await client.get(url)).json()["application_ids"] == [str(s["app_id"])]
