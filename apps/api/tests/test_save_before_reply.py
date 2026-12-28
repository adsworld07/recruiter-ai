"""F5 (CTO review 2026-12-23): the reply "saved" was sent before the save. When
the save then failed, the recruiter or candidate had been told it worked."""

from __future__ import annotations

import json

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from tests.conftest import register_user
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.search_room import TwinConversation, TwinMessage


@pytest.fixture
async def recruiter(client):
    await register_user(client, email="save@example.com", organization_name="Save Org")
    return client


GOAL = {"title": "Backend Engineer", "description_raw": "Builds services."}


async def test_a_save_that_fails_is_never_reported_as_done(app, recruiter, session_factory) -> None:
    def notice(session, *_) -> None:
        if any(isinstance(o, HiringGoal) for o in session.new):
            session.info["goal"] = True

    def refuse(session) -> None:
        if session.info.get("goal"):
            raise ConnectionError("the database went away")

    quiet = AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test", cookies=recruiter.cookies)
    event.listen(Session, "before_flush", notice)
    event.listen(Session, "before_commit", refuse)
    try:
        res = await quiet.post("/v1/hiring-goals", json=GOAL)
    finally:
        event.remove(Session, "before_commit", refuse)
        event.remove(Session, "before_flush", notice)
        await quiet.aclose()
    async with session_factory() as session:
        saved = await session.scalar(select(func.count()).select_from(HiringGoal))
    assert saved == 0
    assert res.status_code >= 500, f"said {res.status_code} for something that was not saved"


async def test_it_is_already_saved_when_the_reply_begins(app, recruiter, session_factory) -> None:
    body = json.dumps(GOAL).encode()
    seen: list[tuple[int, int]] = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message) -> None:
        if message["type"] == "http.response.start":
            async with session_factory() as other:
                seen.append((message["status"], await other.scalar(select(func.count()).select_from(HiringGoal))))

    cookie = "; ".join(f"{k}={v}" for k, v in recruiter.cookies.items()).encode()
    await app({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": "/v1/hiring-goals", "raw_path": b"/v1/hiring-goals", "query_string": b"", "root_path": "",
        "headers": [(b"host", b"test"), (b"content-type", b"application/json"), (b"cookie", cookie),
                    (b"content-length", str(len(body)).encode())],
        "client": ("127.0.0.1", 1), "server": ("test", 80), "state": {},
    }, receive, send)
    assert seen and seen[0][0] < 300 and seen[0][1] == 1, seen


async def test_a_streamed_answer_and_its_question_are_both_kept(recruiter, session_factory, monkeypatch) -> None:
    """The one reply that is written while it is sent has a session of its own."""
    from recruiter_ai.twin.search_room import engine

    async def answering(**kw):
        return engine.TwinResponse(intent="evaluation", blocks=[{"type": "text", "content": "Nobody yet."}])

    monkeypatch.setattr(engine, "process_query", answering)
    goal_id = (await recruiter.post("/v1/hiring-goals", json=GOAL)).json()["id"]
    url = f"/v1/hiring-goals/{goal_id}/search-room/twin/chat/stream"
    first = await recruiter.post(url, json={"content": "Who is strongest?"})
    conversation = json.loads(first.text.split("data: ", 1)[1].split("\n", 1)[0])["conversation_id"]
    await recruiter.post(url, json={"content": "And after that?", "conversation_id": conversation})
    async with session_factory() as session:
        rows = (await session.execute(select(TwinMessage.role, TwinMessage.content).order_by(TwinMessage.created_at))).all()
        kept = (await session.execute(select(TwinConversation))).scalars().one()
    assert [tuple(r) for r in rows] == [("user", "Who is strongest?"), ("assistant", "Nobody yet."),
                                        ("user", "And after that?"), ("assistant", "Nobody yet.")]
    assert kept.message_count == 4
