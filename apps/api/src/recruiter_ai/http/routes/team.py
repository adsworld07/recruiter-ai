"""Team management (G-16): admin and recruiter roles, invitations, removal.

- Admins invite people by link (the link is shown once to the admin; no email
  is sent, so no sender identity is needed before D5), change roles and remove
  members. A workspace always keeps at least one admin.
- Recruiters do all hiring work; they can see the team but not change it.
- Invitations expire after 7 days. Only a hash of the token is stored.
- An invitation creates a new account. An email that already has a Recruiter AI
  account cannot be invited (one workspace per account).
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, select, update

from recruiter_ai.domain.enums import MembershipRole
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.recruiter_profile import RecruiterProfile
from recruiter_ai.domain.models.sourcing import ExtensionToken
from recruiter_ai.domain.models.user import Membership, OrganizationInvitation, User
from recruiter_ai.http.deps import DbDep, PrincipalDep, SettingsDep
from recruiter_ai.http.principal import Principal
from recruiter_ai.infra import ratelimit
from recruiter_ai.infra.passwords import hash_password
from recruiter_ai.infra.sessions import Session, create_session

router = APIRouter(prefix="/v1", tags=["team"])

INVITE_TTL = timedelta(days=7)
Role = Literal["admin", "recruiter"]


def require_admin(principal: PrincipalDep) -> Principal:
    if principal.membership_role != MembershipRole.ADMIN.value:
        raise HTTPException(status_code=403, detail="Only a workspace admin can do this.")
    return principal


AdminDep = Annotated[Principal, Depends(require_admin)]


def _hash(token: str) -> str:
    return hashlib.sha256(token.strip().encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class InviteIn(BaseModel):
    email: EmailStr
    role: Role = "recruiter"


class RoleIn(BaseModel):
    role: Role


class AcceptIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=256)


def _invite_out(inv: OrganizationInvitation) -> dict[str, Any]:
    return {
        "id": str(inv.id),
        "email": inv.email,
        "role": inv.role,
        "created_at": _aware(inv.created_at).isoformat(),
        "expires_at": _aware(inv.expires_at).isoformat(),
        "expired": _aware(inv.expires_at) <= datetime.now(UTC),
    }


async def _admin_count(db, organization_id: UUID) -> int:
    return (await db.execute(
        select(func.count()).select_from(Membership).where(
            Membership.organization_id == organization_id, Membership.role == MembershipRole.ADMIN.value
        )
    )).scalar_one()


async def _membership(db, organization_id: UUID, user_id: UUID) -> Membership:
    m = (await db.execute(
        select(Membership).where(Membership.organization_id == organization_id, Membership.user_id == user_id)
        .with_for_update()
    )).scalar_one_or_none()
    if m is None:
        raise HTTPException(status_code=404, detail="Member not found")
    return m


# ------------------------------------------------------------------ admin


@router.get("/team/invitations")
async def list_invitations(db: DbDep, admin: AdminDep) -> list[dict[str, Any]]:
    rows = (await db.execute(
        select(OrganizationInvitation).where(
            OrganizationInvitation.organization_id == admin.organization_id,
            OrganizationInvitation.accepted_at.is_(None),
            OrganizationInvitation.revoked_at.is_(None),
        ).order_by(OrganizationInvitation.created_at.desc())
    )).scalars().all()
    return [_invite_out(r) for r in rows]


@router.post("/team/invitations", status_code=201)
async def create_invitation(payload: InviteIn, db: DbDep, admin: AdminDep, settings: SettingsDep) -> dict[str, Any]:
    # Accepting an invitation counts as confirming the invitee's email (the
    # admin chose the address), so only a confirmed admin may invite.
    from recruiter_ai.domain.access import ensure_verified

    ensure_verified(admin.email_verified, admin.email)
    email = str(payload.email).strip().lower()
    if (await db.execute(select(User.id).where(User.email == email))).scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=409,
            detail="This email already has a Recruiter AI account. An account belongs to one workspace.",
        )
    # One live invitation per email: a new one replaces the old link.
    now = datetime.now(UTC)
    await db.execute(
        update(OrganizationInvitation)
        .where(
            OrganizationInvitation.organization_id == admin.organization_id,
            OrganizationInvitation.email == email,
            OrganizationInvitation.accepted_at.is_(None),
            OrganizationInvitation.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    token = secrets.token_urlsafe(32)
    inv = OrganizationInvitation(
        organization_id=admin.organization_id,
        email=email,
        role=payload.role,
        token_hash=_hash(token),
        invited_by_user_id=admin.user_id,
        expires_at=now + INVITE_TTL,
    )
    db.add(inv)
    await db.commit()
    # The link is returned once; only its hash is stored.
    return {**_invite_out(inv), "invite_url": f"{settings.app_url.rstrip('/')}/invite/{token}"}


@router.delete("/team/invitations/{invitation_id}")
async def revoke_invitation(invitation_id: UUID, db: DbDep, admin: AdminDep) -> dict[str, str]:
    inv = (await db.execute(
        select(OrganizationInvitation).where(
            OrganizationInvitation.id == invitation_id,
            OrganizationInvitation.organization_id == admin.organization_id,
        )
    )).scalar_one_or_none()
    if inv is None or inv.accepted_at is not None:
        raise HTTPException(status_code=404, detail="Invitation not found")
    inv.revoked_at = inv.revoked_at or datetime.now(UTC)
    await db.commit()
    return {"id": str(inv.id), "status": "revoked"}


@router.patch("/team/members/{user_id}")
async def change_role(user_id: UUID, payload: RoleIn, db: DbDep, admin: AdminDep) -> dict[str, str]:
    m = await _membership(db, admin.organization_id, user_id)
    if m.role == MembershipRole.ADMIN.value and payload.role != MembershipRole.ADMIN.value:
        if await _admin_count(db, admin.organization_id) <= 1:
            raise HTTPException(status_code=409, detail="A workspace needs at least one admin.")
    m.role = payload.role
    await db.commit()
    return {"user_id": str(user_id), "role": m.role}


@router.delete("/team/members/{user_id}")
async def remove_member(user_id: UUID, db: DbDep, admin: AdminDep) -> dict[str, str]:
    m = await _membership(db, admin.organization_id, user_id)
    if m.role == MembershipRole.ADMIN.value and await _admin_count(db, admin.organization_id) <= 1:
        raise HTTPException(status_code=409, detail="A workspace needs at least one admin.")
    await db.delete(m)
    # Access ends now: sessions and extension tokens for this workspace go.
    await db.execute(delete(Session).where(Session.user_id == user_id, Session.organization_id == admin.organization_id))
    await db.execute(
        update(ExtensionToken)
        .where(ExtensionToken.user_id == user_id, ExtensionToken.organization_id == admin.organization_id)
        .values(is_revoked=True)
    )
    await db.commit()
    return {"user_id": str(user_id), "status": "removed"}


@router.post("/team/members/{user_id}/password-reset", status_code=201)
async def issue_password_reset(user_id: UUID, db: DbDep, admin: AdminDep, settings: SettingsDep) -> dict[str, Any]:
    """A teammate is locked out: the admin gets a single-use 24-hour link to
    share with them (like an invitation; no email needed)."""
    from recruiter_ai.domain import password_reset

    await _membership(db, admin.organization_id, user_id)  # 404 outside this workspace
    token = await password_reset.issue(
        db, user_id=user_id, ttl=password_reset.ADMIN_ISSUED_TTL, issued_by_user_id=admin.user_id
    )
    await db.commit()
    expires = datetime.now(UTC) + password_reset.ADMIN_ISSUED_TTL
    return {
        "user_id": str(user_id),
        "reset_url": f"{settings.app_url.rstrip('/')}/reset-password/{token}",
        "expires_at": expires.isoformat(),
    }


# ------------------------------------------------------------------ public


async def _open_invitation(db, token: str, *, lock: bool = False) -> OrganizationInvitation:
    stmt = select(OrganizationInvitation).where(OrganizationInvitation.token_hash == _hash(token))
    if lock:
        stmt = stmt.with_for_update()
    inv = (await db.execute(stmt)).scalar_one_or_none()
    if inv is None or inv.revoked_at is not None or inv.accepted_at is not None:
        raise HTTPException(status_code=404, detail="This invitation is not valid. Ask your admin for a new link.")
    if _aware(inv.expires_at) <= datetime.now(UTC):
        raise HTTPException(status_code=410, detail="This invitation has expired. Ask your admin for a new link.")
    return inv


@router.get("/invitations/{token}")
async def view_invitation(token: str, db: DbDep, request: Request) -> dict[str, str]:
    await ratelimit.enforce(request, ratelimit.REGISTER_PER_IP, ratelimit.client_ip(request))
    inv = await _open_invitation(db, token)
    org = await db.get(Organization, inv.organization_id)
    return {"organization_name": org.name if org else "", "email": inv.email, "role": inv.role}


@router.post("/invitations/{token}/accept")
async def accept_invitation(
    token: str, payload: AcceptIn, db: DbDep, settings: SettingsDep, request: Request, response: Response
) -> dict[str, str]:
    await ratelimit.enforce(request, ratelimit.REGISTER_PER_IP, ratelimit.client_ip(request))
    inv = await _open_invitation(db, token, lock=True)
    if (await db.execute(select(User.id).where(User.email == inv.email))).scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="This email already has a Recruiter AI account. Sign in instead.")
    # A confirmed admin chose this address and the person opened the link
    # they were given for it (domain/access.py).
    user = User(
        email=inv.email,
        password_hash=hash_password(payload.password),
        name=payload.name.strip(),
        email_verified_at=datetime.now(UTC),
    )
    db.add(user)
    await db.flush()
    db.add(Membership(organization_id=inv.organization_id, user_id=user.id, role=inv.role))
    db.add(RecruiterProfile(user_id=user.id, organization_id=inv.organization_id, preferences={}))
    now = datetime.now(UTC)
    inv.accepted_at = now
    inv.accepted_user_id = user.id
    _, session_token = await create_session(db, settings=settings, user_id=user.id, organization_id=inv.organization_id)
    await db.commit()
    response.set_cookie(
        key=settings.cookie_name,
        value=session_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.session_ttl_seconds,
        path="/",
    )
    org = await db.get(Organization, inv.organization_id)
    return {
        "user_id": str(user.id),
        "organization_id": str(inv.organization_id),
        "email": user.email,
        "organization_name": org.name if org else "",
        "role": inv.role,
    }
