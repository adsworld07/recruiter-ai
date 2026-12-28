from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from pydantic import BaseModel

from recruiter_ai.domain.enums import SideEffect
from recruiter_ai.policy.engine import PolicyDecision, evaluate_action


class Tool(Protocol):
    name: str
    side_effect: SideEffect

    async def run(self, arguments: Mapping[str, Any]) -> Mapping[str, Any]: ...


class ToolSpec(BaseModel):
    name: str
    description: str
    side_effect: SideEffect
    action_type: str


def authorize_tool(spec: ToolSpec) -> PolicyDecision:
    return evaluate_action(side_effect=spec.side_effect, action_type=spec.action_type)


class ToolDeniedError(Exception):
    def __init__(self, spec: ToolSpec, decision: PolicyDecision) -> None:
        super().__init__(decision.reason)
        self.spec = spec
        self.decision = decision


async def invoke(tool: Tool, spec: ToolSpec, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
    decision = authorize_tool(spec)
    if decision.verdict.value != "allow":
        raise ToolDeniedError(spec, decision)
    return await tool.run(arguments)


INTERNAL_TOOLS: list[ToolSpec] = [
    ToolSpec(
        name="get_hiring_goal",
        description="Load a hiring goal",
        side_effect=SideEffect.NONE,
        action_type="get_hiring_goal",
    ),
    ToolSpec(
        name="create_attention_item",
        description="Create recruiter attention when the Twin cannot determine function",
        side_effect=SideEffect.INTERNAL,
        action_type="create_attention_item",
    ),
]
