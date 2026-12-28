from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from recruiter_ai.events.types import DomainEventType


@dataclass(frozen=True)
class DomainEvent:
    type: DomainEventType
    organization_id: UUID
    payload: dict[str, Any]


def hiring_goal_created(organization_id: UUID, hiring_goal_id: UUID) -> DomainEvent:
    return DomainEvent(
        DomainEventType.HIRING_GOAL_CREATED,
        organization_id,
        {"hiring_goal_id": str(hiring_goal_id)},
    )
