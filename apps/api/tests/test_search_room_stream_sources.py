"""A Search Room answer lists its sources once. The stream used to send every
source_list block and then the same sources again as an extra block, so the
chat showed two identical rows of source chips."""

from __future__ import annotations

from tests.conftest import register_user


async def test_sources_are_streamed_once(client, monkeypatch) -> None:
    import recruiter_ai.twin.search_room.engine as engine
    from recruiter_ai.twin.search_room.engine import TwinResponse

    await register_user(client, email="recruiter@sources.example.com", organization_name="SourcesCo")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})).json()["id"]

    src = {"label": "Alex · Evaluation", "type": "evaluation", "id": "a1"}

    async def fake_process_query(**kwargs):
        return TwinResponse(
            intent="pool_query",
            blocks=[{"type": "text", "content": "Alex is strongest."}, {"type": "source_list", "sources": [src]}],
            sources=[src],
            tool_calls=[],
            latency_ms=1,
        )

    monkeypatch.setattr(engine, "process_query", fake_process_query)
    res = await client.post(
        f"/v1/hiring-goals/{goal_id}/search-room/twin/chat/stream", json={"content": "Who is strongest?"}
    )
    assert res.status_code == 200
    events = [line for line in res.text.splitlines() if line.startswith("data:") and '"source_list"' in line]
    assert len(events) == 1, events


async def test_sources_without_a_block_are_still_sent(client, monkeypatch) -> None:
    import recruiter_ai.twin.search_room.engine as engine
    from recruiter_ai.twin.search_room.engine import TwinResponse

    await register_user(client, email="recruiter2@sources.example.com", organization_name="SourcesCo2")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})).json()["id"]
    src = {"label": "Alex · Resume", "type": "resume", "id": "a1"}

    async def fake_process_query(**kwargs):
        return TwinResponse(intent="x", blocks=[{"type": "text", "content": "Hi"}], sources=[src], tool_calls=[], latency_ms=1)

    monkeypatch.setattr(engine, "process_query", fake_process_query)
    res = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat/stream", json={"content": "Hi"})
    events = [line for line in res.text.splitlines() if line.startswith("data:") and '"source_list"' in line]
    assert len(events) == 1, events


async def test_every_block_is_streamed_whole_and_in_order(client, monkeypatch) -> None:
    """Chat audit 0.6: text used to arrive as deltas the client glued into one
    paragraph above every card ("…shown: Python.Priya has…")."""
    import json

    import recruiter_ai.twin.search_room.engine as engine
    from recruiter_ai.twin.search_room.engine import TwinResponse

    await register_user(client, email="recruiter3@sources.example.com", organization_name="SourcesCo3")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})).json()["id"]
    blocks = [
        {"type": "text", "content": "Priya Sampleton (recommended). Must-haves shown: Python."},
        {"type": "candidate_list", "candidates": [], "total": 0, "title": None},
        {"type": "text", "content": "Priya has led two migrations."},
    ]

    async def fake_process_query(**kwargs):
        return TwinResponse(intent="x", blocks=blocks, sources=[], tool_calls=[], latency_ms=1)

    monkeypatch.setattr(engine, "process_query", fake_process_query)
    res = await client.post(f"/v1/hiring-goals/{goal_id}/search-room/twin/chat/stream", json={"content": "Hi"})
    assert "message.text.delta" not in res.text
    lines = res.text.splitlines()
    streamed = [
        json.loads(lines[i + 1][len("data: "):])
        for i, line in enumerate(lines)
        if line == "event: message.block.created"
    ]
    assert streamed == blocks
