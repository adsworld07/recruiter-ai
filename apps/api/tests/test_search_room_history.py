"""The Search Room conversation record (chat audit 1.5).

- A conversation is its author's: a teammate can neither read it nor add to
  it (the list was filtered by author; reading and appending were not).
- A turn that fails is kept with its error, so the conversation reads the
  same after a reload (the question used to vanish).
- What each answer was about is kept for follow-ups, and the tool history is
  read back (it was written under "calls" and read under "tools").
"""

from __future__ import annotations

import uuid

import pytest

from recruiter_ai.http.deps import get_principal
from recruiter_ai.http.principal import Principal


@pytest.fixture
async def goal(app, session_factory):
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.domain.models.user import User

    org_id, goal_id = uuid.uuid4(), uuid.uuid4()
    async with session_factory() as s:
        author = User(id=uuid.uuid4(), email=f"a{uuid.uuid4().hex[:6]}@ex.example", password_hash="h", name="A")
        s.add_all([Organization(id=org_id, name="Org"), author])
        await s.flush()
        s.add(HiringGoal(id=goal_id, organization_id=org_id, title="Eng", description_raw="d",
                         created_by=author.id, status="published"))
        await s.commit()

    def as_user(user_id):
        async def principal():
            return Principal(user_id=user_id, organization_id=org_id, email="x@ex.example", name="X",
                             membership_role="recruiter", email_verified=True)
        app.dependency_overrides[get_principal] = principal

    as_user(author.id)
    yield goal_id, as_user, author.id
    app.dependency_overrides.clear()


def _canned(monkeypatch, **kw):
    import recruiter_ai.twin.search_room.engine as engine
    from recruiter_ai.twin.search_room.engine import TwinResponse

    async def fake(**_):
        return TwinResponse(intent="x", blocks=[{"type": "text", "content": "Answer."}], **kw)

    monkeypatch.setattr(engine, "process_query", fake)


async def test_a_teammate_cannot_read_or_add_to_someone_elses_conversation(client, goal, monkeypatch):
    goal_id, as_user, _ = goal
    _canned(monkeypatch)
    r = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat", json={"content": "Hi"})
    conv = r.json()["conversation_id"]

    as_user(uuid.uuid4())  # a teammate in the same workspace
    assert (await client.get(f"/v1/search-room/twin/conversations/{conv}")).status_code == 404
    for path in ("chat", "chat/stream"):
        r = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/{path}",
                              json={"content": "Hi", "conversation_id": conv})
        assert r.status_code == 404, path
    assert (await client.get(f"/v1/hiring-goals/{goal_id}/search-room/twin/conversations")).json() == []


async def test_a_failed_turn_is_kept_with_its_error(client, goal, monkeypatch):
    import recruiter_ai.twin.search_room.engine as engine

    goal_id, _, _ = goal

    async def boom(**_):
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(engine, "process_query", boom)
    r = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat/stream", json={"content": "Who is best?"})
    assert "event: message.error" in r.text
    assert "provider exploded" not in r.text
    conv = (await client.get(f"/v1/hiring-goals/{goal_id}/search-room/twin/conversations")).json()[0]["id"]
    msgs = (await client.get(f"/v1/search-room/twin/conversations/{conv}")).json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[0]["content"] == "Who is best?"
    assert msgs[1]["blocks"][0]["type"] == "error"


async def test_focus_and_tool_history_are_read_back(client, goal, monkeypatch):
    import recruiter_ai.twin.search_room.engine as engine
    from recruiter_ai.twin.search_room.engine import TwinResponse

    goal_id, _, _ = goal
    seen = []

    async def fake(**kw):
        seen.append(kw["conversation_history"])
        return TwinResponse(intent="x", blocks=[{"type": "text", "content": "A."}], tool_calls=["search_candidates"],
                            focus={"kind": "pool", "subject": "python"})

    monkeypatch.setattr(engine, "process_query", fake)
    r = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat/stream", json={"content": "Who has Python?"})
    conv = r.text.split('"conversation_id": "')[1].split('"')[0]
    await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat/stream",
                      json={"content": "and Java?", "conversation_id": conv})
    history = seen[1]
    assert [h.role for h in history] == ["user", "assistant"]
    assert history[1].tool_calls == ["search_candidates"]
    assert history[1].focus == {"kind": "pool", "subject": "python"}
