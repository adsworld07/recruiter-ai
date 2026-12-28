from enum import StrEnum


class DomainEventType(StrEnum):
    HIRING_GOAL_CREATED = "HiringGoalCreated"
    HIRING_GOAL_UNDERSTOOD = "HiringGoalUnderstood"
    CANDIDATE_CREATED = "CandidateCreated"
    REQUIREMENTS_REPLACED = "RequirementsReplaced"
    ATTENTION_ITEM_CREATED = "AttentionItemCreated"
