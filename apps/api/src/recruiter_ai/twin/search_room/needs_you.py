"""The candidate list's order inside "Needs you" (D42).

`domain.next_step.in_turn` orders the people waiting on the recruiter; where two
or more wait for the same kind of step on one role, they go strongest first, by
the same key the candidate list and the Twin use (`ranking.strength_key`).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.twin.search_room.ranking import strength_key
from recruiter_ai.twin.search_room.tools import load_pool


async def strengths(repo: TenantRepository, people: list[tuple[UUID, Any, UUID]]) -> dict[UUID, tuple]:
    """The candidate list's order (strongest first), keyed by application id, for
    every role where someone waits on the recruiter (D42). One pool read per such
    role, so the number of queries grows with roles, never with people."""
    out: dict[UUID, tuple] = {}
    for goal_id in {goal_id for _, step, goal_id in people if step.who == "you"}:
        for ev in await load_pool(repo, goal_id):
            out[UUID(str(ev.application_id))] = strength_key(ev)
    return out
