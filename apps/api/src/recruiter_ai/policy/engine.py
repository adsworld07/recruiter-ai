from __future__ import annotations

from recruiter_ai.domain.enums import PolicyVerdict, SideEffect


class PolicyDecision:
    def __init__(self, verdict: PolicyVerdict, reason: str) -> None:
        self.verdict = verdict
        self.reason = reason


def evaluate_action(*, side_effect: SideEffect, action_type: str) -> PolicyDecision:
    """Phase 1: no outbound/external side effects. Internal persist is allowed."""
    if side_effect == SideEffect.EXTERNAL:
        return PolicyDecision(
            PolicyVerdict.DENY,
            "External actions are not authorized in this runtime version",
        )
    if side_effect == SideEffect.NONE:
        return PolicyDecision(PolicyVerdict.ALLOW, "Read-only tool")
    if action_type in {
        "store_evidence",
        "store_requirement_judgment",
        "store_decision",
        "emit_timeline_event",
        "create_attention_item",
        "persist_hiring_goal",
        "persist_requirements",
        "persist_candidate_application",
    }:
        return PolicyDecision(PolicyVerdict.ALLOW, "Internal persist")
    return PolicyDecision(PolicyVerdict.DENY, f"Action {action_type} is not authorized")
