"""The whole-pool read is batched and says exactly what the per-candidate
read says (chat audit 1.4).

Every "who is strongest?", comparison, pool summary and "who has X?" used to
call get_candidate_evaluation once per candidate, each re-reading the goal,
requirements, evaluation, judgments, evidence and decisions.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event

from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.twin.search_room.tools import get_candidate_evaluation, load_pool


@pytest.fixture
async def pool(session_factory):
    """Six candidates with a re-evaluation, a stale requirement version, an
    unverified quote, a recruiter decision and someone never read."""
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.evidence import CandidateEvaluation, CandidateEvidence, Decision, RequirementJudgment
    from recruiter_ai.domain.models.hiring import HiringGoal, Requirement
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.twin_run import TwinRun
    from recruiter_ai.domain.models.user import User

    org_id, goal_id = uuid.uuid4(), uuid.uuid4()
    now = datetime.now(UTC)
    async with session_factory() as s:
        user = User(id=uuid.uuid4(), email=f"r{uuid.uuid4().hex[:6]}@ex.example", password_hash="h", name="R")
        s.add_all([Organization(id=org_id, name="Org"), user])
        await s.flush()
        s.add(HiringGoal(id=goal_id, organization_id=org_id, title="Eng", description_raw="d", created_by=user.id,
                         status="published", requirements_version=2))
        def req(name, version, importance="must_have"):
            return Requirement(id=uuid.uuid4(), stable_id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id,
                               version=version, name=name, description=name, importance=importance, type="skill",
                               source="recruiter", confirmation_state="confirmed")
        py, pg, k8s, old = req("Python", 2), req("PostgreSQL", 2), req("Kubernetes", 2, "preferred"), req("Perl", 1)
        run = TwinRun(id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id, status="completed",
                      runtime_version="v1", model_config_version="v1", prompt_version="v1", context_snapshot={})
        s.add_all([py, pg, k8s, old, run])
        await s.flush()
        for i in range(6):
            cid, aid = uuid.uuid4(), uuid.uuid4()
            s.add(Candidate(id=cid, organization_id=org_id, name=f"Person {i}", source="import"))
            await s.flush()
            app = CandidateApplication(id=aid, organization_id=org_id, candidate_id=cid, hiring_goal_id=goal_id,
                                       source="import", current_lane=None if i == 5 else str(i % 5 + 1),
                                       created_at=now - timedelta(hours=i))
            s.add(app)
            await s.flush()
            if i == 5:
                continue  # never read
            e1 = CandidateEvaluation(organization_id=org_id, candidate_id=cid, application_id=aid,
                                     hiring_goal_id=goal_id, evaluation_version=1, created_at=now - timedelta(minutes=30))
            e2 = CandidateEvaluation(organization_id=org_id, candidate_id=cid, application_id=aid,
                                     hiring_goal_id=goal_id, evaluation_version=2, created_at=now - timedelta(minutes=5))
            s.add_all([e1, e2])
            await s.flush()
            # v1 said everything was shown; v2 (the latest) is what counts.
            for r in (py, pg, old):
                s.add(RequirementJudgment(organization_id=org_id, application_id=aid, twin_run_id=run.id,
                                          evaluation_id=e1.id, requirement_id=r.id, state="supported", reason="v1",
                                          evidence_ids=[], created_at=now - timedelta(minutes=30)))
            states = ["supported", "partially_supported", "unknown", "absent", "contradicted"]
            for r, st in ((py, states[i % 5]), (pg, states[(i + 2) % 5]), (k8s, "adjacent")):
                s.add(RequirementJudgment(organization_id=org_id, application_id=aid, twin_run_id=run.id,
                                          evaluation_id=e2.id, requirement_id=r.id, state=st, reason=f"v2 {i}",
                                          evidence_ids=[], created_at=now - timedelta(minutes=5)))
            for verified in (True, False):
                s.add(CandidateEvidence(organization_id=org_id, application_id=aid, requirement_id=py.id,
                                        verbatim_text=f"quote {i} {verified}", state="supported",
                                        source_type="resume", verified=verified,
                                        extraction_version="t", verifier_version="t", twin_run_id=run.id))
            d = Decision(organization_id=org_id, application_id=aid, hiring_goal_id=goal_id, twin_run_id=run.id,
                         decision_type="review", eligibility_status="eligible", next_action="none",
                         decision_policy_version="t", evidence_ids=[], requirement_states={}, function_state={},
                         lane=str(i % 5 + 1), reason=f"reason {i}",
                         created_by="recruiter:x" if i == 2 else "twin")
            s.add(d)
            await s.flush()
            app.current_decision_id = d.id
        await s.commit()
    return org_id, goal_id


async def test_batched_read_matches_the_per_candidate_read(session_factory, pool):
    org_id, goal_id = pool
    async with session_factory() as s:
        repo = TenantRepository(s, org_id)
        batched = await load_pool(repo, goal_id)
        single = [await get_candidate_evaluation(repo, goal_id, uuid.UUID(e.application_id)) for e in batched]
    assert len(batched) == 6
    for b, one in zip(batched, single):
        bd, od = b.model_dump(), one.model_dump()
        # Judgment order within an evaluation is the same set; compare by requirement.
        bd["judgments"] = sorted(bd["judgments"], key=lambda j: j["requirement_id"])
        od["judgments"] = sorted(od["judgments"], key=lambda j: j["requirement_id"])
        assert bd == od
    assert all(j.requirement_name != "Perl" for e in batched for j in e.judgments)
    assert all(ev.verified for e in batched for j in e.judgments for ev in j.evidence)
    assert next(e for e in batched if e.candidate_name == "Person 2").decided_by == "recruiter"


async def test_batched_read_is_a_fixed_number_of_queries(session_factory, pool, engine):
    org_id, goal_id = pool
    statements: list[str] = []

    def count(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", count)
    try:
        async with session_factory() as s:
            await load_pool(TenantRepository(s, org_id), goal_id)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count)
    assert len(statements) <= 8, statements
