"""B-16: resumes forwarded to a role's own address.

The provider tells us an email came (a signed webhook with no content). We then
fetch who it is from, whether that was confirmed, and the attachments. Only
members of the workspace and senders an admin listed are accepted, and only
when the sending domain vouches for the email: an address is easy to write and
hard to prove. The message text is never read or kept.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import re
import secrets
import time
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from email.utils import parseaddr
from typing import Any
from uuid import UUID, uuid4

import httpx
from arq import Retry
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from recruiter_ai.domain.enums import CandidateSource, HiringGoalStatus
from recruiter_ai.domain.models.hiring import HiringGoal
from recruiter_ai.domain.models.journey import InboundEmail
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.user import Membership, User
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.domain.resume_intake import add_resume
from recruiter_ai.infra.jobs import commit_then_enqueue
from recruiter_ai.infra.settings import Settings, get_settings
from recruiter_ai.infra.uploads import MAX_RESUME_BYTES, UploadRejected, validate_resume_bytes

logger = logging.getLogger(__name__)

READ_TASK = "read_inbound_email"
TOLERANCE_SECONDS = 5 * 60
MAX_ATTACHMENTS = 20
MAX_ATTEMPTS = 4
API = "https://api.resend.com/emails/receiving"
_TOKEN = re.compile(r"-([a-z0-9]{12})$")


def genuine(secret: str, headers: Mapping[str, str], body: bytes, *, now: float | None = None) -> bool:
    """Svix's scheme, which Resend uses: HMAC-SHA256 over "id.timestamp.body"."""
    mid, at, given = (headers.get(h) or "" for h in ("svix-id", "svix-timestamp", "svix-signature"))
    try:
        if abs((now or time.time()) - int(at)) > TOLERANCE_SECONDS:
            return False
        key = base64.b64decode(secret.removeprefix("whsec_"), validate=True)
    except (ValueError, binascii.Error):
        return False
    want = base64.b64encode(hmac.new(key, f"{mid}.{at}.".encode() + body, hashlib.sha256).digest()).decode()
    return any(v == "v1" and hmac.compare_digest(sig, want) for v, _, sig in (s.partition(",") for s in given.split()))


def connected(settings: Settings) -> bool:
    return bool(settings.inbound_domain and settings.resend_webhook_secret and settings.resend_api_key)


def address_for(goal: HiringGoal, settings: Settings) -> str | None:
    """The role's address, made the first time it is asked for. None until an
    inbound mail domain is connected."""
    if not connected(settings):
        return None
    if goal.inbound_token is None:
        alphabet = "abcdefghijkmnpqrstuvwxyz23456789"
        goal.inbound_token = "".join(secrets.choice(alphabet) for _ in range(12))
    name = re.sub(r"[^a-z0-9]+", "-", goal.title.lower()).strip("-")[:40].strip("-") or "role"
    return f"{name}-{goal.inbound_token}@{settings.inbound_domain}"


async def take_note(session, data: dict[str, Any], settings: Settings) -> UUID | None:
    """Record an email for one of our addresses, once. None: not ours, or already known."""
    for to in [*(data.get("received_for") or []), *(data.get("to") or [])]:
        local, _, domain = parseaddr(str(to))[1].lower().rpartition("@")
        m = _TOKEN.search(local) if domain == (settings.inbound_domain or "").lower() else None
        goal = (await session.execute(select(HiringGoal).where(HiringGoal.inbound_token == m.group(1)))).scalar_one_or_none() if m else None
        if goal is None:
            continue
        return (await session.execute(insert(InboundEmail).values(
            id=uuid4(), organization_id=goal.organization_id, hiring_goal_id=goal.id, provider_email_id=str(data["email_id"])[:100],
            sender=parseaddr(str(data.get("from") or ""))[1].lower()[:320], status="received", created_at=datetime.now(UTC))
            .on_conflict_do_nothing(index_elements=["provider_email_id"]).returning(InboundEmail.id))).scalar_one_or_none()
    return None


class ResendMailbox:
    def __init__(self, settings: Settings) -> None:
        self._headers = {"Authorization": f"Bearer {settings.resend_api_key.get_secret_value()}"}

    async def _get(self, url: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30) as http:
            res = await http.get(url, headers=self._headers)
            res.raise_for_status()
            return res.json()

    async def email(self, email_id: str) -> dict[str, Any]:
        return await self._get(f"{API}/{email_id}")

    async def attachment(self, email_id: str, attachment_id: str, *, max_bytes: int) -> bytes:
        rows = (await self._get(f"{API}/{email_id}/attachments")).get("data") or []
        url = next((str(r["download_url"]) for r in rows if str(r.get("id")) == attachment_id), "")
        if not url.startswith("https://"):
            raise UploadRejected("not_found", "The attachment was no longer there.", 422)
        out = bytearray()
        # The link is signed on its own; our key isn't sent to it.
        async with httpx.AsyncClient(timeout=60) as http, http.stream("GET", url) as res:
            res.raise_for_status()
            async for chunk in res.aiter_bytes():
                out += chunk
                if len(out) > max_bytes:
                    raise UploadRejected("file_too_large", "The attachment is too large.", 413)
        return bytes(out)


def _vouched_for(auth: dict[str, Any] | None) -> bool:
    """The sending domain confirmed the email. No answer counts as no."""
    auth = {k: str(v).lower() for k, v in (auth or {}).items()}
    return auth.get("dmarc") == "pass" or (auth.get("dmarc") != "fail" and auth.get("dkim") == "pass")


async def _known(session, org: Organization, sender: str) -> bool:
    if sender in (org.inbound_senders or []):
        return True
    return (await session.execute(select(User.id).join(Membership, Membership.user_id == User.id).where(
        Membership.organization_id == org.id, User.suspended_at.is_(None), User.email_verified_at.is_not(None),
        func.lower(User.email) == sender))).first() is not None


async def _take_in(session, mailbox, row: InboundEmail) -> tuple[str, str, list[UUID]]:
    """(status, what happened in plain words, reading jobs)"""
    mail = await mailbox.email(row.provider_email_id)
    org = await session.get(Organization, row.organization_id)
    repo = TenantRepository(session, row.organization_id)
    goal = await repo.get_hiring_goal(row.hiring_goal_id)
    row.sender = parseaddr(str(mail.get("from") or ""))[1].lower()[:320]
    if org.suspended_at is not None or goal is None or goal.status != HiringGoalStatus.PUBLISHED.value:
        return "refused", "The role isn't open, so nothing was added.", []
    if not await _known(session, org, row.sender):
        return "refused", f"{row.sender or 'The sender'} isn't on your list of people who may forward resumes.", []
    if not _vouched_for(mail.get("authentication")):
        return "refused", "It couldn't be confirmed that this email really came from its sender.", []
    jobs: list[UUID] = []
    seen = problems = 0
    for a in (mail.get("attachments") or [])[:MAX_ATTACHMENTS]:
        name = str(a.get("filename") or "")
        if not name.lower().endswith((".pdf", ".docx")):
            continue  # logos and signatures
        try:
            if int(a.get("size") or 0) > MAX_RESUME_BYTES:
                raise UploadRejected("file_too_large", "Too large.", 413)
            content = await mailbox.attachment(row.provider_email_id, str(a["id"]), max_bytes=MAX_RESUME_BYTES)
            job = await add_resume(session, repo, hiring_goal_id=goal.id, resume=validate_resume_bytes(content, name[:255]),
                                   source=CandidateSource.EMAIL)
        except UploadRejected:
            problems += 1
            continue
        if job is None:
            seen += 1
        else:
            jobs.append(job)
    if not jobs and not seen:
        return "refused", "No PDF or Word resume was attached." if not problems else "The attached files couldn't be read.", []
    said = [f"{len(jobs)} resume{'' if len(jobs) == 1 else 's'} added."]
    if seen:
        said.append(f"{seen} {'was' if seen == 1 else 'were'} already here.")
    if problems:
        said.append(f"{problems} couldn't be read.")
    return "done", " ".join(said), jobs


async def read_inbound_email(ctx: dict[str, Any], inbound_id: UUID) -> None:
    mailbox = ctx.get("mailbox") or ResendMailbox(get_settings())
    async with ctx["session_factory"]() as session:
        row = await session.get(InboundEmail, inbound_id, with_for_update=True)  # held: one reader at a time
        if row is None or row.status != "received":
            return
        try:
            status, detail, jobs = await _take_in(session, mailbox, row)
        except Exception:  # noqa: BLE001 - said on the role, and tried again
            logger.exception("inbound_email_failed inbound=%s", inbound_id)
            await session.rollback()
            row = await session.get(InboundEmail, inbound_id, with_for_update=True)
            row.attempts += 1
            if row.attempts >= MAX_ATTEMPTS:
                row.status, row.detail = "failed", "The email couldn't be read. Upload the resumes instead."
            attempts, again = row.attempts, row.status == "received"
            await session.commit()
            if again:
                raise Retry(defer=30 * 2 ** attempts) from None
            return
        row.status, row.detail, row.resumes_added = status, detail, len(jobs)
        await commit_then_enqueue(session, ctx["redis"], jobs)


async def requeue_lost_emails(ctx: dict[str, Any]) -> None:
    """Emails recorded but never read: the queue or a worker lost them."""
    async with ctx["session_factory"]() as session:
        ids = list((await session.execute(select(InboundEmail.id).where(
            InboundEmail.status == "received", InboundEmail.created_at < datetime.now(UTC) - timedelta(minutes=20)).limit(50))).scalars())
    for i in ids:
        await ctx["redis"].enqueue_job(READ_TASK, i, _job_id=f"inbound:{i}")
