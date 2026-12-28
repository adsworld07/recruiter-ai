"""A search never goes live without a role function (recruiter simulation, 2026-12-11).

One transient model error while reading the role used to be swallowed: the
search published with no function, every candidate was judged "function
unknown", no one could ever be recommended, and unrelated backgrounds were
sent toward screening. Now the read is retried, a failed read never drafts the
job, publishing requires a function, and the recruiter can set it (which
offers re-evaluation of candidates already read).
"""

from __future__ import annotations

import json
from uuid import UUID

import pytest

from tests.conftest import register_user

ROLE_READ = {
    "title": "Backend Engineer",
    "summary": "Builds payment services",
    "function_label": "Software Engineering",
    "function_confidence": "known",
    "seniority": "Senior",
    "location": "Bengaluru",
    "requirements": [],
}
CHAT_READY = {"response": "Drafting now.", "is_ready_to_draft": True, "clarifications": []}


class FlakyProvider:
    """Answers the chat turn; fails the role read `fail_understand` times."""

    name = "gemini"

    def __init__(self, fail_understand: int) -> None:
        self.fail_understand = fail_understand
        self.understand_calls = 0

    async def complete_json(self, *, model, system, messages, json_schema, schema_name) -> str:
        from recruiter_ai.llm.gateway import TransientProviderError

        if schema_name == "UnderstandResult":
            self.understand_calls += 1
            if self.understand_calls <= self.fail_understand:
                raise TransientProviderError("Gemini temporarily unavailable: ServerError", 503)
            return json.dumps(ROLE_READ)
        return json.dumps(CHAT_READY)


@pytest.fixture
def flaky(app, settings, monkeypatch):
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.llm import retry
    from recruiter_ai.llm.gateway import build_gateway

    monkeypatch.setattr(retry, "DELAYS_SECONDS", (0.0, 0.0))

    def install(fail_understand: int) -> FlakyProvider:
        provider = FlakyProvider(fail_understand)
        gateway = build_gateway(settings, {"gemini": provider})
        app.dependency_overrides[get_llm] = lambda: gateway
        return provider

    return install


async def _new_goal(client) -> str:
    res = await client.post(
        "/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "Python, Postgres"}
    )
    return res.json()["id"]


async def test_a_transient_failure_is_retried_and_the_function_is_read(client, flaky) -> None:
    await register_user(client, email="a@fn.example.com", organization_name="FnA")
    provider = flaky(fail_understand=2)
    goal_id = await _new_goal(client)
    res = await client.post(f"/v1/hiring-goals/{goal_id}/chat", json={"content": "Senior backend engineer"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert provider.understand_calls == 3
    assert body["status"] == "job_drafted"
    assert body["role"]["function_label"] == "Software Engineering"
    assert body["role"]["function_decided"] is True
    # The reply reads the same on a phone, where the draft is not "on the right".
    replies = [
        m["content"]
        for m in (await client.get(f"/v1/hiring-goals/{goal_id}/messages")).json()
        if m["role"] == "assistant"
    ]
    assert "write the job description" in replies[-1]
    assert "on the right" not in replies[-1]


async def test_an_unread_role_is_never_drafted_and_cannot_publish(client, flaky, session_factory) -> None:
    from recruiter_ai.domain.models.hiring import HiringGoal

    await register_user(client, email="b@fn.example.com", organization_name="FnB")
    flaky(fail_understand=99)
    goal_id = await _new_goal(client)
    res = await client.post(f"/v1/hiring-goals/{goal_id}/chat", json={"content": "Senior backend engineer"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "draft"
    assert body["role"]["function_decided"] is False
    replies = [
        m["content"]
        for m in (await client.get(f"/v1/hiring-goals/{goal_id}/messages")).json()
        if m["role"] == "assistant"
    ]
    assert "couldn't finish reading the role" in replies[-1]

    # Even if the workflow is forced forward, publishing refuses an unread role.
    async with session_factory() as session:
        (await session.get(HiringGoal, UUID(goal_id))).status = "evaluation_confirmed"
        await session.commit()
    res = await client.post(f"/v1/hiring-goals/{goal_id}/publish")
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "role_function_required"


async def test_recruiter_sets_the_function_from_the_closed_list(client, flaky) -> None:
    await register_user(client, email="c@fn.example.com", organization_name="FnC")
    flaky(fail_understand=99)
    goal_id = await _new_goal(client)

    res = await client.put(f"/v1/hiring-goals/{goal_id}/function", json={"function_label": "Astrology"})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "unknown_function"

    res = await client.put(f"/v1/hiring-goals/{goal_id}/function", json={"function_label": "backend engineering"})
    assert res.status_code == 200, res.text
    role = res.json()["role"]
    assert role["function_label"] == "Software Engineering"  # synonym mapped to the closed list
    assert role["function_set_by"] == "recruiter"
    assert "Software Engineering" in role["function_options"]

    # "No single function" is an explicit, allowed decision.
    res = await client.put(f"/v1/hiring-goals/{goal_id}/function", json={"function_label": None})
    assert res.status_code == 200
    assert res.json()["role"]["function_label"] is None
    assert res.json()["role"]["function_decided"] is True


async def test_function_is_tenant_scoped(client, flaky) -> None:
    await register_user(client, email="d@fn.example.com", organization_name="FnD")
    flaky(fail_understand=0)
    goal_id = await _new_goal(client)
    await client.post("/v1/auth/logout")
    await register_user(client, email="e@fn.example.com", organization_name="FnE")
    res = await client.put(f"/v1/hiring-goals/{goal_id}/function", json={"function_label": "Sales"})
    assert res.status_code == 404
