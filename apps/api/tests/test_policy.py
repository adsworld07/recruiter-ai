from recruiter_ai.domain.enums import SideEffect
from recruiter_ai.policy.engine import evaluate_action
from recruiter_ai.tools.base import ToolSpec, authorize_tool
from recruiter_ai.twin.runtime import ContextSnapshot


def test_policy_denies_external_actions() -> None:
    decision = evaluate_action(side_effect=SideEffect.EXTERNAL, action_type="send_message")
    assert decision.verdict.value == "deny"


def test_policy_allows_internal_attention() -> None:
    spec = ToolSpec(
        name="create_attention_item",
        description="x",
        side_effect=SideEffect.INTERNAL,
        action_type="create_attention_item",
    )
    assert authorize_tool(spec).verdict.value == "allow"


def test_twin_run_snapshot_has_no_resume_text() -> None:
    snap = ContextSnapshot(hiring_goal_id=None, requirements_version=1)
    dumped = snap.model_dump()
    assert "resume_text" not in dumped
