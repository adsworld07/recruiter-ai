"""A recruiter's answer to the Twin's clarifying question is stored, and shown
back, as the option they clicked, never as the option's internal id."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select

from tests.conftest import register_user


async def test_answer_is_stored_as_the_chosen_label(client, session_factory) -> None:
    from recruiter_ai.domain.models.hiring import HiringGoal, Role

    await register_user(client, email="recruiter@clarify.example.com", organization_name="ClarifyCo")
    goal_id = (
        await client.post("/v1/hiring-goals", json={"title": "Backend Engineer", "description_raw": "x"})
    ).json()["id"]

    clarification = {
        "id": "c1",
        "question": "Should Go or Java be a strict requirement?",
        "reason": "Decides who is considered.",
        "input_type": "single_select",
        "options": [
            {"id": "strict", "label": "Must have Go or Java experience"},
            {"id": "flexible", "label": "Open to strong engineers willing to ramp up"},
        ],
        "allow_custom": False,
    }
    async with session_factory() as session:
        goal = await session.get(HiringGoal, UUID(goal_id))
        role = (await session.execute(select(Role).where(Role.hiring_goal_id == goal.id))).scalar_one_or_none()
        if role is None:
            role = Role(organization_id=goal.organization_id, hiring_goal_id=goal.id, structured={})
            session.add(role)
        role.structured = {**(role.structured or {}), "active_clarifications": [clarification]}
        await session.commit()

    await client.post(
        f"/v1/hiring-goals/{goal_id}/chat",
        json={"clarification_answers": [{"clarification_id": "c1", "selected_options": ["strict"]}]},
    )

    messages = (await client.get(f"/v1/hiring-goals/{goal_id}/messages")).json()
    user_turns = [m["content"] for m in messages if m["role"] == "user"]
    assert user_turns, messages
    assert "Must have Go or Java experience" in user_turns[-1]
    assert ": strict" not in user_turns[-1]
