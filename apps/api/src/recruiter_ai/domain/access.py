"""Who may create a workspace, and proof that an account's email is theirs.

Pilot access. A new workspace is created only by someone the pilot expects:
an email domain on REGISTRATION_ALLOWED_DOMAINS, or a sign-up code from
REGISTRATION_CODES. With neither configured, production accepts no new
workspaces (teammates still join by invitation) and other environments accept
anyone. Invitations are never affected: an admin is already inside.

Email verification. Candidate emails are signed with the workspace's company
name (D27) and sent from Recruiter AI's domain, and public job pages carry it too.
Until the person has shown they receive mail at their account address,
Recruiter AI sends nothing to candidates and publishes nothing for them, so an
account cannot be used to write to people as a company it does not belong
to. Everything else (setting up a search, reading resumes, deciding) works
before verifying.

A link we sent is one proof. An invitation accepted from a verified admin is
the other: the admin chose that address. Where no email provider is
configured outside production, nothing can be sent, so accounts count as
verified at sign-up; production refuses to start without a provider.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.models.user import EmailVerificationToken, User
from recruiter_ai.domain.repositories import DomainError
from recruiter_ai.infra.settings import Settings, registration_code_list, registration_domains

VERIFICATION_TTL = timedelta(days=3)

REGISTRATION_CLOSED = (
    "Recruiter AI is invite-only. Ask a teammate who already uses Recruiter AI for an invitation."
)
REGISTRATION_NOT_ALLOWED = (
    "Recruiter AI is invite-only. Use your work email, enter the access code you were given, "
    "or ask a teammate who already uses Recruiter AI for an invitation."
)
NOT_VERIFIED = (
    "Confirm your email address first: open the link we sent to {email}. "
    "Until then Recruiter AI doesn't email candidates or publish job pages for you."
)
INVALID_LINK = "This confirmation link is not valid. Sign in and ask for a new one."
EXPIRED_LINK = "This confirmation link has expired. Sign in and ask for a new one."

RegistrationMode = Literal["open", "invite_only", "closed"]


# ── Who may create a workspace ────────────────────────────────────────────


@dataclass(frozen=True)
class RegistrationPolicy:
    mode: RegistrationMode
    accepts_code: bool


def registration_policy(settings: Settings) -> RegistrationPolicy:
    domains, codes = registration_domains(settings), registration_code_list(settings)
    if domains or codes:
        return RegistrationPolicy("invite_only", accepts_code=bool(codes))
    if settings.app_env == "production":
        return RegistrationPolicy("closed", accepts_code=False)
    return RegistrationPolicy("open", accepts_code=False)


def check_registration(settings: Settings, email: str, access_code: str | None) -> None:
    """Raise DomainError (403) unless this person may create a workspace."""
    policy = registration_policy(settings)
    if policy.mode == "open":
        return
    if policy.mode == "closed":
        raise DomainError("registration_closed", REGISTRATION_CLOSED, 403)
    domain = email.rsplit("@", 1)[-1].strip().lower()
    if domain in registration_domains(settings):
        return
    given = (access_code or "").strip()
    if given and any(hmac.compare_digest(given.encode(), code.encode()) for code in registration_code_list(settings)):
        return
    raise DomainError("registration_not_allowed", REGISTRATION_NOT_ALLOWED, 403)


# ── Email verification ────────────────────────────────────────────────────


def verification_required(settings: Settings) -> bool:
    """False only where nothing can be sent (no provider, outside production)."""
    return settings.app_env == "production" or settings.resend_api_key is not None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def mark_verified(user: User, when: datetime | None = None) -> None:
    if user.email_verified_at is None:
        user.email_verified_at = when or datetime.now(UTC)


async def issue_verification(db: AsyncSession, *, user_id: UUID) -> str:
    """Create a link and return its token. Earlier unused links stop working."""
    now = datetime.now(UTC)
    await db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user_id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
    )
    token = secrets.token_urlsafe(32)
    db.add(
        EmailVerificationToken(
            user_id=user_id, token_hash=token_hash(token), created_at=now, expires_at=now + VERIFICATION_TTL
        )
    )
    await db.flush()
    return token


async def complete_verification(db: AsyncSession, token: str) -> User:
    row = (
        await db.execute(
            select(EmailVerificationToken)
            .where(EmailVerificationToken.token_hash == token_hash(token))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise DomainError("verification_link_invalid", INVALID_LINK, 404)
    user = await db.get(User, row.user_id)
    if user is None:
        raise DomainError("verification_link_invalid", INVALID_LINK, 404)
    if row.used_at is not None:
        # Opening the same link twice (mail scanners do) is not an error once
        # the address is confirmed.
        if user.email_verified_at is not None:
            return user
        raise DomainError("verification_link_invalid", INVALID_LINK, 404)
    if _aware(row.expires_at) <= datetime.now(UTC):
        raise DomainError("verification_link_expired", EXPIRED_LINK, 410)
    now = datetime.now(UTC)
    row.used_at = now
    mark_verified(user, now)
    await db.flush()
    return user


def ensure_verified(email_verified: bool, email: str) -> None:
    if not email_verified:
        raise DomainError("email_not_verified", NOT_VERIFIED.format(email=email), 403)
