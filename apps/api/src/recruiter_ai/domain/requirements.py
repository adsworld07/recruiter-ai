from __future__ import annotations

from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from recruiter_ai.domain.enums import (
    ConfirmationState,
    RequirementImportance,
    RequirementSource,
    RequirementType,
)


class RequirementDraft(BaseModel):
    stable_id: UUID | None = None
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    importance: RequirementImportance
    type: RequirementType
    evidence_needed: str | None = None
    function_hint: str | None = None
    source: RequirementSource
    confirmation_state: ConfirmationState


def normalize_twin_extracted(draft: RequirementDraft) -> RequirementDraft:
    """Twin-extracted requirements are always proposed. Recruiter confirmation is explicit.

    Importance the Twin suggests is preserved for inspection, but confirmation_state
    cannot be confirmed/rejected by the model. Must-haves from JD fluff stay reviewable.
    """
    if draft.source != RequirementSource.TWIN_EXTRACTED:
        return draft
    return draft.model_copy(
        update={
            "confirmation_state": ConfirmationState.PROPOSED,
            "source": RequirementSource.TWIN_EXTRACTED,
        }
    )


def assert_requirement_write(draft: RequirementDraft) -> None:
    if draft.source == RequirementSource.TWIN_EXTRACTED and draft.confirmation_state != ConfirmationState.PROPOSED:
        # Recruiter is confirming or rejecting a Twin proposal — source becomes confirmed/stays extracted
        if draft.confirmation_state == ConfirmationState.CONFIRMED:
            return
        if draft.confirmation_state == ConfirmationState.REJECTED:
            return
    if (
        draft.source == RequirementSource.CONFIRMED
        and draft.confirmation_state != ConfirmationState.CONFIRMED
    ):
        raise ValueError("source=confirmed requires confirmation_state=confirmed")


def bump_requirement_rows(
    *,
    organization_id: UUID,
    hiring_goal_id: UUID,
    new_version: int,
    drafts: list[RequirementDraft],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for draft in drafts:
        assert_requirement_write(draft)
        normalized = (
            normalize_twin_extracted(draft)
            if draft.source == RequirementSource.TWIN_EXTRACTED
            and draft.confirmation_state == ConfirmationState.PROPOSED
            else draft
        )
        source = normalized.source
        if normalized.confirmation_state == ConfirmationState.CONFIRMED and source == RequirementSource.TWIN_EXTRACTED:
            source = RequirementSource.CONFIRMED
        rows.append(
            {
                "id": uuid4(),
                "stable_id": normalized.stable_id or uuid4(),
                "organization_id": organization_id,
                "hiring_goal_id": hiring_goal_id,
                "version": new_version,
                "name": normalized.name,
                "description": normalized.description,
                "function_hint": normalized.function_hint,
                "importance": normalized.importance.value,
                "type": normalized.type.value,
                "evidence_needed": normalized.evidence_needed,
                "source": source.value if isinstance(source, RequirementSource) else source,
                "confirmation_state": normalized.confirmation_state.value,
            }
        )
    return rows
