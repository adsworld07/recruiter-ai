"""Search Room answers, end to end through the chat route (audit 2026-12).

The model only classifies here (scripted); everything asserted is what the
recruiter would read.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from recruiter_ai.http.deps import get_llm, get_principal
from recruiter_ai.http.principal import Principal
from recruiter_ai.llm.gateway import build_gateway
from recruiter_ai.llm.providers.fake import FakeProvider


def _classify(intent, names=None):
    return json.dumps({
        "intent": intent, "candidate_names": names or [], "candidate_ids": [], "characteristic_names": [],
        "characteristic_states": {}, "filters": [], "evidence_request": False,
    })


def _synth(text="Mocked answer", insight=None):
    return json.dumps({"text": text, "key_insight": insight})


@pytest.fixture
async def room(app, session_factory):
    """A published search with 60 candidates. The OLDEST one is the only one
    recommended; two share the first name Priya."""
    from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication
    from recruiter_ai.domain.models.evidence import RequirementJudgment
    from recruiter_ai.domain.models.hiring import HiringGoal, Requirement, Role
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.twin_run import TwinRun
    from recruiter_ai.domain.models.user import User

    org_id, goal_id = uuid.uuid4(), uuid.uuid4()
    provider = FakeProvider("gemini", {})
    app.dependency_overrides[get_llm] = lambda: build_gateway(app.state.settings, {"gemini": provider})
    now = datetime.now(UTC)
    apps: dict[str, uuid.UUID] = {}
    async with session_factory() as s:
        user = User(id=uuid.uuid4(), email=f"r{uuid.uuid4().hex[:6]}@ex.example", password_hash="h", name="R")
        s.add_all([Organization(id=org_id, name="Org"), user])
        await s.flush()
        s.add(HiringGoal(id=goal_id, organization_id=org_id, title="Backend Engineer", description_raw="d",
                         created_by=user.id, status="published"))
        s.add(Role(organization_id=org_id, hiring_goal_id=goal_id, function_label="Software Engineering"))
        req = Requirement(id=uuid.uuid4(), stable_id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id,
                          version=1, name="Python", description="Python", importance="must_have", type="skill",
                          source="recruiter", confirmation_state="confirmed")
        run = TwinRun(id=uuid.uuid4(), organization_id=org_id, hiring_goal_id=goal_id, status="completed",
                      runtime_version="v1", model_config_version="v1", prompt_version="v1", context_snapshot={})
        s.add_all([req, run])
        await s.flush()
        names = ["Meera Iyer", "Priya Sampleton", "Priya Nair"] + [f"Person {i}" for i in range(57)]
        for i, name in enumerate(names):
            cid, aid = uuid.uuid4(), uuid.uuid4()
            lane = "1" if i == 0 else "2"
            s.add(Candidate(id=cid, organization_id=org_id, name=name, source="import"))
            await s.flush()
            s.add(CandidateApplication(id=aid, organization_id=org_id, candidate_id=cid, hiring_goal_id=goal_id,
                                       source="import", current_lane=lane, created_at=now - timedelta(hours=100 - i)))
            await s.flush()
            s.add(RequirementJudgment(organization_id=org_id, application_id=aid, twin_run_id=run.id,
                                      requirement_id=req.id, state="supported" if i == 0 else "unknown",
                                      reason="r", evidence_ids=[]))
            apps[name] = aid
        await s.commit()

    async def principal():
        return Principal(user_id=user.id, organization_id=org_id, email=user.email, name="R", membership_role="admin", email_verified=True)

    app.dependency_overrides[get_principal] = principal
    yield goal_id, provider, apps
    app.dependency_overrides.clear()


async def _ask(client, goal_id, provider, responses, content, selected=None):
    provider.responses = responses
    body = {"content": content}
    if selected:
        body["selected_candidate_id"] = str(selected)
    r = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json=body)
    assert r.status_code == 200, r.text
    msg = r.json()["message"]
    text = "\n".join(b.get("content") or b.get("question") or "" for b in msg["blocks"])
    return msg, text


@pytest.mark.asyncio
async def test_strongest_ranks_the_whole_pool_not_the_newest_50(client, room):
    goal_id, provider, _ = room
    msg, text = await _ask(client, goal_id, provider, [_classify("candidate_search")], "Who are the strongest candidates?")
    assert "1 of 60 is a strong match" in text
    assert "Meera Iyer" in text  # the oldest upload, outside the newest 50


@pytest.mark.asyncio
async def test_pool_question_is_not_hijacked_by_the_selected_candidate(client, room):
    goal_id, provider, apps = room
    msg, text = await _ask(client, goal_id, provider, [_classify("candidate_search")],
                           "Who are the strongest candidates?", selected=apps["Person 10"])
    assert msg["intent"] == "candidate_search"
    assert "1 of 60 is a strong match" in text


@pytest.mark.asyncio
async def test_shared_first_name_asks_which_one(client, room):
    goal_id, provider, _ = room
    msg, _ = await _ask(client, goal_id, provider, [_classify("candidate_detail", names=["Priya"])], "Tell me about Priya")
    assert msg["intent"] == "clarification"
    suggestions = [s for b in msg["blocks"] for s in (b.get("suggestions") or [])]
    assert {"Priya Sampleton", "Priya Nair"} <= set(suggestions)


@pytest.mark.asyncio
async def test_negated_decision_is_not_turned_into_that_decision(client, room):
    goal_id, provider, _ = room
    msg, _ = await _ask(client, goal_id, provider, [_classify("action_update_stage", names=["Meera Iyer"])],
                        "Don't reject Meera Iyer yet")
    assert not any(b["type"] == "action_confirmation" for b in msg["blocks"])
    assert msg["intent"] == "clarification"

    msg, _ = await _ask(client, goal_id, provider, [_classify("action_update_stage", names=["Meera Iyer"])],
                        "Put Meera Iyer on hold")
    cards = [b for b in msg["blocks"] if b["type"] == "action_confirmation"]
    assert cards and cards[0]["action_payload"]["action"] == "hold"


@pytest.mark.asyncio
async def test_pool_analysis_counts_everyone_and_the_model_adds_nothing(client, room):
    """The line of analysis is composed from the counts: the model's called
    people whose resume doesn't say "unassessed" (live eval)."""
    goal_id, provider, _ = room
    msg, text = await _ask(client, goal_id, provider, [], "What are the biggest gaps across the candidate pool?")
    assert msg["intent"] == "pool_analysis"
    assert "60 of 60 read." in text
    assert "- Python: 1 shown, 59 not established" in text
    assert "The biggest gap is Python: 1 of the 60 read show it; of the others, 59 have resumes that don't say." in text
