from __future__ import annotations

from typing import Any
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.recruiter_profile import RecruiterProfile
from recruiter_ai.domain.models.user import Membership, User
from recruiter_ai.http.deps import DbDep, PrincipalDep, SettingsDep
from recruiter_ai.infra.passwords import hash_password, verify_password
from recruiter_ai.infra.sessions import resolve_session

router = APIRouter(prefix="/v1/settings", tags=["settings"])


# ── Schemas ──────────────────────────────────────────────────────────

class ProfileOut(BaseModel):
    id: str
    email: str
    name: str | None
    role: str
    organization_id: str
    created_at: str


class UpdateProfileInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class OrganizationMemberOut(BaseModel):
    user_id: str
    name: str | None
    email: str
    role: str
    joined_at: str


class OrganizationOut(BaseModel):
    id: str
    name: str
    created_at: str
    current_user_role: str
    members: list[OrganizationMemberOut]


class UpdateOrganizationInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class NotificationPreferences(BaseModel):
    email_candidate_applied: bool = True
    email_promising_candidate: bool = True
    email_attention_required: bool = True
    email_weekly_summary: bool = False


class UiPreferences(BaseModel):
    theme: str = Field(default="system", pattern="^(system|light|dark)$")
    default_landing_page: str = Field(default="/hiring", pattern="^(/|/hiring|/candidates)$")
    candidate_display_mode: str = Field(default="comfortable", pattern="^(comfortable|compact)$")
    evidence_auto_expand: bool = True


class ChangePasswordInput(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8, max_length=256)


class SessionInfoOut(BaseModel):
    session_id: str
    created_at: str
    expires_at: str
    auth_type: str = "HttpOnly Session Cookie"
    is_current: bool = True


class IntegrationProviderOut(BaseModel):
    id: str
    name: str
    status: str
    status_label: str
    category: str
    description: str
    capabilities: list[str]
    connected: bool
    last_sync: str | None = None


class IntegrationsCatalogOut(BaseModel):
    active_intake_channels: list[dict[str, str]]
    ats_providers: list[IntegrationProviderOut]


# ── Helper ───────────────────────────────────────────────────────────

async def _get_or_create_profile(db: DbDep, principal: PrincipalDep) -> RecruiterProfile:
    result = await db.execute(
        select(RecruiterProfile).where(
            RecruiterProfile.user_id == principal.user_id,
            RecruiterProfile.organization_id == principal.organization_id,
        )
    )
    profile = result.scalar_one_or_none()
    if profile is None:
        profile = RecruiterProfile(
            user_id=principal.user_id,
            organization_id=principal.organization_id,
            preferences={},
        )
        db.add(profile)
        await db.flush()
    return profile


# ── Profile Endpoints ────────────────────────────────────────────────

@router.get("/profile", response_model=ProfileOut)
async def get_profile(principal: PrincipalDep, db: DbDep) -> ProfileOut:
    user = await db.get(User, principal.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return ProfileOut(
        id=str(user.id),
        email=user.email,
        name=user.name,
        role=principal.membership_role,
        organization_id=str(principal.organization_id),
        created_at=user.created_at.isoformat(),
    )


@router.patch("/profile", response_model=ProfileOut)
async def update_profile(
    payload: UpdateProfileInput,
    principal: PrincipalDep,
    db: DbDep,
) -> ProfileOut:
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=422, detail="Name cannot be empty")

    user = await db.get(User, principal.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    user.name = clean_name
    await db.flush()

    return ProfileOut(
        id=str(user.id),
        email=user.email,
        name=user.name,
        role=principal.membership_role,
        organization_id=str(principal.organization_id),
        created_at=user.created_at.isoformat(),
    )


# ── Organization Endpoints ───────────────────────────────────────────

@router.get("/organization", response_model=OrganizationOut)
async def get_organization(principal: PrincipalDep, db: DbDep) -> OrganizationOut:
    org = await db.get(Organization, principal.organization_id)
    if org is None:
        raise HTTPException(status_code=404, detail="Organization not found")

    members_query = await db.execute(
        select(Membership, User)
        .join(User, Membership.user_id == User.id)
        .where(Membership.organization_id == principal.organization_id)
        .order_by(User.created_at.asc())
    )
    members_rows = members_query.all()

    members = [
        OrganizationMemberOut(
            user_id=str(u.id),
            name=u.name,
            email=u.email,
            role=m.role,
            joined_at=u.created_at.isoformat(),
        )
        for m, u in members_rows
    ]

    return OrganizationOut(
        id=str(org.id),
        name=org.name,
        created_at=org.created_at.isoformat(),
        current_user_role=principal.membership_role,
        members=members,
    )


@router.patch("/organization", response_model=OrganizationOut)
async def update_organization(
    payload: UpdateOrganizationInput,
    principal: PrincipalDep,
    db: DbDep,
) -> OrganizationOut:
    if principal.membership_role != "admin":  # G-16
        raise HTTPException(status_code=403, detail="Only a workspace admin can rename the workspace.")
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=422, detail="Organization name cannot be empty")

    org = await db.get(Organization, principal.organization_id)
    if org is None:
        raise HTTPException(status_code=404, detail="Organization not found")

    org.name = clean_name
    await db.flush()

    members_query = await db.execute(
        select(Membership, User)
        .join(User, Membership.user_id == User.id)
        .where(Membership.organization_id == principal.organization_id)
        .order_by(User.created_at.asc())
    )
    members_rows = members_query.all()
    members = [
        OrganizationMemberOut(
            user_id=str(u.id),
            name=u.name,
            email=u.email,
            role=m.role,
            joined_at=u.created_at.isoformat(),
        )
        for m, u in members_rows
    ]

    return OrganizationOut(
        id=str(org.id),
        name=org.name,
        created_at=org.created_at.isoformat(),
        current_user_role=principal.membership_role,
        members=members,
    )


# ── Notification Preferences ─────────────────────────────────────────

@router.get("/notifications", response_model=NotificationPreferences)
async def get_notification_preferences(
    principal: PrincipalDep,
    db: DbDep,
) -> NotificationPreferences:
    profile = await _get_or_create_profile(db, principal)
    prefs = profile.preferences.get("notifications") or {}
    return NotificationPreferences(**prefs)


@router.put("/notifications", response_model=NotificationPreferences)
async def update_notification_preferences(
    payload: NotificationPreferences,
    principal: PrincipalDep,
    db: DbDep,
) -> NotificationPreferences:
    profile = await _get_or_create_profile(db, principal)
    new_prefs = dict(profile.preferences)
    new_prefs["notifications"] = payload.model_dump()
    profile.preferences = new_prefs
    flag_modified(profile, "preferences")
    await db.flush()
    return payload


# ── UI / Workspace Preferences ───────────────────────────────────────

@router.get("/preferences", response_model=UiPreferences)
async def get_ui_preferences(
    principal: PrincipalDep,
    db: DbDep,
) -> UiPreferences:
    profile = await _get_or_create_profile(db, principal)
    prefs = profile.preferences.get("ui_preferences") or {}
    return UiPreferences(**prefs)


@router.put("/preferences", response_model=UiPreferences)
async def update_ui_preferences(
    payload: UiPreferences,
    principal: PrincipalDep,
    db: DbDep,
) -> UiPreferences:
    profile = await _get_or_create_profile(db, principal)
    new_prefs = dict(profile.preferences)
    new_prefs["ui_preferences"] = payload.model_dump()
    profile.preferences = new_prefs
    flag_modified(profile, "preferences")
    await db.flush()
    return payload


# ── Security Endpoints ───────────────────────────────────────────────

@router.get("/security/session", response_model=SessionInfoOut)
async def get_session_info(
    request: Request,
    principal: PrincipalDep,
    db: DbDep,
    settings: SettingsDep,
) -> SessionInfoOut:
    token = request.cookies.get(settings.cookie_name)
    if not token:
        raise HTTPException(status_code=401, detail="No session token found")

    session = await resolve_session(db, settings=settings, raw_token=token)
    if session is None:
        raise HTTPException(status_code=401, detail="Session expired or invalid")

    return SessionInfoOut(
        session_id=str(session.id),
        created_at=session.created_at.isoformat(),
        expires_at=session.expires_at.isoformat(),
        auth_type="HttpOnly Secure Session Cookie",
        is_current=True,
    )


@router.post("/security/change-password")
async def change_password(
    payload: ChangePasswordInput,
    principal: PrincipalDep,
    db: DbDep,
    request: Request,
    settings: SettingsDep,
) -> dict[str, str]:
    user = await db.get(User, principal.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    if not verify_password(user.password_hash, payload.current_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=400, detail="New password cannot be the same as your current password")

    user.password_hash = hash_password(payload.new_password)
    await db.flush()

    # G-31: a password change ends every other session and all extension
    # tokens, so a stolen session or token stops working. The session making
    # the change stays signed in.
    from sqlalchemy import update

    from recruiter_ai.domain.models.sourcing import ExtensionToken
    from recruiter_ai.infra.sessions import revoke_other_sessions

    current_token = request.cookies.get(settings.cookie_name)
    ended = await revoke_other_sessions(db, settings=settings, user_id=user.id, keep_raw_token=current_token)
    await db.execute(
        update(ExtensionToken)
        .where(ExtensionToken.user_id == user.id, ExtensionToken.is_revoked.is_(False))
        .values(is_revoked=True)
    )
    await db.flush()

    return {
        "status": "password_updated",
        "message": f"Password updated successfully. Signed out {ended} other session(s) and the browser extension.",
    }


# ── Integrations Catalog ─────────────────────────────────────────────

@router.get("/integrations", response_model=IntegrationsCatalogOut)
async def get_integrations_catalog(principal: PrincipalDep) -> IntegrationsCatalogOut:
    # Recruiter AI uses direct public application forms and resume ingestion as live intake channels.
    # External ATS connectors are currently planned/staged.
    return IntegrationsCatalogOut(
        active_intake_channels=[
            {
                "channel": "Public Application Portal",
                "status": "active",
                "description": "Custom branded career application page generated for each published hiring goal.",
            },
            {
                "channel": "Direct Resume Ingestion",
                "status": "active",
                "description": "Multi-file PDF and DOCX resume parsing, text chunking, and vector embedding indexing.",
            },
            {
                "channel": "Spreadsheet (CSV) Import",
                "status": "active",
                "description": "Add people from a CSV with column mapping; each row is checked on its own and read "
                "from what it says.",
            },
            {
                "channel": "LinkedIn Job Feed",
                "status": "active",
                "description": "Your open roles as a LinkedIn job feed; candidates apply on your Recruiter AI job page.",
            },
            # D31
            {
                "channel": "Google for Jobs and Indeed",
                "status": "active",
                "description": "Every job page carries the job details Google and Indeed read; an Indeed-format "
                "feed lists every open job for Indeed and other job sites.",
            },
            {
                "channel": "Greenhouse Import",
                "status": "active",
                "description": "Import a Greenhouse job's active candidates, with their resumes, using your own "
                "Harvest V3 credentials. Read-only.",
            },
            {
                "channel": "Chrome Extension",
                "status": "active",
                "description": "Add someone to a role, with their resume, from the browser toolbar.",
            },
        ],
        ats_providers=[
            IntegrationProviderOut(
                id="ashby",
                name="Ashby",
                status="planned",
                status_label="Planned (Phase 2)",
                category="Applicant Tracking System",
                description="Bi-directional candidate sync and interview feedback with Ashby.",
                capabilities=["Job Requisition Sync", "Candidate Import", "Stage Write-back"],
                connected=False,
                last_sync=None,
            ),
            IntegrationProviderOut(
                id="workable",
                name="Workable",
                status="planned",
                status_label="Planned (Phase 2)",
                category="Applicant Tracking System",
                description="Automated pipeline synchronization and applicant ingest from Workable.",
                capabilities=["Job Requisition Sync", "Candidate Import", "Stage Write-back"],
                connected=False,
                last_sync=None,
            ),
            IntegrationProviderOut(
                id="zoho",
                name="Zoho Recruit",
                status="planned",
                status_label="Planned (Phase 2)",
                category="Applicant Tracking System",
                description="Integration with Zoho Recruit candidate pipelines and job postings.",
                capabilities=["Job Requisition Sync", "Candidate Import"],
                connected=False,
                last_sync=None,
            ),
        ],
    )


# ---------------------------------------------------------------- S3: LinkedIn job feed


class JobFeedOut(BaseModel):
    enabled: bool
    feed_url: str | None = None
    linkedin_company_id: str | None = None
    published_jobs: int = 0


class JobFeedIn(BaseModel):
    enabled: bool
    # LinkedIn company page ids are numeric.
    linkedin_company_id: str | None = Field(default=None, max_length=32, pattern=r"^\d*$")
    rotate: bool = False


async def _job_feed_out(db, org: Organization, settings) -> JobFeedOut:
    from sqlalchemy import func

    from recruiter_ai.domain.models.public_job import PublicJob

    count = (
        await db.execute(
            select(func.count()).select_from(PublicJob).where(
                PublicJob.organization_id == org.id, PublicJob.status == "published"
            )
        )
    ).scalar() or 0
    url = None
    if org.job_feed_token:
        # Served by the API at /v1/* on the same host as the app (ALB routing).
        url = f"{settings.app_url.rstrip('/')}/v1/public/job-feeds/{org.job_feed_token}.xml"
    return JobFeedOut(
        enabled=bool(org.job_feed_token), feed_url=url, linkedin_company_id=org.linkedin_company_id,
        published_jobs=int(count),
    )


@router.get("/job-feed", response_model=JobFeedOut)
async def get_job_feed(principal: PrincipalDep, db: DbDep, settings: SettingsDep) -> JobFeedOut:
    org = await db.get(Organization, principal.organization_id)
    return await _job_feed_out(db, org, settings)


@router.put("/job-feed", response_model=JobFeedOut)
async def update_job_feed(payload: JobFeedIn, principal: PrincipalDep, db: DbDep, settings: SettingsDep) -> JobFeedOut:
    import secrets

    if principal.membership_role != "admin":
        raise HTTPException(status_code=403, detail="Only a workspace admin can do this.")
    org = await db.get(Organization, principal.organization_id)
    org.linkedin_company_id = (payload.linkedin_company_id or "").strip() or None
    if not payload.enabled:
        org.job_feed_token = None
    elif payload.rotate or not org.job_feed_token:
        org.job_feed_token = secrets.token_urlsafe(32)
    await db.flush()
    return await _job_feed_out(db, org, settings)
