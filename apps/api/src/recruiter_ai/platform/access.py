"""D30: who is Recruiter AI staff, suspension, and sign-up codes.

Recruiter AI staff are ordinary accounts with `users.platform_role` set:

- owner    runs the business: accounts (suspend, reactivate, promote an
           admin, reset links), sign-up codes, staff.
- operator watches operations, growth and workspaces, and answers reports.

Staff never see candidate data through the dashboard: Recruiter AI is the
employer's processor (D5), so the dashboard reads counts and account
metadata only. Every change a staff member makes is written to
platform_audit_events.

Suspension is a stop, not a deletion. A suspended account cannot sign in
and its sessions and extension tokens end. A suspended workspace refuses
every member, its job pages stop taking applications and its job feed is
withdrawn; reactivating restores all of it.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.platform import PlatformAuditEvent, SignupInvite
from recruiter_ai.domain.models.sourcing import ExtensionToken
from recruiter_ai.domain.models.user import User
from recruiter_ai.infra.sessions import Session


class PlatformRole(StrEnum):
    OWNER = "owner"
    OPERATOR = "operator"


ACCOUNT_SUSPENDED = (
    "This account has been paused by Recruiter AI. Write to the Recruiter AI team if you think this is a mistake."
)
WORKSPACE_SUSPENDED = (
    "This workspace has been paused by Recruiter AI. Write to the Recruiter AI team if you think this is a mistake."
)
SIGNUP_INVITE_TTL = timedelta(days=30)


def suspension_message(user: User | None, organization: Organization | None) -> str | None:
    """Why this person may not use this workspace now, or None."""
    if user is not None and user.suspended_at is not None:
        return ACCOUNT_SUSPENDED
    if organization is not None and organization.suspended_at is not None:
        return WORKSPACE_SUSPENDED
    return None


async def end_access(db: AsyncSession, *, user_id: UUID | None = None, organization_id: UUID | None = None) -> None:
    """End every web session and extension token of a person, or of everyone
    in a workspace. Used when either is suspended."""
    if user_id is None and organization_id is None:
        raise ValueError("end_access needs a user or an organization")
    sessions = delete(Session)
    tokens = update(ExtensionToken).values(is_revoked=True)
    if user_id is not None:
        sessions = sessions.where(Session.user_id == user_id)
        tokens = tokens.where(ExtensionToken.user_id == user_id)
    if organization_id is not None:
        sessions = sessions.where(Session.organization_id == organization_id)
        tokens = tokens.where(ExtensionToken.organization_id == organization_id)
    await db.execute(sessions)
    await db.execute(tokens)


async def record(
    db: AsyncSession,
    *,
    actor_user_id: UUID | None,
    action: str,
    organization_id: UUID | None = None,
    target_user_id: UUID | None = None,
    reason: str | None = None,
    details: dict[str, Any] | None = None,
) -> PlatformAuditEvent:
    event = PlatformAuditEvent(
        actor_user_id=actor_user_id,
        action=action,
        organization_id=organization_id,
        target_user_id=target_user_id,
        reason=reason,
        details=details,
    )
    db.add(event)
    await db.flush()
    return event


# ── Staff ─────────────────────────────────────────────────────────────────


async def owner_count(db: AsyncSession) -> int:
    return int(
        (await db.execute(select(func.count()).select_from(User).where(User.platform_role == PlatformRole.OWNER.value))).scalar_one()
    )


# ── Design-partner sign-up codes ──────────────────────────────────────────


def code_hash(code: str) -> str:
    return hashlib.sha256(code.strip().encode()).hexdigest()


def new_code() -> str:
    # Readable when read aloud or typed from an email: TWYN-XXXX-XXXX-XXXX.
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    body = "".join(secrets.choice(alphabet) for _ in range(12))
    return f"TWYN-{body[:4]}-{body[4:8]}-{body[8:]}"


async def issue_signup_invite(
    db: AsyncSession, *, created_by: UUID, email: str | None, note: str | None, ttl: timedelta = SIGNUP_INVITE_TTL
) -> tuple[SignupInvite, str]:
    code = new_code()
    now = datetime.now(UTC)
    invite = SignupInvite(
        code_hash=code_hash(code),
        email=(email or "").strip().lower() or None,
        note=(note or "").strip() or None,
        created_by_user_id=created_by,
        created_at=now,
        expires_at=now + ttl,
    )
    db.add(invite)
    await db.flush()
    return invite, code


def invite_state(invite: SignupInvite, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    if invite.used_at is not None:
        return "used"
    if invite.revoked_at is not None:
        return "revoked"
    expires = invite.expires_at if invite.expires_at.tzinfo else invite.expires_at.replace(tzinfo=UTC)
    if expires <= now:
        return "expired"
    return "active"


async def claim_signup_invite(db: AsyncSession, code: str | None, email: str) -> SignupInvite | None:
    """The active invite this code names, locked for this transaction, if it
    may be used by `email`. The caller marks it used once the workspace exists."""
    if not code or not code.strip():
        return None
    invite = (
        await db.execute(select(SignupInvite).where(SignupInvite.code_hash == code_hash(code.upper())).with_for_update())
    ).scalar_one_or_none()
    if invite is None or invite_state(invite) != "active":
        return None
    if invite.email and invite.email.lower() != email.strip().lower():
        return None
    return invite


async def any_active_signup_invite(db: AsyncSession) -> bool:
    now = datetime.now(UTC)
    found = (
        await db.execute(
            select(SignupInvite.id)
            .where(SignupInvite.used_at.is_(None), SignupInvite.revoked_at.is_(None), SignupInvite.expires_at > now)
            .limit(1)
        )
    ).scalar_one_or_none()
    return found is not None
