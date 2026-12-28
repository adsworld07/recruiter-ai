"""Recruiter decisions and overrides (G-05).

The recruiter has the final say on every candidate. A recruiter decision is a
new, immutable Decision row (created_by = "recruiter:<user id>"); the
application points at it. Undo (within 72 hours) appends another row that
restores the previous state; nothing is ever deleted or edited.

Recording a decision never contacts the candidate. Telling them is a separate
email the recruiter approves word for word (D1, D26: candidate_messages.py).

Outcomes (B-02: offer made, accepted, declined, withdrew, hired) are decisions
too, so they share the same record, timeline and undo.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.enums import AttentionStatus, DecisionType
from recruiter_ai.domain.models.attention import AttentionItem
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.evidence import Decision
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.repositories import DomainError, NotFoundError, TenantRepository

UNDO_WINDOW = timedelta(hours=72)
RECRUITER_POLICY_VERSION = "recruiter-v1"

# action -> (decision_type, lane, timeline title)
ACTIONS: dict[str, tuple[str, str, str]] = {
    "advance": (DecisionType.PROGRESS.value, "1", "Shortlisted"),
    "hold": (DecisionType.HOLD.value, "5", "Put on hold"),
    "reject": (DecisionType.NOT_RELEVANT.value, "3", "Marked not progressing"),
    # B-02: what happened after the interviews.
    "offer_made": (DecisionType.PROGRESS.value, "1", "Offer Made"),
    "offer_accepted": (DecisionType.PROGRESS.value, "1", "Offer Accepted"),
    "offer_declined": (DecisionType.CANDIDATE_OUT.value, "3", "Offer Declined"),
    "withdrew": (DecisionType.CANDIDATE_OUT.value, "3", "Candidate Withdrew"),
    "hired": (DecisionType.PROGRESS.value, "1", "Hired"),
}
# Outcomes are facts about what happened, not a disagreement with the Twin.
OUTCOMES = ("offer_made", "offer_accepted", "offer_declined", "withdrew", "hired")
# These say everything themselves; a reason is welcome but not demanded.
REASON_OPTIONAL = {"offer_made": "Offer made.", "offer_accepted": "Offer accepted.", "hired": "Hired."}
# The candidate is out of the process: nothing more is asked of anyone.
ENDED = ("reject", "offer_declined", "withdrew")
# Attention kinds a decision cannot settle: they need their own explicit action,
# unless the decision ends the process (then nobody is left to ask).
KINDS_NOT_RESOLVED_BY_DECISION = {"screening_approval"}


class DecisionNotAllowed(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__("decision_not_allowed", message, 409)


def recruiter_marker(user_id: UUID) -> str:
    return f"recruiter:{user_id}"


def is_recruiter_decision(decision: Decision) -> bool:
    return (decision.created_by or "").startswith("recruiter")


def standing_action(decision: Decision | None) -> str | None:
    """The recruiter action this decision stands for (advance, reject, hired, ...),
    or None when it is the Twin's view."""
    if decision is None or not is_recruiter_decision(decision) or not (decision.next_action or "").startswith("recruiter_"):
        return None
    return decision.next_action.removeprefix("recruiter_")


def _refuse_out_of_order(action: str, standing: str | None) -> None:
    if action == standing:
        raise DecisionNotAllowed("That is already recorded.")
    if action in ("offer_accepted", "offer_declined") and standing != "offer_made":
        raise DecisionNotAllowed("Record that you made an offer first.")
    if action == "hired" and standing not in ("offer_made", "offer_accepted"):
        raise DecisionNotAllowed("Record the offer before marking this person as hired.")
    if standing == "hired" and action != "withdrew":
        raise DecisionNotAllowed("This person is recorded as hired. Undo that, or record that they withdrew.")


async def stand_twin_decision(session: AsyncSession, app, decision: Decision) -> bool:
    """Make a new Twin decision the current one, unless a recruiter has already
    decided: their call stands, and the new read is kept beside it as the Twin's
    view. Returns whether the Twin's decision now stands."""
    # Read again under a lock: a recruiter may have decided while the Twin was reading.
    await session.flush()
    await session.refresh(app, with_for_update=True)
    if standing_action(await _current_decision(session, app)) is not None:
        return False
    app.current_decision_id = decision.id
    app.current_lane = decision.lane
    return True


def actor_of(decision: Decision) -> str | None:
    head, _, rest = decision.created_by.partition(":")
    return rest or None if head.startswith("recruiter") else None


@dataclass(frozen=True)
class MissedEvidence:
    requirement_id: UUID | None
    note: str


async def _current_decision(session: AsyncSession, app) -> Decision | None:
    return await session.get(Decision, app.current_decision_id) if app.current_decision_id else None


async def _latest_twin_decision(session: AsyncSession, repo: TenantRepository, application_id: UUID) -> Decision | None:
    return (
        await session.execute(
            repo.scoped(
                select(Decision)
                .where(Decision.application_id == application_id, Decision.created_by == "twin")
                .order_by(Decision.created_at.desc()),
                Decision.organization_id,
            )
        )
    ).scalars().first()


async def record_decision(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    application_id: UUID,
    action: str,
    reason: str,
    user_id: UUID,
    user_label: str,
    missed: list[MissedEvidence] | None = None,
) -> Decision:
    if action not in ACTIONS:
        raise DomainError("invalid_action", f"Action must be one of: {', '.join(ACTIONS)}.", 422)
    reason = (reason or "").strip() or REASON_OPTIONAL.get(action, "")
    if len(reason) < 3:
        raise DomainError("reason_required", "A short reason is required for every recruiter decision.", 422)
    # Locked, so two recruiters deciding at once are recorded one after the other.
    app = (
        await session.execute(
            repo.scoped(
                select(CandidateApplication).where(CandidateApplication.id == application_id)
                .with_for_update().execution_options(populate_existing=True),
                CandidateApplication.organization_id,
            )
        )
    ).scalar_one_or_none()
    if app is None:
        raise NotFoundError("Application not found")

    decision_type, lane, title = ACTIONS[action]
    current = await _current_decision(session, app)
    _refuse_out_of_order(action, standing_action(current))
    twin = await _latest_twin_decision(session, repo, application_id)
    override = action not in OUTCOMES and twin is not None and twin.lane != lane
    now = datetime.now(UTC)

    decision = Decision(
        id=uuid4(),
        organization_id=repo.organization_id,
        application_id=application_id,
        hiring_goal_id=app.hiring_goal_id,
        decision_type=decision_type,
        lane=lane,
        eligibility_status=(current.eligibility_status if current else app.eligibility_status) or "pending",
        reason=reason,
        evidence_ids=list(current.evidence_ids) if current else [],
        requirement_states=dict(current.requirement_states) if current else {},
        function_state=current.function_state if current else None,
        next_action=f"recruiter_{action}",
        twin_run_id=None,
        decision_policy_version=RECRUITER_POLICY_VERSION,
        created_by=recruiter_marker(user_id),
        created_at=now,
    )
    session.add(decision)
    await session.flush()

    app.current_decision_id = decision.id
    app.current_lane = lane
    app.waiting_for = "none"

    # Open items this decision answers (e.g. "Ambiguous candidate", "Resume could
    # not be read") are resolved; screening approvals are not (they need an
    # explicit approve/decline).
    items = (
        await session.execute(
            repo.scoped(
                select(AttentionItem).where(
                    AttentionItem.application_id == application_id,
                    AttentionItem.status == AttentionStatus.OPEN.value,
                ),
                AttentionItem.organization_id,
            )
        )
    ).scalars().all()
    for item in items:
        if action not in ENDED and (item.context or {}).get("kind") in KINDS_NOT_RESOLVED_BY_DECISION:
            continue
        item.status = AttentionStatus.RESOLVED.value
        item.context = {
            **(item.context or {}),
            "resolved_by_user_id": str(user_id),
            "resolved_at": now.isoformat(),
            "resolution": f"recruiter decision: {action}",
        }

    if action in ENDED:
        # "They may be the same person as another candidate": closing one of the two answers it.
        for item in (await session.execute(repo.scoped(select(AttentionItem).where(
                AttentionItem.status == AttentionStatus.OPEN.value, AttentionItem.reason == "possible_duplicate",
                AttentionItem.context["other_application_ids"].contains([str(application_id)])), AttentionItem.organization_id))).scalars():
            item.status = AttentionStatus.RESOLVED.value
            item.context = {**(item.context or {}), "resolved_by_user_id": str(user_id), "resolved_at": now.isoformat(),
                            "resolution": "the other entry was closed"}

    withdrawn = await _withdraw_unsent_questions(session, repo, app, user_id, user_label) if action in ENDED else []

    missed_payload = [
        {"requirement_id": str(m.requirement_id) if m.requirement_id else None, "note": m.note.strip()}
        for m in (missed or [])
        if m.note and m.note.strip()
    ]
    session.add(TimelineEvent(
        organization_id=repo.organization_id,
        application_id=application_id,
        twin_run_id=None,
        title=title,
        why=f"{user_label}: {reason}" + "".join(f" What I missed: {m['note']}" for m in missed_payload),
        event_data={
            "decision_id": str(decision.id),
            "action": action,
            "by_user_id": str(user_id),
            "override": override,
            "twin_lane": twin.lane if twin else None,
            "recruiter_lane": lane,
            "previous_decision_id": str(current.id) if current else None,
            # "What did the Twin miss?" (G-05 override capture; feeds the eval inbox later).
            "missed": missed_payload,
            "withdrawn_questions": withdrawn,
        },
        sort_key=int(now.timestamp()),
        actor="recruiter",
    ))
    return decision


async def undo_decision(
    session: AsyncSession,
    repo: TenantRepository,
    *,
    application_id: UUID,
    decision_id: UUID,
    user_id: UUID,
    user_label: str,
) -> Decision:
    app = await repo.get_application(application_id)
    if app is None:
        raise NotFoundError("Application not found")
    target = await session.get(Decision, decision_id)
    if target is None or target.organization_id != repo.organization_id or target.application_id != application_id:
        raise NotFoundError("Decision not found")
    if app.current_decision_id != target.id:
        raise DecisionNotAllowed("Only the current decision can be undone.")
    if standing_action(target) is None or target.created_by.startswith("recruiter-undo:"):
        raise DecisionNotAllowed("Only a recruiter decision can be undone.")
    created = target.created_at if target.created_at.tzinfo else target.created_at.replace(tzinfo=UTC)
    if datetime.now(UTC) - created > UNDO_WINDOW:
        raise DecisionNotAllowed("The 72-hour undo window has passed.")

    previous = (
        await session.execute(
            repo.scoped(
                select(Decision)
                .where(Decision.application_id == application_id, Decision.created_at < target.created_at)
                .order_by(Decision.created_at.desc()),
                Decision.organization_id,
            )
        )
    ).scalars().first()
    # The Twin may have read them again since: undo returns to its newest view.
    if standing_action(previous) is None:
        previous = await _latest_twin_decision(session, repo, application_id) or previous
    now = datetime.now(UTC)
    if previous is None:
        app.current_decision_id = None
        app.current_lane = None
        restored = None
    else:
        restored = Decision(
            id=uuid4(),
            organization_id=repo.organization_id,
            application_id=application_id,
            hiring_goal_id=previous.hiring_goal_id,
            decision_type=previous.decision_type,
            lane=previous.lane,
            eligibility_status=previous.eligibility_status,
            reason=previous.reason,
            evidence_ids=list(previous.evidence_ids),
            requirement_states=dict(previous.requirement_states),
            function_state=previous.function_state,
            # A recruiter's earlier call stands again as theirs; a Twin view is marked as restored.
            next_action=previous.next_action if standing_action(previous) else f"undo_restored:{previous.id}",
            twin_run_id=previous.twin_run_id,
            decision_policy_version=previous.decision_policy_version,
            created_by=f"recruiter-undo:{user_id}",
            created_at=now,
        )
        session.add(restored)
        await session.flush()
        app.current_decision_id = restored.id
        app.current_lane = restored.lane
    await _restore_withdrawn_questions(session, repo, app, target)

    session.add(TimelineEvent(
        organization_id=repo.organization_id,
        application_id=application_id,
        twin_run_id=None,
        title="Decision undone",
        why=f"{user_label} undid the decision: {target.reason}",
        event_data={
            "undone_decision_id": str(target.id),
            "restored_from_decision_id": str(previous.id) if previous else None,
            "by_user_id": str(user_id),
        },
        sort_key=int(now.timestamp()),
        actor="recruiter",
    ))
    return restored or target


def describe(decision: Decision, *, is_current: bool) -> dict[str, Any]:
    created = decision.created_at if decision.created_at.tzinfo else decision.created_at.replace(tzinfo=UTC)
    by_recruiter = is_recruiter_decision(decision)
    action = standing_action(decision)
    restored = decision.created_by.startswith("recruiter-undo:")
    return {
        "id": str(decision.id),
        "by": "recruiter" if by_recruiter else "twin",
        "by_user_id": actor_of(decision),
        "action": action,
        "decision_type": decision.decision_type,
        "lane": decision.lane,
        "reason": decision.reason,
        "created_at": created.isoformat(),
        "is_current": is_current,
        "undoable": bool(
            is_current and action is not None and not restored and datetime.now(UTC) - created <= UNDO_WINDOW
        ),
        "is_undo_restore": restored,
    }


async def _withdraw_unsent_questions(
    session: AsyncSession, repo: TenantRepository, app: CandidateApplication, user_id: UUID, user_label: str
) -> list[str]:
    """Their process has ended, so a screening question that never went out is not
    asked. One that was sent, or may have been, is left as it is."""
    from recruiter_ai.domain.enums import CommunicationStatus, InvestigationStatus, ScreeningSessionStatus
    from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication, ScreeningSession

    unsent = (CommunicationStatus.PENDING_APPROVAL.value, CommunicationStatus.APPROVED.value, CommunicationStatus.FAILED.value)
    rows = (await session.execute(
        select(InvestigationCommunication, Investigation)
        .join(Investigation, Investigation.id == InvestigationCommunication.investigation_id)
        .where(Investigation.organization_id == repo.organization_id, Investigation.application_id == app.id,
               InvestigationCommunication.status.in_(unsent))
        .with_for_update(of=InvestigationCommunication))).all()
    now = datetime.now(UTC)
    for comm, inv in rows:
        comm.status, comm.declined_by_user_id, comm.declined_at = CommunicationStatus.DECLINED.value, user_id, now
        inv.status = InvestigationStatus.CANCELLED.value
        for s in (await session.execute(select(ScreeningSession).where(ScreeningSession.investigation_id == inv.id))).scalars():
            s.status, s.stopping_reason = ScreeningSessionStatus.CANCELLED.value, "Their process ended"
    if rows:
        session.add(TimelineEvent(
            organization_id=repo.organization_id, application_id=app.id, twin_run_id=None,
            title="Screening Question Withdrawn",
            why=f"{user_label} ended their process before the question was sent. The candidate was not contacted about it.",
            event_data={"withdrawn_by_user_id": str(user_id)}, sort_key=int(now.timestamp()), actor="recruiter"))
    return [str(comm.id) for comm, _ in rows]


async def _restore_withdrawn_questions(
    session: AsyncSession, repo: TenantRepository, app: CandidateApplication, undone: Decision
) -> None:
    """Undo brings back the questions that decision withdrew, always unapproved:
    the recruiter approves them again before anything is sent."""
    from recruiter_ai.domain.enums import CommunicationStatus, InvestigationStatus, ScreeningSessionStatus
    from recruiter_ai.domain.models.hiring import HiringGoal
    from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication, ScreeningSession

    data = (await session.execute(repo.scoped(
        select(TimelineEvent.event_data).where(
            TimelineEvent.application_id == app.id, TimelineEvent.event_data["decision_id"].astext == str(undone.id)),
        TimelineEvent.organization_id))).scalars().first() or {}
    ids = [UUID(i) for i in data.get("withdrawn_questions") or []]
    goal = await session.get(HiringGoal, app.hiring_goal_id)
    if not ids or goal is None or goal.status in ("closed", "achieved"):
        return
    rows = (await session.execute(
        select(InvestigationCommunication, Investigation)
        .join(Investigation, Investigation.id == InvestigationCommunication.investigation_id)
        .where(Investigation.organization_id == repo.organization_id, InvestigationCommunication.id.in_(ids),
               InvestigationCommunication.status == CommunicationStatus.DECLINED.value)
        .with_for_update(of=InvestigationCommunication))).all()
    for comm, inv in rows:
        comm.status, comm.error_detail = CommunicationStatus.PENDING_APPROVAL.value, None
        comm.declined_by_user_id = comm.declined_at = None
        comm.approved_by_user_id = comm.approved_at = comm.approved_question_id = comm.approved_recipient_email = None
        inv.status = InvestigationStatus.WAITING.value
        for s in (await session.execute(select(ScreeningSession).where(ScreeningSession.investigation_id == inv.id))).scalars():
            s.status, s.stopping_reason = ScreeningSessionStatus.WAITING.value, None
        app.waiting_for = "recruiter"
        session.add(AttentionItem(
            organization_id=repo.organization_id, hiring_goal_id=app.hiring_goal_id, application_id=app.id,
            status=AttentionStatus.OPEN.value, priority="attention", reason="screening_approval_required",
            context={"kind": "screening_approval", "communication_id": str(comm.id), "investigation_id": str(inv.id),
                     "title": "Approve screening question",
                     "description": "I drafted a screening question. Nothing is sent to the candidate until you approve it."}))


async def withdraw_rejection_after_undo(
    session: AsyncSession, repo: TenantRepository, *, application_id: UUID, user_id: UUID
) -> str | None:
    """Undoing "not progressing" withdraws an unsent rejection email (D26).

    Undo never claims to recall an email: if one may already have reached the
    candidate, the returned notice says so."""
    from recruiter_ai.domain.candidate_messages import CANCELLABLE, MessageKind, MessageStatus, may_reach_candidate
    from recruiter_ai.domain.models.journey import CandidateMessage

    rows = (
        await session.execute(
            repo.scoped(
                select(CandidateMessage)
                .where(
                    CandidateMessage.application_id == application_id,
                    CandidateMessage.kind == MessageKind.REJECTION.value,
                    CandidateMessage.status != MessageStatus.CANCELLED.value,
                )
                .with_for_update(),
                CandidateMessage.organization_id,
            )
        )
    ).scalars().all()
    notice = None
    now = datetime.now(UTC)
    for msg in rows:
        if msg.status in CANCELLABLE:
            msg.status = MessageStatus.CANCELLED.value
            msg.cancelled_by_user_id, msg.cancelled_at, msg.updated_at = user_id, now, now
            notice = "The rejection email had not been sent; it was withdrawn."
        elif may_reach_candidate(msg):
            notice = (
                "The rejection email was already sent (or may have been) and cannot be recalled. "
                "Undo changes only your decision in Recruiter AI; contact the candidate if needed."
            )
    return notice
