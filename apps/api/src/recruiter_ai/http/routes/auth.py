import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from recruiter_ai.infra import ratelimit
from recruiter_ai.domain.identity import LoginInput, RegisterInput, authenticate_user, register_account
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.user import Membership, User
from recruiter_ai.http.deps import DbDep, PrincipalDep, SettingsDep
from recruiter_ai.infra.sessions import create_session, revoke_session

router = APIRouter(prefix="/v1/auth", tags=["auth"])
_auth_logger = logging.getLogger("recruiter_ai.auth")


def _set_cookie(response: Response, settings: SettingsDep, token: str) -> None:
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.session_ttl_seconds,
        path="/",
    )


async def _refuse_suspended(db: DbDep, user: User, organization_id) -> None:
    """D30: a paused account or workspace is told so at sign-in (after the
    password is checked, so it reveals nothing to someone guessing)."""
    from recruiter_ai.platform.access import suspension_message

    message = suspension_message(user, await db.get(Organization, organization_id))
    if message:
        raise HTTPException(status_code=403, detail=message)


@router.get("/registration")
async def registration_status(settings: SettingsDep, db: DbDep) -> dict[str, Any]:
    """Whether a new workspace can be created here, so the sign-up page can
    say so before anyone fills in a form. Never lists the allowed domains."""
    from recruiter_ai.domain.access import registration_policy

    policy = registration_policy(settings)
    if policy.mode != "open" and not policy.accepts_code:
        # D30: a closed or domain-only pilot still opens for whoever holds a
        # code the operator issued from the admin dashboard.
        from recruiter_ai.platform.access import any_active_signup_invite

        if await any_active_signup_invite(db):
            return {"mode": "invite_only", "accepts_code": True}
    return {"mode": policy.mode, "accepts_code": policy.accepts_code}


async def _send_verification(db: DbDep, settings: SettingsDep, user: User) -> None:
    """Issue a link, commit it, then email it. A failed send is logged; the
    person can ask again from the banner in the app."""
    from recruiter_ai.communication import emails
    from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider
    from recruiter_ai.domain import access

    token = await access.issue_verification(db, user_id=user.id)
    await db.commit()
    email = emails.verify_email(app_url=settings.app_url, token=token, name=user.name, days=access.VERIFICATION_TTL.days)
    try:
        await ResendEmailProvider(settings).send_email(
            **email._asdict(), to_email=user.email,
            idempotency_key=f"verify-email:{access.token_hash(token)}",
        )
    except (EmailNotSent, EmailDeliveryUncertain) as exc:
        _auth_logger.warning("verify_email.email_failed user=%s error=%s", user.id, exc)


@router.post("/register")
async def register(
    payload: RegisterInput, db: DbDep, settings: SettingsDep, response: Response, request: Request
) -> dict[str, Any]:
    from recruiter_ai.domain import access

    await ratelimit.enforce(request, ratelimit.REGISTER_PER_IP, ratelimit.client_ip(request))
    from recruiter_ai.platform.access import claim_signup_invite

    # D30: a single-use code from the admin dashboard admits one workspace,
    # whatever the environment's own policy says.
    invite = await claim_signup_invite(db, payload.access_code, str(payload.email))
    if invite is None:
        access.check_registration(settings, str(payload.email), payload.access_code)
    account = await register_account(db, payload)
    if invite is not None:
        from datetime import UTC, datetime

        invite.used_at = datetime.now(UTC)
        invite.used_by_organization_id = account.organization_id
    user = await db.get(User, account.user_id)
    assert user is not None
    _, token = await create_session(
        db,
        settings=settings,
        user_id=account.user_id,
        organization_id=account.organization_id,
    )
    _set_cookie(response, settings, token)
    if access.verification_required(settings):
        await _send_verification(db, settings, user)
    else:
        access.mark_verified(user)
    return {
        "user_id": str(account.user_id),
        "organization_id": str(account.organization_id),
        "email": account.email,
        "organization_name": account.organization_name,
        "email_verified": user.email_verified_at is not None,
    }


@router.post("/verify-email/resend", status_code=202)
async def resend_verification(
    principal: PrincipalDep, db: DbDep, settings: SettingsDep, request: Request
) -> dict[str, Any]:
    await ratelimit.enforce(request, ratelimit.VERIFY_EMAIL_PER_USER, str(principal.user_id))
    user = await db.get(User, principal.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if user.email_verified_at is not None:
        return {"email_verified": True, "message": "Your email is already confirmed."}
    await _send_verification(db, settings, user)
    return {"email_verified": False, "message": f"We've sent a new confirmation link to {user.email}."}


@router.post("/verify-email/{token}")
async def verify_email(token: str, db: DbDep, request: Request) -> dict[str, Any]:
    from recruiter_ai.domain import access

    await ratelimit.enforce(request, ratelimit.VERIFY_EMAIL_PER_IP, ratelimit.client_ip(request))
    user = await access.complete_verification(db, token)
    await db.commit()
    _auth_logger.info("verify_email.completed user=%s", user.id)
    return {"email_verified": True, "email": user.email}


@router.post("/login")
async def login(
    payload: LoginInput, db: DbDep, settings: SettingsDep, response: Response, request: Request
) -> dict[str, str]:
    # G-13: brute-force protection per account and per source address.
    await ratelimit.enforce(request, ratelimit.LOGIN_PER_IP, ratelimit.client_ip(request))
    await ratelimit.enforce(request, ratelimit.LOGIN_PER_ACCOUNT, str(payload.email))
    user = await authenticate_user(db, payload)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    membership = (
        await db.execute(select(Membership).where(Membership.user_id == user.id).limit(1))
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status_code=403, detail="No organization membership")
    await _refuse_suspended(db, user, membership.organization_id)
    _, token = await create_session(
        db,
        settings=settings,
        user_id=user.id,
        organization_id=membership.organization_id,
    )
    _set_cookie(response, settings, token)
    org = await db.get(Organization, membership.organization_id)
    return {
        "user_id": str(user.id),
        "organization_id": str(membership.organization_id),
        "email": user.email,
        "organization_name": org.name if org else "",
    }


@router.post("/logout")
async def logout(
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    response: Response,
    principal: PrincipalDep,
) -> dict[str, str]:
    token = request.cookies.get(settings.cookie_name)
    if token:
        await revoke_session(db, settings=settings, raw_token=token)
    response.delete_cookie(settings.cookie_name, path="/")
    return {"status": "logged_out"}


@router.get("/session")
async def session_status(request: Request, db: DbDep, settings: SettingsDep) -> dict[str, Any]:
    """Who is signed in, if anyone. Always 200, so the app's start-up check
    never logs a failed request in the browser for a signed-out visitor.
    `/me` keeps answering 401 for callers that require a session."""
    from recruiter_ai.http.deps import get_principal

    try:
        principal = await get_principal(
            request, db, settings, request.cookies.get(settings.cookie_name)
        )
    except HTTPException:
        return {"authenticated": False, "user": None}
    return {"authenticated": True, "user": await me(principal)}


@router.get("/me")
async def me(principal: PrincipalDep) -> dict[str, Any]:
    return {
        "user_id": str(principal.user_id),
        "organization_id": str(principal.organization_id),
        "email": principal.email,
        "name": principal.name,
        "role": principal.membership_role,
        "email_verified": principal.email_verified,
        "platform_role": principal.platform_role,
    }


# ── Extension Authentication Endpoints ─────────────────────────────────

from recruiter_ai.infra.extension_tokens import (
    create_extension_tokens,
    refresh_extension_access_token,
    revoke_extension_token,
)


class ExtensionLoginRequest(BaseModel):
    email: str
    password: str
    client_name: str = Field(default="Recruiter AI Chrome Extension")


class ExtensionRefreshRequest(BaseModel):
    refresh_token: str


class ExtensionRevokeRequest(BaseModel):
    refresh_token: str


@router.post("/extension/login")
async def extension_login(
    payload: ExtensionLoginRequest,
    db: DbDep,
    settings: SettingsDep,
    request: Request,
) -> dict[str, Any]:
    """Authenticate the Chrome extension and issue scoped access & refresh tokens."""
    await ratelimit.enforce(request, ratelimit.LOGIN_PER_IP, ratelimit.client_ip(request))
    await ratelimit.enforce(request, ratelimit.LOGIN_PER_ACCOUNT, str(payload.email))
    user = await authenticate_user(db, LoginInput(email=payload.email, password=payload.password))
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    membership = (
        await db.execute(select(Membership).where(Membership.user_id == user.id).limit(1))
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status_code=403, detail="No organization membership")
    await _refuse_suspended(db, user, membership.organization_id)

    org = await db.get(Organization, membership.organization_id)

    _, access_token, refresh_token = await create_extension_tokens(
        db,
        settings=settings,
        user_id=user.id,
        organization_id=membership.organization_id,
        client_name=payload.client_name,
    )

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "Bearer",
        "expires_in": 3600,
        "user": {
            "id": str(user.id),
            "organization_id": str(membership.organization_id),
            "organization_name": org.name if org else "",
            "email": user.email,
            "name": user.name,
            "role": membership.role,
        },
    }


@router.post("/extension/refresh")
async def extension_refresh(
    payload: ExtensionRefreshRequest,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Exchange a valid extension refresh token for a newly rolled access token and rotated refresh token."""
    res = await refresh_extension_access_token(
        db, settings=settings, raw_refresh_token=payload.refresh_token
    )
    if res is None:
        await db.commit()
        raise HTTPException(status_code=401, detail="Invalid, expired, or revoked refresh token")

    _, new_access_token, new_refresh_token = res
    await db.commit()
    return {
        "access_token": new_access_token,
        "refresh_token": new_refresh_token,
        "token_type": "Bearer",
        "expires_in": 3600,
    }


@router.post("/extension/revoke")
async def extension_revoke(
    payload: ExtensionRevokeRequest,
    db: DbDep,
    settings: SettingsDep,
) -> dict[str, str]:
    """Explicitly revoke an extension session and its refresh token."""
    revoked = await revoke_extension_token(
        db, settings=settings, raw_refresh_token=payload.refresh_token
    )
    if not revoked:
        raise HTTPException(status_code=404, detail="Token not found or already revoked")
    return {"status": "revoked"}


@router.get("/extension/me")
async def extension_me(principal: PrincipalDep, db: DbDep) -> dict[str, Any]:
    """Validate active extension token and return current principal details."""
    org = await db.get(Organization, principal.organization_id)
    return {
        "user_id": str(principal.user_id),
        "organization_id": str(principal.organization_id),
        "organization_name": org.name if org else "",
        "email": principal.email,
        "name": principal.name,
        "role": principal.membership_role,
    }



# ---------------------------------------------------------------- password reset

_reset_logger = logging.getLogger("recruiter_ai.auth.password_reset")


class PasswordResetRequestIn(BaseModel):
    email: EmailStr


class PasswordResetCompleteIn(BaseModel):
    password: str = Field(min_length=8, max_length=256)


RESET_REQUESTED_MESSAGE = (
    "If an account uses that email, we've sent a link to reset the password. It works once, for one hour."
)


@router.post("/password-reset", status_code=202)
async def request_password_reset(
    payload: PasswordResetRequestIn, db: DbDep, settings: SettingsDep, request: Request
) -> dict[str, str]:
    """Always the same answer, so it never reveals whether an account exists."""
    from recruiter_ai.communication import emails
    from recruiter_ai.communication.email import EmailDeliveryUncertain, EmailNotSent, ResendEmailProvider
    from recruiter_ai.domain import password_reset
    from recruiter_ai.domain.models.user import User

    await ratelimit.enforce(request, ratelimit.PASSWORD_RESET_PER_IP, ratelimit.client_ip(request))
    await ratelimit.enforce(request, ratelimit.PASSWORD_RESET_PER_EMAIL, payload.email)
    user = (await db.execute(select(User).where(User.email == payload.email))).scalar_one_or_none()
    if user is None:
        return {"message": RESET_REQUESTED_MESSAGE}
    token = await password_reset.issue(db, user_id=user.id, ttl=password_reset.SELF_SERVICE_TTL)
    await db.commit()
    email = emails.reset_password(
        app_url=settings.app_url, token=token, minutes=int(password_reset.SELF_SERVICE_TTL.total_seconds() // 60)
    )
    try:
        await ResendEmailProvider(settings).send_email(
            **email._asdict(), to_email=user.email,
            idempotency_key=f"password-reset:{password_reset.token_hash(token)}",
        )
    except (EmailNotSent, EmailDeliveryUncertain) as exc:
        # The person sees the same answer; an admin can still issue a link.
        _reset_logger.warning("password_reset.email_failed user=%s error=%s", user.id, exc)
    return {"message": RESET_REQUESTED_MESSAGE}


@router.get("/password-reset/{token}")
async def view_password_reset(token: str, db: DbDep, request: Request) -> dict[str, str]:
    from recruiter_ai.domain import password_reset

    await ratelimit.enforce(request, ratelimit.PASSWORD_RESET_PER_IP, ratelimit.client_ip(request))
    _, user = await password_reset.open_link(db, token)
    return {"email": user.email}


@router.post("/password-reset/{token}")
async def complete_password_reset(
    token: str, payload: PasswordResetCompleteIn, db: DbDep, request: Request
) -> dict[str, str]:
    from recruiter_ai.domain import password_reset

    await ratelimit.enforce(request, ratelimit.PASSWORD_RESET_PER_IP, ratelimit.client_ip(request))
    user = await password_reset.complete(db, token, payload.password)
    await db.commit()
    _reset_logger.info("password_reset.completed user=%s", user.id)
    return {"message": "Your password is set. Sign in with it now.", "email": user.email}
