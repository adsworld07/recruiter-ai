"""F-08 and F-15: work mode, employment type and pay are read from what the
recruiter wrote, so the job page doesn't ask for them again. The model
proposes; a value Recruiter AI doesn't know, or pay the recruiter never wrote, is
dropped instead of published."""

from __future__ import annotations

import json

from tests.conftest import register_user
from tests.test_role_function_required import CHAT_READY, ROLE_READ, FlakyProvider


async def _understood(app, client, settings, org: str, said: str, **read) -> dict:
    from recruiter_ai.http.deps import get_llm
    from recruiter_ai.llm.gateway import build_gateway

    class Provider(FlakyProvider):
        async def complete_json(self, *, model, system, messages, json_schema, schema_name) -> str:
            if schema_name == "UnderstandResult":
                return json.dumps({**ROLE_READ, **read})
            return json.dumps(CHAT_READY)

    app.dependency_overrides[get_llm] = lambda: build_gateway(settings, {"gemini": Provider(0)})
    await register_user(client, email=f"a@{org}.example.com", organization_name=org)
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": said})).json()["id"]
    res = await client.post(f"/v1/hiring-goals/{goal_id}/chat", json={"content": said})
    assert res.status_code == 200, res.text
    return res.json()["role"]


async def test_what_the_recruiter_said_is_kept(app, client, settings) -> None:
    role = await _understood(app, client, settings, "facts1", "Backend engineer in Bengaluru, hybrid, full time, ₹30–40 lakh a year",
                             work_mode="Hybrid", employment_type="full-time", pay="₹30–40 lakh a year")
    assert role["location"] == "Bengaluru"
    assert role["structured"]["job_facts"] == {"work_mode": "hybrid", "employment_type": "full_time", "pay": "₹30–40 lakh a year"}


async def test_invented_or_unknown_facts_are_dropped(app, client, settings) -> None:
    role = await _understood(app, client, settings, "facts2", "Backend engineer, 5 years of Python",
                             work_mode="flexible-ish", employment_type=None, pay="₹50 lakh")
    assert role["structured"]["job_facts"] == {}
