from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.enums import AttentionPriority, AttentionStatus
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.repositories import TenantRepository


class UnknownFunctionAttention(BaseModel):
    reason: str = "Function could not be determined from available evidence"
    context: dict[str, str] = Field(default_factory=dict)


async def create_unknown_function_attention(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    hiring_goal_id: UUID,
    application_id: UUID,
    detail: str | None = None,
) -> AttentionItem:
    """Do not assume function compatibility. Escalate to the recruiter."""
    existing = await repo.list_open_attention(application_id)
    for item in existing:
        if item.context.get("kind") == "unknown_function":
            return item
    item = AttentionItem(
        organization_id=repo.organization_id,
        hiring_goal_id=hiring_goal_id,
        application_id=application_id,
        priority=AttentionPriority.ATTENTION.value,
        reason=detail or UnknownFunctionAttention().reason,
        context={"kind": "unknown_function"},
        status=AttentionStatus.OPEN.value,
    )
    session.add(item)
    await session.flush()
    return item
