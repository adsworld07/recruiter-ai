"""D30: the staff admin API (`/v1/platform/...`).

Only Recruiter AI staff (users.platform_role) reach it; anyone else gets 404.
Operators read and answer reports; owners also change accounts,
sign-up codes and staff. Every change is written to platform_audit_events.

Candidate data never crosses this API (platform/metrics.py): the operator
runs the business from counts and account metadata.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from recruiter_ai.domain import password_reset
from recruiter_ai.domain.enums import MembershipRole
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.platform import PlatformAuditEvent, SignupInvite
from recruiter_ai.domain.models.user import Membership, PilotFeedback, User
from recruiter_ai.http.deps import DbDep, PlatformOwnerDep, PlatformStaffDep, SettingsDep
from recruiter_ai.platform import access, metrics, quality
from recruiter_ai.platform.benchmark import latest_live_by_family
from recruiter_ai.platform.pricing import load_price_table

router = APIRouter(prefix="/v1/platform", tags=["platform"])

ISSUE_STATUSES = ("open", "in_progress", "resolved")


def _prices(settings: SettingsDep):
    return load_price_table(settings.llm_prices_usd_per_mtok)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


async def _org_or_404(db: DbDep, organization_id: UUID) -> Organization:
    org = await db.get(Organization, organization_id)
    if org is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return org


async def _user_or_404(db: DbDep, user_id: UUID) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Person not found")
    return user


class ReasonIn(BaseModel):
    # Why: kept in the audit log, and the customer's own request reference if any.
    reason: str = Field(min_length=3, max_length=1000)


# ── Who am I ──────────────────────────────────────────────────────────────


@router.get("/me")
async def platform_me(staff: PlatformStaffDep) -> dict[str, Any]:
    return {"user_id": str(staff.user_id), "email": staff.email, "name": staff.name, "platform_role": staff.platform_role}


# ── Overview & growth ─────────────────────────────────────────────────────


@router.get("/overview")
async def overview(db: DbDep, settings: SettingsDep, staff: PlatformStaffDep) -> dict[str, Any]:
    data = await metrics.overview(db, daily_ceiling=settings.llm_daily_calls_total, prices=_prices(settings))
    if staff.platform_role != access.PlatformRole.OWNER.value:
        # The AI cost estimate is for owners.
        data["ai"].pop("cost_month_usd", None)
    return data


@router.get("/growth")
async def growth(db: DbDep, staff: PlatformStaffDep, weeks: int = Query(default=12, ge=1, le=52)) -> dict[str, Any]:
    return await metrics.growth(db, weeks=weeks)


# ── Workspaces ────────────────────────────────────────────────────────────


@router.get("/workspaces")
async def list_workspaces(
    db: DbDep, staff: PlatformStaffDep, q: str | None = Query(default=None, max_length=200)
) -> list[dict[str, Any]]:
    return await metrics.list_workspaces(db, query=q)


@router.get("/workspaces/{organization_id}")
async def workspace_detail(
    organization_id: UUID, db: DbDep, settings: SettingsDep, staff: PlatformStaffDep
) -> dict[str, Any]:
    detail = await metrics.workspace_detail(db, organization_id, prices=_prices(settings))
    if detail is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if staff.platform_role != access.PlatformRole.OWNER.value:
        detail["ai_30d"].pop("cost_usd", None)
    detail["issues"] = await _issues(db, organization_id=organization_id, status=None, limit=20)
    detail["audit"] = await _audit(db, organization_id=organization_id, limit=20)
    return detail


@router.post("/workspaces/{organization_id}/suspend")
async def suspend_workspace(organization_id: UUID, payload: ReasonIn, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    org = await _org_or_404(db, organization_id)
    if organization_id == owner.organization_id:
        raise HTTPException(status_code=409, detail="You can't pause your own workspace: you would lose access to this page.")
    if org.suspended_at is None:
        org.suspended_at = datetime.now(UTC)
        org.suspended_reason = payload.reason.strip()
        await access.end_access(db, organization_id=org.id)
        await access.record(
            db, actor_user_id=owner.user_id, action="workspace.suspended", organization_id=org.id, reason=org.suspended_reason
        )
    await db.commit()
    return {"id": str(org.id), "suspended_at": _iso(org.suspended_at)}


@router.post("/workspaces/{organization_id}/reactivate")
async def reactivate_workspace(organization_id: UUID, payload: ReasonIn, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    org = await _org_or_404(db, organization_id)
    if org.suspended_at is not None:
        org.suspended_at = None
        org.suspended_reason = None
        await access.record(
            db, actor_user_id=owner.user_id, action="workspace.reactivated", organization_id=org.id, reason=payload.reason.strip()
        )
    await db.commit()
    return {"id": str(org.id), "suspended_at": None}


class AccountIn(BaseModel):
    account_status: Literal["active", "internal", "archived"]
    account_note: str | None = Field(default=None, max_length=2000)


@router.put("/workspaces/{organization_id}/account")
async def update_account(organization_id: UUID, payload: AccountIn, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    org = await _org_or_404(db, organization_id)
    before = {"account_status": org.account_status, "account_note": org.account_note}
    org.account_status = payload.account_status
    org.account_note = (payload.account_note or "").strip() or None
    after = {"account_status": org.account_status, "account_note": org.account_note}
    if before != after:
        await access.record(
            db, actor_user_id=owner.user_id, action="workspace.account_updated", organization_id=org.id,
            details={"before": before, "after": after},
        )
    await db.commit()
    return {"id": str(org.id), **after}


@router.post("/workspaces/{organization_id}/members/{user_id}/make-admin")
async def make_admin(
    organization_id: UUID, user_id: UUID, payload: ReasonIn, db: DbDep, owner: PlatformOwnerDep
) -> dict[str, Any]:
    """The customer lost its only admin: promote a member, on
    the customer's written request, whose reference goes in `reason`."""
    await _org_or_404(db, organization_id)
    m = (
        await db.execute(
            select(Membership).where(Membership.organization_id == organization_id, Membership.user_id == user_id)
        )
    ).scalar_one_or_none()
    if m is None:
        raise HTTPException(status_code=404, detail="This person is not in that workspace")
    if m.role != MembershipRole.ADMIN.value:
        m.role = MembershipRole.ADMIN.value
        await access.record(
            db, actor_user_id=owner.user_id, action="member.made_admin", organization_id=organization_id,
            target_user_id=user_id, reason=payload.reason.strip(),
        )
    await db.commit()
    return {"user_id": str(user_id), "role": m.role}


# ── People ────────────────────────────────────────────────────────────────


@router.get("/people")
async def search_people(
    db: DbDep, staff: PlatformStaffDep, q: str = Query(min_length=2, max_length=200)
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(User, Membership, Organization)
            .join(Membership, Membership.user_id == User.id, isouter=True)
            .join(Organization, Organization.id == Membership.organization_id, isouter=True)
            .where((User.email.ilike(f"%{q.strip()}%")) | (User.name.ilike(f"%{q.strip()}%")))
            .order_by(User.created_at.desc())
            .limit(50)
        )
    ).all()
    return [
        {
            "user_id": str(u.id), "email": u.email, "name": u.name, "joined_at": _iso(u.created_at),
            "email_verified": u.email_verified_at is not None, "suspended_at": _iso(u.suspended_at),
            "platform_role": u.platform_role,
            "organization_id": str(o.id) if o else None, "organization_name": o.name if o else None,
            "role": m.role if m else None,
        }
        for u, m, o in rows
    ]


@router.post("/people/{user_id}/suspend")
async def suspend_person(user_id: UUID, payload: ReasonIn, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    user = await _user_or_404(db, user_id)
    if user.id == owner.user_id:
        raise HTTPException(status_code=409, detail="You can't pause your own account.")
    if user.platform_role == access.PlatformRole.OWNER.value:
        raise HTTPException(status_code=409, detail="Remove this person's owner access first.")
    if user.suspended_at is None:
        user.suspended_at = datetime.now(UTC)
        user.suspended_reason = payload.reason.strip()
        await access.end_access(db, user_id=user.id)
        await access.record(db, actor_user_id=owner.user_id, action="person.suspended", target_user_id=user.id, reason=user.suspended_reason)
    await db.commit()
    return {"user_id": str(user.id), "suspended_at": _iso(user.suspended_at)}


@router.post("/people/{user_id}/reactivate")
async def reactivate_person(user_id: UUID, payload: ReasonIn, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    user = await _user_or_404(db, user_id)
    if user.suspended_at is not None:
        user.suspended_at = None
        user.suspended_reason = None
        await access.record(db, actor_user_id=owner.user_id, action="person.reactivated", target_user_id=user.id, reason=payload.reason.strip())
    await db.commit()
    return {"user_id": str(user.id), "suspended_at": None}


@router.post("/people/{user_id}/password-reset", status_code=201)
async def issue_reset_link(
    user_id: UUID, payload: ReasonIn, db: DbDep, owner: PlatformOwnerDep, settings: SettingsDep
) -> dict[str, Any]:
    """A 24-hour single-use link for someone locked out with no admin able to
    help; shown once, shared by the owner through a channel they trust."""
    user = await _user_or_404(db, user_id)
    token = await password_reset.issue(
        db, user_id=user.id, ttl=password_reset.ADMIN_ISSUED_TTL, issued_by_user_id=owner.user_id
    )
    await access.record(db, actor_user_id=owner.user_id, action="person.reset_link_issued", target_user_id=user.id, reason=payload.reason.strip())
    await db.commit()
    expires = datetime.now(UTC) + password_reset.ADMIN_ISSUED_TTL
    return {"email": user.email, "url": f"{settings.app_url.rstrip('/')}/reset-password/{token}", "expires_at": expires.isoformat()}


# ── Issues ("Report a problem") ──────────────────────────────────────────


async def _issues(db: DbDep, *, organization_id: UUID | None, status: str | None, limit: int = 200) -> list[dict[str, Any]]:
    stmt = (
        select(PilotFeedback, User, Organization)
        .join(User, User.id == PilotFeedback.user_id)
        .join(Organization, Organization.id == PilotFeedback.organization_id)
        .order_by(PilotFeedback.created_at.desc())
        .limit(limit)
    )
    if organization_id is not None:
        stmt = stmt.where(PilotFeedback.organization_id == organization_id)
    if status == "unresolved":
        stmt = stmt.where(PilotFeedback.status != "resolved")
    elif status:
        stmt = stmt.where(PilotFeedback.status == status)
    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": str(f.id), "message": f.message, "page_path": f.page_path, "created_at": _iso(f.created_at),
            "status": f.status, "internal_note": f.internal_note, "resolved_at": _iso(f.resolved_at),
            "reporter": {"user_id": str(u.id), "email": u.email, "name": u.name},
            "organization": {"id": str(o.id), "name": o.name},
        }
        for f, u, o in rows
    ]


@router.get("/issues")
async def list_issues(
    db: DbDep, staff: PlatformStaffDep,
    status: Literal["open", "in_progress", "resolved", "unresolved"] | None = Query(default=None),
) -> dict[str, Any]:
    counts = {
        r[0]: int(r[1])
        for r in (await db.execute(select(PilotFeedback.status, func.count()).group_by(PilotFeedback.status))).all()
    }
    return {"counts": {s: counts.get(s, 0) for s in ISSUE_STATUSES}, "issues": await _issues(db, organization_id=None, status=status)}


class IssueUpdateIn(BaseModel):
    status: Literal["open", "in_progress", "resolved"]
    internal_note: str | None = Field(default=None, max_length=4000)


@router.patch("/issues/{issue_id}")
async def update_issue(issue_id: UUID, payload: IssueUpdateIn, db: DbDep, staff: PlatformStaffDep) -> dict[str, Any]:
    issue = await db.get(PilotFeedback, issue_id)
    if issue is None:
        raise HTTPException(status_code=404, detail="Report not found")
    before = issue.status
    issue.status = payload.status
    if payload.internal_note is not None:
        issue.internal_note = payload.internal_note.strip() or None
    issue.handled_by_user_id = staff.user_id
    issue.resolved_at = datetime.now(UTC) if payload.status == "resolved" else None
    await access.record(
        db, actor_user_id=staff.user_id, action="issue.updated", organization_id=issue.organization_id,
        details={"issue_id": str(issue.id), "from": before, "to": issue.status},
    )
    await db.commit()
    return {"id": str(issue.id), "status": issue.status, "internal_note": issue.internal_note, "resolved_at": _iso(issue.resolved_at)}


# ── Operations ────────────────────────────────────────────────────────────


@router.get("/operations")
async def operations(db: DbDep, settings: SettingsDep, staff: PlatformStaffDep) -> dict[str, Any]:
    return await metrics.operations(
        db, daily_ceiling=settings.llm_daily_calls_total, per_workspace_limit=settings.llm_daily_calls_per_organization
    )


# ── Pilot quality (D78) ───────────────────────────────────────────────────


@router.get("/quality")
async def pilot_quality(
    db: DbDep, _: PlatformStaffDep, period: Literal["7d", "30d", "90d", "all"] = Query(default="30d")
) -> dict[str, Any]:
    """D78: the Twin's calls beside what recruiters did. Counts only, every cell under 5 hidden.

    Read-only: computed from what the product already recorded; changes no lane, contacts no one.
    """
    from recruiter_ai.http.routes.benchmark import uploaded_run_summaries

    live = latest_live_by_family(await uploaded_run_summaries(db), mode="resume")
    return await quality.pilot_quality(db, period=period, live=live)


# ── Sign-up codes (owners) ────────────────────────────────────────────────


def _invite_out(i: SignupInvite, org_name: str | None = None) -> dict[str, Any]:
    return {
        "id": str(i.id), "email": i.email, "note": i.note, "created_at": _iso(i.created_at),
        "expires_at": _iso(i.expires_at), "used_at": _iso(i.used_at),
        "used_by_organization_id": str(i.used_by_organization_id) if i.used_by_organization_id else None,
        "used_by_organization_name": org_name, "state": access.invite_state(i),
    }


@router.get("/signup-invites")
async def list_signup_invites(db: DbDep, owner: PlatformOwnerDep) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(SignupInvite, Organization.name)
            .join(Organization, Organization.id == SignupInvite.used_by_organization_id, isouter=True)
            .order_by(SignupInvite.created_at.desc())
            .limit(200)
        )
    ).all()
    return [_invite_out(i, name) for i, name in rows]


class SignupInviteIn(BaseModel):
    email: str | None = Field(default=None, max_length=320)
    note: str | None = Field(default=None, max_length=500)


@router.post("/signup-invites", status_code=201)
async def create_signup_invite(payload: SignupInviteIn, db: DbDep, owner: PlatformOwnerDep, settings: SettingsDep) -> dict[str, Any]:
    email = (payload.email or "").strip()
    if email and "@" not in email:
        raise HTTPException(status_code=422, detail="Enter a full email address, or leave it empty.")
    invite, code = await access.issue_signup_invite(db, created_by=owner.user_id, email=email or None, note=payload.note)
    await access.record(
        db, actor_user_id=owner.user_id, action="signup_invite.created",
        details={"invite_id": str(invite.id), "email": invite.email},
    )
    await db.commit()
    # The code is shown once; only its hash is stored.
    return {**_invite_out(invite), "code": code, "signup_url": f"{settings.app_url.rstrip('/')}/register"}


@router.post("/signup-invites/{invite_id}/revoke")
async def revoke_signup_invite(invite_id: UUID, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    invite = await db.get(SignupInvite, invite_id)
    if invite is None:
        raise HTTPException(status_code=404, detail="Code not found")
    if invite.used_at is None and invite.revoked_at is None:
        invite.revoked_at = datetime.now(UTC)
        await access.record(db, actor_user_id=owner.user_id, action="signup_invite.revoked", details={"invite_id": str(invite.id)})
    await db.commit()
    return _invite_out(invite)


# ── Staff (owners) ────────────────────────────────────────────────────────


@router.get("/staff")
async def list_staff(db: DbDep, staff: PlatformStaffDep) -> list[dict[str, Any]]:
    rows = (await db.execute(select(User).where(User.platform_role.is_not(None)).order_by(User.created_at))).scalars()
    return [{"user_id": str(u.id), "email": u.email, "name": u.name, "platform_role": u.platform_role} for u in rows]


class StaffIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    platform_role: Literal["owner", "operator"]


@router.post("/staff", status_code=201)
async def grant_staff(payload: StaffIn, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    user = (await db.execute(select(User).where(User.email == payload.email.strip()))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="No Recruiter AI account uses that email. Ask them to sign up first.")
    if user.suspended_at is not None:
        raise HTTPException(status_code=409, detail="This account is paused. Reactivate it first.")
    before = user.platform_role
    if before == access.PlatformRole.OWNER.value and payload.platform_role != before and await access.owner_count(db) <= 1:
        raise HTTPException(status_code=409, detail="Recruiter AI needs at least one owner.")
    user.platform_role = payload.platform_role
    if before != user.platform_role:
        await access.record(
            db, actor_user_id=owner.user_id, action="staff.granted", target_user_id=user.id,
            details={"role": user.platform_role, "previous": before},
        )
    await db.commit()
    return {"user_id": str(user.id), "email": user.email, "name": user.name, "platform_role": user.platform_role}


@router.delete("/staff/{user_id}")
async def revoke_staff(user_id: UUID, db: DbDep, owner: PlatformOwnerDep) -> dict[str, Any]:
    user = await _user_or_404(db, user_id)
    if user.platform_role is None:
        return {"user_id": str(user.id), "platform_role": None}
    if user.platform_role == access.PlatformRole.OWNER.value and await access.owner_count(db) <= 1:
        raise HTTPException(status_code=409, detail="Recruiter AI needs at least one owner.")
    before = user.platform_role
    user.platform_role = None
    await access.record(
        db, actor_user_id=owner.user_id, action="staff.revoked", target_user_id=user.id, details={"previous": before}
    )
    await db.commit()
    return {"user_id": str(user.id), "platform_role": None}


# ── Audit ─────────────────────────────────────────────────────────────────


async def _audit(db: DbDep, *, organization_id: UUID | None, limit: int) -> list[dict[str, Any]]:
    actor = User.__table__.alias("actor")
    target = User.__table__.alias("target")
    stmt = (
        select(PlatformAuditEvent, actor.c.email, target.c.email, Organization.name)
        .join(actor, actor.c.id == PlatformAuditEvent.actor_user_id, isouter=True)
        .join(target, target.c.id == PlatformAuditEvent.target_user_id, isouter=True)
        .join(Organization, Organization.id == PlatformAuditEvent.organization_id, isouter=True)
        .order_by(PlatformAuditEvent.created_at.desc())
        .limit(limit)
    )
    if organization_id is not None:
        stmt = stmt.where(PlatformAuditEvent.organization_id == organization_id)
    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": str(e.id), "created_at": _iso(e.created_at), "action": e.action,
            "actor_email": actor_email or "command line", "target_email": target_email,
            "organization_id": str(e.organization_id) if e.organization_id else None, "organization_name": org_name,
            "reason": e.reason, "details": e.details,
        }
        for e, actor_email, target_email, org_name in rows
    ]


@router.get("/audit")
async def audit_log(db: DbDep, staff: PlatformStaffDep, limit: int = Query(default=200, ge=1, le=1000)) -> list[dict[str, Any]]:
    return await _audit(db, organization_id=None, limit=limit)
