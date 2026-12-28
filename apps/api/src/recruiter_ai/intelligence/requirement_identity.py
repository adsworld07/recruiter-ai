"""Deterministic requirement identity for LLM outputs (J1, G-03).

Identity rules
1. Each evaluation run gives the requirements stable keys R1..Rn in their
   stored order (requirements of one version are ordered by creation time).
   Prompts list requirements by key, and evidence shown to the judge is
   labelled with the same keys, so the model never maps UUIDs to names.
2. A model output refers to a requirement by `requirement_key`. If the key is
   missing or unknown, an exact (trimmed, case-sensitive) `requirement_name`
   match is accepted. Nothing fuzzy is ever used.
3. Evidence whose requirement cannot be resolved is not stored; it is counted
   in the run trace instead of being attached to no requirement.
4. Judgments are reconciled to exactly one per requirement:
   - duplicates with the same state are merged (the first is kept);
   - duplicates with conflicting states become NOT_ASSESSABLE;
   - a requirement the model did not judge gets a synthesized NOT_ASSESSABLE.
   NOT_ASSESSABLE on a must-have keeps the candidate PENDING (never ELIGIBLE,
   never INELIGIBLE).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from recruiter_ai.domain.enums import EvidenceState


class _Req(Protocol):
    name: str
    description: str | None
    importance: str


def assign_keys(requirements: Sequence[Any]) -> dict[str, Any]:
    return {f"R{i}": req for i, req in enumerate(requirements, start=1)}


def render_requirement_list(keyed: dict[str, Any]) -> str:
    return "\n".join(
        f"- {key}: {req.name} ({req.importance}): {req.description or req.name}" for key, req in keyed.items()
    )


KEY_INSTRUCTION = (
    "Each requirement has a key such as R1. In every span or judgment, set `requirement_key` to that "
    "exact key. Return exactly one judgment per requirement key."
)


def resolve(keyed: dict[str, Any], requirement_key: str | None, requirement_name: str | None) -> Any | None:
    if requirement_key:
        req = keyed.get(requirement_key.strip())
        if req is not None:
            return req
    if requirement_name:
        wanted = requirement_name.strip()
        matches = [req for req in keyed.values() if req.name.strip() == wanted]
        if len(matches) == 1:
            return matches[0]
    return None


def key_for(keyed: dict[str, Any], requirement_id: Any) -> str | None:
    for key, req in keyed.items():
        if req.id == requirement_id:
            return key
    return None


@dataclass
class Reconciled:
    requirement: Any
    judgment: Any | None  # the model's judgment, or None when synthesized
    issue: str | None = None  # "missing" | "conflicting" | None


@dataclass
class ReconcileStats:
    unresolved: int = 0
    duplicates_merged: int = 0
    conflicting: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    def as_trace(self) -> dict[str, Any]:
        return {
            "unresolved_requirement_refs": self.unresolved,
            "duplicate_judgments_merged": self.duplicates_merged,
            "conflicting_requirement_keys": self.conflicting,
            "missing_requirement_keys": self.missing,
        }


def _state(judgment: Any) -> str:
    state = judgment.state
    return state.value if hasattr(state, "value") else str(state)


def reconcile_judgments(keyed: dict[str, Any], judgments: Sequence[Any]) -> tuple[list[Reconciled], ReconcileStats]:
    stats = ReconcileStats()
    grouped: dict[str, list[Any]] = {key: [] for key in keyed}
    for j in judgments:
        req = resolve(keyed, getattr(j, "requirement_key", None), getattr(j, "requirement_name", None))
        if req is None:
            stats.unresolved += 1
            continue
        grouped[key_for(keyed, req.id)].append(j)

    result: list[Reconciled] = []
    for key, req in keyed.items():
        found = grouped[key]
        if not found:
            stats.missing.append(key)
            result.append(Reconciled(requirement=req, judgment=None, issue="missing"))
        elif len({_state(j) for j in found}) > 1:
            stats.conflicting.append(key)
            result.append(Reconciled(requirement=req, judgment=None, issue="conflicting"))
        else:
            stats.duplicates_merged += len(found) - 1
            result.append(Reconciled(requirement=req, judgment=found[0]))
    return result, stats


SYNTHESIZED_REASONS = {
    "missing": "No judgment was returned for this requirement, so it could not be assessed.",
    "conflicting": "Conflicting judgments were returned for this requirement, so it could not be assessed.",
}

NOT_ASSESSABLE = EvidenceState.NOT_ASSESSABLE.value
