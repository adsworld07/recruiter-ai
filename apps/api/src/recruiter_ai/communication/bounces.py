"""An email the provider accepted, then could not deliver (a bounce).

The provider tells us through its webhook ("email.bounced", with the id it
gave the email when we sent it). The email is then recorded as not received:
its status becomes FAILED with a note that starts with BOUNCED_PREFIX, which
the delivery states read as "bounced". A bounce is never retried on its own:
the address is the problem, so the recruiter checks it first.

Nothing here contacts anyone.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from recruiter_ai.domain.enums import CommunicationStatus
from recruiter_ai.domain.models.candidate import CandidateApplication
from recruiter_ai.domain.models.investigation import Investigation, InvestigationCommunication
from recruiter_ai.domain.models.journey import CandidateMessage
from recruiter_ai.domain.models.twin_run import TimelineEvent

logger = logging.getLogger(__name__)

BOUNCED_PREFIX = "Bounced:"


def is_bounced(error_detail: str | None) -> bool:
    return (error_detail or "").startswith(BOUNCED_PREFIX)


def _reason(data: dict[str, Any]) -> str:
    """The provider's reason, in a few plain words, never a code."""
    bounce = data.get("bounce") if isinstance(data.get("bounce"), dict) else {}
    kind = str(bounce.get("type") or "").lower()
    if kind in ("permanent", "hard"):
        return "the address doesn't accept mail"
    if kind in ("transient", "soft"):
        return "their mailbox turned it away for now"
    return "the address didn't accept it"


async def record_bounce(session, data: dict[str, Any]) -> bool:
    """Mark the email with this provider id as bounced. True if one was found.

    Idempotent: a second report of the same bounce changes nothing."""
    provider_id = data.get("email_id") or data.get("id")
    if not isinstance(provider_id, str) or not provider_id:
        return False
    reason = _reason(data)
    now = datetime.now(UTC)

    msg = (await session.execute(
        select(CandidateMessage).where(CandidateMessage.provider_message_id == provider_id).with_for_update()
    )).scalar_one_or_none()
    if msg is not None:
        if is_bounced(msg.error_detail):
            return True
        from recruiter_ai.communication.message_tasks import _KIND_LABEL, _event

        msg.status = "failed"
        msg.delivery_uncertain = False
        msg.error_detail = f"{BOUNCED_PREFIX} {reason}."
        msg.updated_at = now
        label = _KIND_LABEL.get(msg.kind, "email")
        session.add(_event(
            msg, f"{label.capitalize()} bounced",
            f"{msg.recipient_email or 'The address'} didn't receive it: {reason}. Check the address before writing again.",
            actor="system",
        ))
        logger.info("email_bounced message=%s", msg.id)
        return True

    comm = (await session.execute(
        select(InvestigationCommunication)
        .where(InvestigationCommunication.provider_message_id == provider_id).with_for_update()
    )).scalar_one_or_none()
    if comm is None:
        logger.info("email_bounce_unmatched provider_id=%s", provider_id)
        return False
    if is_bounced(comm.error_detail):
        return True
    comm.status = CommunicationStatus.FAILED.value
    comm.error_detail = f"{BOUNCED_PREFIX} {reason}."
    inv = await session.get(Investigation, comm.investigation_id)
    if inv is not None:
        app = await session.get(CandidateApplication, inv.application_id)
        if app is not None and app.waiting_for == "screening_response":
            app.waiting_for = "recruiter"  # they never got the question: the next move is the recruiter's
        session.add(TimelineEvent(
            organization_id=inv.organization_id,
            application_id=inv.application_id,
            twin_run_id=getattr(inv, "twin_run_id", None),
            title="Screening Email Bounced",
            why=f"{comm.approved_recipient_email or 'The address'} didn't receive it: {reason}. "
                "Check the address before sending again.",
            sort_key=150,
            actor="system",
        ))
    logger.info("email_bounced communication=%s", comm.id)
    return True
