"""Hand-built decision histories for the pilot quality tests (D78) and the demo seed (scripts/seed_demo.py).

Writes the same rows the product writes (decisions, timeline events for an
undo, processing jobs, interview feedback), directly, so a test can say
exactly what happened to each application. Synthetic people only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from recruiter_ai.domain.models.candidate import Candidate, CandidateApplication, CandidateProcessingJob
from recruiter_ai.domain.models.evidence import Decision, ResumeArtifact
from recruiter_ai.domain.models.hiring import HiringGoal, Role
from recruiter_ai.domain.models.journey import InterviewFeedback
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.twin_run import TimelineEvent
from recruiter_ai.domain.models.user import Membership, User

# Step kinds:
#   ("twin", lane[, minutes after the application was added])  the Twin's read
#   ("rejudge", lane)                                          an interview re-judgment of the latest Twin call
#   ("recruiter", action)                      advance, hold, reject, offer_made, hired, withdrew
#   ("undo",)                                                  undo the latest recruiter decision
#   ("failed_read",)                                           the resume could not be read
#   ("feedback",)                                              submitted interview feedback
Step = tuple[Any, ...]


@dataclass
class Workspace:
    organization_id: UUID
    user_id: UUID


async def workspace(
    db: AsyncSession, name: str, *, account_status: str = "active", email: str | None = None
) -> Workspace:
    org = Organization(id=uuid4(), name=name, account_status=account_status)
    user = User(
        id=uuid4(), email=email or f"lead+{uuid4().hex[:8]}@example.invalid", password_hash="x", name=f"{name} lead"
    )
    db.add_all([org, user])
    await db.flush()
    db.add(Membership(organization_id=org.id, user_id=user.id, role="admin"))
    await db.flush()
    return Workspace(org.id, user.id)


async def role(db: AsyncSession, ws: Workspace, title: str, function_label: str | None) -> UUID:
    goal = HiringGoal(
        id=uuid4(),
        organization_id=ws.organization_id,
        created_by=ws.user_id,
        title=title,
        description_raw=title,
        status="published",
    )
    db.add(goal)
    await db.flush()
    db.add(
        Role(
            organization_id=ws.organization_id,
            hiring_goal_id=goal.id,
            function_label=function_label,
            function_confidence="high" if function_label else "unknown",
        )
    )
    await db.flush()
    return goal.id


async def application(
    db: AsyncSession,
    ws: Workspace,
    goal_id: UUID,
    steps: list[Step],
    *,
    added: datetime | None = None,
    person: dict[str, str] | None = None,
) -> UUID:
    """One synthetic application and what happened to it, in order. Returns its ID."""
    added = added or datetime.now(UTC) - timedelta(days=2)
    person = person or {}
    cand = Candidate(
        organization_id=ws.organization_id,
        name=person.get("name", "Synthetic Person"),
        email=person.get("email", f"p{uuid4().hex[:8]}@example.invalid"),
        source="manual",
        normalized_profile={"phone": person.get("phone", "+91 98765 43210")},
    )
    db.add(cand)
    await db.flush()
    app = CandidateApplication(
        organization_id=ws.organization_id,
        candidate_id=cand.id,
        hiring_goal_id=goal_id,
        source="manual",
        created_at=added,
        updated_at=added,
    )
    db.add(app)
    await db.flush()
    resume = ResumeArtifact(
        organization_id=ws.organization_id,
        candidate_id=cand.id,
        application_id=app.id,
        s3_key=f"fake/{app.id}",
        content_sha256=uuid4().hex,
        parse_status="parsed",
        extracted_text=person.get("resume", "Synthetic resume text."),
    )
    db.add(resume)
    await db.flush()

    clock = added
    last_twin: Decision | None = None
    recruiter_stack: list[Decision] = []
    current: Decision | None = None
    for step in steps:
        kind = step[0]
        clock = clock + timedelta(minutes=step[2] if kind == "twin" and len(step) > 2 else 5)
        if kind in ("twin", "rejudge"):
            d = _decision(
                ws,
                app,
                lane=step[1],
                by="twin",
                next_action="review",
                at=clock,
                supersedes=last_twin.id if kind == "rejudge" and last_twin else None,
                reason=person.get("reason", "Synthetic read."),
            )
            db.add(d)
            await db.flush()
            last_twin = d
            current = d
        elif kind == "recruiter":
            from recruiter_ai.domain.recruiter_decisions import ACTIONS

            _type, lane, title = ACTIONS[step[1]]
            d = _decision(
                ws,
                app,
                lane=lane,
                by=f"recruiter:{ws.user_id}",
                next_action=f"recruiter_{step[1]}",
                at=clock,
                decision_type=_type,
            )
            db.add(d)
            await db.flush()
            db.add(
                TimelineEvent(
                    organization_id=ws.organization_id,
                    application_id=app.id,
                    title=title,
                    why=f"Recruiter: {person.get('name', 'someone')}",
                    actor="recruiter",
                    event_data={"decision_id": str(d.id), "action": step[1]},
                    sort_key=int(clock.timestamp()),
                    created_at=clock,
                )
            )
            recruiter_stack.append(d)
            current = d
        elif kind == "undo":
            target = recruiter_stack.pop()
            restore_from = recruiter_stack[-1] if recruiter_stack else last_twin
            if restore_from is not None:
                d = _decision(
                    ws,
                    app,
                    lane=restore_from.lane,
                    by=f"recruiter-undo:{ws.user_id}",
                    next_action=restore_from.next_action
                    if restore_from.created_by.startswith("recruiter:")
                    else f"undo_restored:{restore_from.id}",
                    at=clock,
                )
                db.add(d)
                await db.flush()
                current = d
            db.add(
                TimelineEvent(
                    organization_id=ws.organization_id,
                    application_id=app.id,
                    title="Decision undone",
                    why="Undone.",
                    actor="recruiter",
                    event_data={"undone_decision_id": str(target.id), "by_user_id": str(ws.user_id)},
                    sort_key=int(clock.timestamp()),
                    created_at=clock,
                )
            )
        elif kind == "failed_read":
            db.add(
                CandidateProcessingJob(
                    organization_id=ws.organization_id,
                    hiring_goal_id=goal_id,
                    application_id=app.id,
                    resume_artifact_id=resume.id,
                    status="failed",
                    last_error_code="parse_failed",
                    created_at=clock,
                    updated_at=clock,
                )
            )
        elif kind == "feedback":
            db.add(
                InterviewFeedback(
                    organization_id=ws.organization_id,
                    application_id=app.id,
                    hiring_goal_id=goal_id,
                    status="submitted",
                    interviewer_name="Interviewer",
                    interview_type="Technical",
                    author_user_id=ws.user_id,
                    submitted_at=clock,
                    created_at=clock,
                    updated_at=clock,
                )
            )
        else:
            raise ValueError(f"unknown step {step!r}")
    if current is not None:
        app.current_decision_id, app.current_lane = current.id, current.lane
    await db.flush()
    return app.id


def _decision(
    ws: Workspace,
    app: CandidateApplication,
    *,
    lane: str,
    by: str,
    next_action: str,
    at: datetime,
    supersedes: UUID | None = None,
    decision_type: str = "promising",
    reason: str = "Synthetic.",
) -> Decision:
    return Decision(
        id=uuid4(),
        organization_id=ws.organization_id,
        application_id=app.id,
        hiring_goal_id=app.hiring_goal_id,
        decision_type=decision_type,
        lane=lane,
        eligibility_status="pending",
        reason=reason,
        evidence_ids=[],
        requirement_states={},
        function_state=None,
        next_action=next_action,
        twin_run_id=None,
        decision_policy_version="test",
        supersedes_decision_id=supersedes,
        created_by=by,
        created_at=at,
    )
