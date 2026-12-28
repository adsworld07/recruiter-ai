""""Report a problem": what a recruiter tells us from inside the app.

Every report is stored (so nothing depends on email working) and, when
SUPPORT_EMAIL is set, emailed there with the reporter as Reply-To so the
team can answer directly. A report may name a candidate; erasure scrubs
stored reports (domain/erasure.py), but an emailed
copy cannot be recalled.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.user import PilotFeedback
from recruiter_ai.http.deps import DbDep, PrincipalDep, SettingsDep
from recruiter_ai.infra import ratelimit

router = APIRouter(prefix="/v1", tags=["feedback"])
logger = logging.getLogger("recruiter_ai.feedback")

THANKS = "Thanks. The Recruiter AI team reads every report and will reply by email."


class FeedbackIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    # The app path the person was on, e.g. /goals/…; never a full URL.
    page_path: str | None = Field(default=None, max_length=500)


async def email_report(db, principal, settings, report: PilotFeedback) -> None:
    """Email a stored report to SUPPORT_EMAIL, if set, with the reporter as
    Reply-To. Stored either way; a failed email is logged, never raised."""
    from recruiter_ai.communication import emails
    from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider

    if not settings.support_email:
        return
    org = await db.get(Organization, principal.organization_id)
    org_name = org.name if org else ""
    email = emails.problem_report(
        app_url=settings.app_url, who=f"{principal.name or principal.email} ({principal.email}) at {org_name}",
        workspace=org_name or principal.email, page=report.page_path, message=report.message, report_id=str(report.id))
    try:
        await ResendEmailProvider(settings).send_email(
            **email._asdict(), to_email=settings.support_email,
            idempotency_key=f"feedback:{report.id}", reply_to=principal.email,
        )
    except (EmailNotSent, EmailDeliveryUncertain) as exc:
        # Stored either way; the team can read it from the database.
        logger.warning("feedback.email_failed id=%s error=%s", report.id, exc)


@router.post("/feedback", status_code=201)
async def report_problem(
    payload: FeedbackIn, db: DbDep, principal: PrincipalDep, settings: SettingsDep, request: Request
) -> dict[str, Any]:
    await ratelimit.enforce(request, ratelimit.FEEDBACK_PER_USER, str(principal.user_id))
    message = payload.message.strip()
    if not message:
        from recruiter_ai.domain.repositories import DomainError

        raise DomainError("empty_feedback", "Write a few words about what happened.", 422)
    path = (payload.page_path or "").strip() or None
    if path and not path.startswith("/"):
        path = None
    report = PilotFeedback(
        organization_id=principal.organization_id, user_id=principal.user_id, message=message, page_path=path
    )
    db.add(report)
    await db.commit()
    logger.info("feedback.received id=%s organization_id=%s", report.id, principal.organization_id)

    await email_report(db, principal, settings, report)
    return {"id": str(report.id), "message": THANKS}
