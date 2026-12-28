from enum import StrEnum


class MembershipRole(StrEnum):
    # G-16: admins manage the team and workspace settings; recruiters do all
    # hiring work. Both see the same searches and candidates.
    ADMIN = "admin"
    RECRUITER = "recruiter"


class HiringGoalStatus(StrEnum):
    DRAFT = "draft"
    JOB_DRAFTED = "job_drafted"
    JOB_CONFIRMED = "job_confirmed"
    EVALUATION_GENERATING = "evaluation_generating"
    EVALUATION_DRAFTED = "evaluation_drafted"
    EVALUATION_CONFIRMED = "evaluation_confirmed"
    PUBLISHED = "published"
    PAUSED = "paused"
    ACHIEVED = "achieved"
    CLOSED = "closed"


class GoalType(StrEnum):
    HIRE = "hire"


class RequirementImportance(StrEnum):
    MUST_HAVE = "must_have"
    PREFERRED = "preferred"
    NICE_TO_HAVE = "nice_to_have"


class RequirementType(StrEnum):
    SKILL = "skill"
    EXPERIENCE = "experience"
    FUNCTION = "function"
    CONSTRAINT = "constraint"
    QUALITY = "quality"
    OTHER = "other"


class RequirementSource(StrEnum):
    RECRUITER = "recruiter"
    TWIN_EXTRACTED = "twin_extracted"
    CONFIRMED = "confirmed"


class ConfirmationState(StrEnum):
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class CandidateSource(StrEnum):
    MANUAL = "manual"
    UPLOAD = "upload"
    PUBLIC_APPLICATION = "public_application"
    CSV_IMPORT = "csv_import"
    EMAIL = "email"  # B-16: forwarded to the role's address
    GREENHOUSE_IMPORT = "greenhouse_import"


class ApplicationStage(StrEnum):
    APPLIED = "applied"
    # D32: added by the recruiter and not yet applied. Never read or judged
    # until they apply (through an invitation, or the job page).
    SOURCED = "sourced"


class EligibilityStatus(StrEnum):
    PENDING = "pending"
    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    NOT_ASSESSABLE = "not_assessable"


class WaitingFor(StrEnum):
    NONE = "none"
    RECRUITER = "recruiter"
    SCREENING_RESPONSE = "screening_response"


class AttentionPriority(StrEnum):
    ATTENTION = "attention"


class AttentionStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"


class PolicyVerdict(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    ASK_HUMAN = "ask_human"


class SideEffect(StrEnum):
    NONE = "none"
    INTERNAL = "internal"
    EXTERNAL = "external"


class EvidenceState(StrEnum):
    SUPPORTED = "supported"
    PARTIALLY_SUPPORTED = "partially_supported"
    ADJACENT = "adjacent"
    UNKNOWN = "unknown"
    ABSENT = "absent"
    CONTRADICTED = "contradicted"
    NOT_ASSESSABLE = "not_assessable"


class CandidateFunctionMatch(StrEnum):
    KNOWN_MATCH = "known_match"
    KNOWN_MISMATCH = "known_mismatch"
    UNCERTAIN = "uncertain"
    UNKNOWN = "unknown"


class DecisionType(StrEnum):
    NOT_RELEVANT = "not_relevant"
    PROMISING = "promising"
    NEEDS_INVESTIGATION = "needs_investigation"
    HOLD = "hold"
    PROGRESS = "progress"
    # J2: shown as "Recruiter Review" (lane 4); never a candidate question.
    RECRUITER_REVIEW = "recruiter_review"
    # B-02: the candidate ended it (withdrew, or declined the offer). Not a judgment of them.
    CANDIDATE_OUT = "candidate_out"


class Lane(StrEnum):
    LANE_1 = "1"
    LANE_2 = "2"
    LANE_3 = "3"
    LANE_4 = "4"
    LANE_5 = "5"


class TwinRunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TimelineEventType(StrEnum):
    CANDIDATE_RECEIVED = "candidate_received"
    PROFILE_UNDERSTOOD = "profile_understood"
    ROLE_FIT_INVESTIGATED = "role_fit_investigated"
    DECISION_UPDATED = "decision_updated"
    IMPORTANT_QUESTION_FOUND = "important_question_found"
    INVESTIGATION_STARTED = "investigation_started"
    SCREENING_PREPARED = "screening_prepared"
    WAITING_FOR_RESPONSE = "waiting_for_response"
    CANDIDATE_RESPONDED = "candidate_responded"
    EVIDENCE_UPDATED = "evidence_updated"
    SCREENING_STARTED = "screening_started"
    SCREENING_COMPLETED = "screening_completed"
    SCREENING_QUESTION_ASKED = "screening_question_asked"


class ProcessingJobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    RETRY_WAIT = "retry_wait"
    WAITING = "waiting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ProcessingJobStage(StrEnum):
    RECEIVED = "received"
    PARSING = "parsing"
    PARSED = "parsed"
    UNDERSTANDING = "understanding"
    UNDERSTOOD = "understood"
    VERIFYING = "verifying"
    VERIFIED = "verified"
    JUDGING = "judging"
    INVESTIGATION_PLANNING = "investigation_planning"
    SCREENING_PLANNING = "screening_planning"
    EVALUATING_RESPONSE = "evaluating_response"
    COMPLETED = "completed"

class InvestigationStatus(StrEnum):
    PROPOSED = "proposed"
    PLANNED = "planned"
    EXECUTING = "executing"
    WAITING = "waiting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

class InvestigationTargetType(StrEnum):
    REQUIREMENT = "requirement"
    FUNCTION = "function"

class InvestigationMethod(StrEnum):
    SCREENING = "screening"


class CommunicationStatus(StrEnum):
    r"""Screening communication lifecycle (T4, G-04).

    pending_approval -> approved -> sending -> sent
                                         \-> failed   (confirmed not sent; retryable)
                                 sending stays when delivery is uncertain
                                 (recruiter confirms sent / not sent)
    pending_approval | approved | failed -> declined (terminal)
    PREPARED is legacy (pre-T4) and is never sendable.
    """

    PREPARED = "prepared"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    DECLINED = "declined"


class PublicJobStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    CLOSED = "closed"


class ScreeningSessionStatus(StrEnum):
    PLANNED = "planned"
    ACTIVE = "active"
    WAITING = "waiting"
    COMPLETE = "complete"
    ABANDONED = "abandoned"
    FAILED = "failed"
    # Recruiter declined the screening question (T4); never re-triggers evaluation.
    CANCELLED = "cancelled"

