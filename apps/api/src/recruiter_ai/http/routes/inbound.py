"""B-16: the mail provider's webhook, a role's forwarding address, and who may use it."""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from recruiter_ai.communication import bounces, inbound
from recruiter_ai.domain.models.journey import InboundEmail
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.repositories import DomainError, NotFoundError
from recruiter_ai.http.deps import ArqDep, DbDep, PrincipalDep, RepoDep
from recruiter_ai.http.routes.team import AdminDep
from recruiter_ai.infra.settings import get_settings

router = APIRouter(prefix="/v1", tags=["inbound"])
logger = logging.getLogger(__name__)


@router.post("/webhooks/resend")
async def email_arrived(request: Request, db: DbDep, arq_pool: ArqDep) -> dict[str, bool]:
    settings = get_settings()
    # Bounces need only the signing secret; reading mail sent to a role also
    # needs the inbound domain.
    if settings.resend_webhook_secret is None:
        raise NotFoundError("Not found")
    body = await request.body()
    if not inbound.genuine(settings.resend_webhook_secret.get_secret_value(), request.headers, body):
        raise HTTPException(status_code=401, detail="Invalid signature")
    event = json.loads(body)
    if event.get("type") == "email.bounced":
        await bounces.record_bounce(db, event.get("data") or {})
        await db.commit()
        return {"ok": True}
    if not inbound.connected(settings):
        raise NotFoundError("Not found")
    if event.get("type") == "email.received":
        inbound_id = await inbound.take_note(db, event.get("data") or {}, settings)
        await db.commit()
        if inbound_id is not None:
            try:
                await arq_pool.enqueue_job(inbound.READ_TASK, inbound_id, _job_id=f"inbound:{inbound_id}")
            except Exception:
                logger.exception("inbound_enqueue_failed inbound=%s", inbound_id)  # `requeue_lost_emails` finds it
    return {"ok": True}  # the same answer for an address that doesn't exist


@router.get("/hiring-goals/{hiring_goal_id}/inbound")
async def role_address(hiring_goal_id: UUID, db: DbDep, repo: RepoDep) -> dict[str, Any]:
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise NotFoundError("Hiring goal not found")
    address = inbound.address_for(goal, get_settings())
    await db.flush()
    rows = (await db.execute(select(InboundEmail).where(
        InboundEmail.hiring_goal_id == goal.id, InboundEmail.organization_id == repo.organization_id)
        .order_by(InboundEmail.created_at.desc()).limit(10))).scalars()
    return {"address": address, "recent": [
        {"id": str(r.id), "sender": r.sender, "status": r.status, "detail": r.detail, "resumes_added": r.resumes_added,
         "at": r.created_at.isoformat()} for r in rows]}


class SendersIn(BaseModel):
    senders: list[str] = Field(max_length=50)


@router.get("/settings/inbound-senders")
async def get_senders(db: DbDep, principal: PrincipalDep) -> dict[str, list[str]]:
    return {"senders": (await db.get(Organization, principal.organization_id)).inbound_senders or []}


@router.put("/settings/inbound-senders")
async def put_senders(payload: SendersIn, db: DbDep, admin: AdminDep) -> dict[str, list[str]]:
    try:
        clean = [validate_email(s.strip(), check_deliverability=False).normalized.lower() for s in payload.senders if s.strip()]
    except EmailNotValidError as exc:
        raise DomainError("invalid_email", "One of these isn't a valid email address.", 422) from exc
    org = await db.get(Organization, admin.organization_id)
    org.inbound_senders = list(dict.fromkeys(clean))
    await db.flush()
    return {"senders": org.inbound_senders}
