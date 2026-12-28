"""G-17: Search Room stage changes are real, confirmed recruiter decisions
(G-05 path, internal only), and notes are saved only when confirmed."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from recruiter_ai.twin.search_room.blocks import ActionConfirmationBlock, ClarificationBlock
from recruiter_ai.twin.search_room.engine import (
    _handle_action_add_note,
    stage_action_from_query,
)

from tests.test_recruiter_control import _seed


@pytest.mark.parametrize(
    ("query", "action"),
    [
        ("move Asha to the shortlist", "advance"),
        ("advance Asha", "advance"),
        ("put Asha on hold", "hold"),
        ("reject Asha, not a fit", "reject"),
        ("let's pass on Asha", "reject"),
    ],
)
def test_requested_action_is_read_deterministically(query, action) -> None:
    assert stage_action_from_query(query) == action


async def test_a_note_is_proposed_with_its_exact_words(monkeypatch) -> None:
    from recruiter_ai.twin.search_room import engine

    app_id, cand_id = uuid4(), uuid4()
    info = SimpleNamespace(candidate_id=str(cand_id), application_id=str(app_id), name="Asha Testcase")
    monkeypatch.setattr(engine, "search_candidates", AsyncMock(return_value=SimpleNamespace(candidates=[info])))
    classified = SimpleNamespace(candidate_names=["Asha Testcase"], candidate_ids=[cand_id])
    [card], _ = await _handle_action_add_note(MagicMock(), uuid4(), classified, MagicMock(), "Add a note to Asha: Great call")
    assert isinstance(card, ActionConfirmationBlock) and card.action_type == "add_note"
    assert card.action_payload == {"note": "Great call"} and "Nothing is saved until you confirm" in card.reasoning

    [ask], _ = await _handle_action_add_note(MagicMock(), uuid4(), classified, MagicMock(), "add a note to Asha")
    assert isinstance(ask, ClarificationBlock)


async def test_update_stage_proposes_a_confirmation_card(monkeypatch) -> None:
    from recruiter_ai.twin.search_room import engine

    app_id, cand_id = uuid4(), uuid4()
    info = SimpleNamespace(candidate_id=str(cand_id), application_id=str(app_id), name="Asha Testcase")
    monkeypatch.setattr(engine, "search_candidates", AsyncMock(return_value=SimpleNamespace(candidates=[info])))
    classified = SimpleNamespace(candidate_names=["Asha"], candidate_ids=[cand_id])
    blocks, _ = await engine._handle_action_update_stage(MagicMock(), uuid4(), classified, MagicMock(), "put Asha on hold")
    [card] = blocks
    assert isinstance(card, ActionConfirmationBlock)
    # The command is not a reason; the card asks for one (recruiter run, finding 102).
    assert card.action_payload == {"action": "hold", "reason": ""}
    assert "Nothing changes until you confirm" in card.reasoning


async def test_confirmed_stage_change_records_a_recruiter_decision(app, client, session_factory) -> None:
    s = await _seed(client, session_factory, "searchroomaction")
    app.state.arq_pool = AsyncMock()
    url = f"/v1/hiring-goals/{s['goal_id']}/search-room/twin/actions/execute"
    res = await client.post(url, json={
        "candidate_id": str(uuid4()), "application_id": str(s["app_id"]),
        "action_type": "update_stage", "action_payload": {"action": "advance", "reason": "move Asha to shortlist"},
    })
    assert res.status_code == 200, res.text
    assert res.json()["decision"]["action"] == "advance" and res.json()["decision"]["by"] == "recruiter"
    assert (await client.get(f"/v1/applications/{s['app_id']}")).json()["stage_label"] == "Shortlisted by You"
    app.state.arq_pool.enqueue_job.assert_not_called()  # nothing sent to the candidate

    body = {"candidate_id": str(uuid4()), "application_id": str(s["app_id"])}
    note = await client.post(url, json={**body, "action_type": "add_note", "action_payload": {"note": "Can join in March"}})
    assert note.status_code == 200, note.text
    [saved] = (await client.get(f"/v1/applications/{s['app_id']}/notes")).json()
    assert saved["body"] == "Can join in March" and saved["kind"] == "note" and saved["created_by"]
    empty = await client.post(url, json={**body, "action_type": "add_note", "action_payload": {"note": " "}})
    unknown = await client.post(url, json={**body, "action_type": "send_offer", "action_payload": {}})
    assert empty.status_code == 422 and unknown.status_code in (422, 501)


async def test_execute_rejects_candidates_outside_the_search(client, session_factory) -> None:
    s = await _seed(client, session_factory, "searchroomscope")
    other_goal = (await client.post("/v1/hiring-goals", json={"title": "Other", "description_raw": "R."})).json()["id"]
    res = await client.post(
        f"/v1/hiring-goals/{other_goal}/search-room/twin/actions/execute",
        json={"candidate_id": str(uuid4()), "application_id": str(s["app_id"]),
              "action_type": "update_stage", "action_payload": {"action": "advance", "reason": "x"}},
    )
    assert res.status_code == 404
