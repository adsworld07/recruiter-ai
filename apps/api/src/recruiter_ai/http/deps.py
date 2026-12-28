from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import Cookie, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.llm.calls import set_llm_scope
from recruiter_ai.domain.models.user import Membership, User
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.http.principal import Principal
from recruiter_ai.infra.sessions import resolve_session
from recruiter_ai.infra.settings import Settings
from recruiter_ai.llm.gateway import LLMGateway, build_gateway


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    factory = request.app.state.session_factory
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def get_session_factory(request: Request):
    return request.app.state.session_factory

SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
# F5: scope="function" saves before the reply is sent, for every route. (The
# default saves after it, so a failed save was answered with "done".) A reply
# that is still being written after the route returns needs a session of its own.
DbDep = Annotated[AsyncSession, Depends(get_db, scope="function")]
SessionFactoryDep = Annotated[Any, Depends(get_session_factory)]


from recruiter_ai.infra.extension_tokens import resolve_extension_access_token


async def _refuse_if_suspended(db: AsyncSession, user: User, organization_id) -> None:
    """D30: a suspended account or workspace is refused on every request,
    even with a session issued before the suspension."""
    from recruiter_ai.domain.models.organization import Organization
    from recruiter_ai.platform.access import suspension_message

    message = suspension_message(user, await db.get(Organization, organization_id))
    if message:
        raise HTTPException(status_code=403, detail=message)


async def get_principal(
    request: Request,
    db: DbDep,
    settings: SettingsDep,
    recruiter_ai_session: Annotated[str | None, Cookie(alias="recruiter_ai_session")] = None,
) -> Principal:
    # 1. Check for Bearer token in Authorization header (used by Chrome Extension)
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        bearer_token = auth_header[7:].strip()
        ext_token = await resolve_extension_access_token(db, settings=settings, raw_token=bearer_token)
        if ext_token is None:
            raise HTTPException(status_code=401, detail="Invalid or expired extension access token")
        user = await db.get(User, ext_token.user_id)
        if user is None:
            raise HTTPException(status_code=401, detail="User not found")
        membership = await db.execute(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.organization_id == ext_token.organization_id,
            )
        )
        member = membership.scalar_one_or_none()
        if member is None:
            raise HTTPException(status_code=403, detail="No organization membership")
        await _refuse_if_suspended(db, user, ext_token.organization_id)
        set_llm_scope(organization_id=ext_token.organization_id)
        return Principal(
            user_id=user.id,
            organization_id=ext_token.organization_id,
            email=user.email,
            name=user.name,
            membership_role=member.role,
            email_verified=user.email_verified_at is not None,
            platform_role=user.platform_role,
        )

    # 2. Fall back to web session cookie
    token = recruiter_ai_session or request.cookies.get(settings.cookie_name)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    row = await resolve_session(db, settings=settings, raw_token=token)
    if row is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = await db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    membership = await db.execute(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.organization_id == row.organization_id,
        )
    )
    member = membership.scalar_one_or_none()
    if member is None:
        raise HTTPException(status_code=403, detail="No organization membership")
    await _refuse_if_suspended(db, user, row.organization_id)
    set_llm_scope(organization_id=row.organization_id)
    return Principal(
        user_id=user.id,
        organization_id=row.organization_id,
        email=user.email,
        name=user.name,
        membership_role=member.role,
        email_verified=user.email_verified_at is not None,
        platform_role=user.platform_role,
    )


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def get_repo(db: DbDep, principal: PrincipalDep) -> TenantRepository:
    return TenantRepository(db, principal.organization_id)


RepoDep = Annotated[TenantRepository, Depends(get_repo)]


def require_verified_email(principal: PrincipalDep) -> Principal:
    """For anything that reaches people outside the workspace under its name:
    candidate emails and public job pages (domain/access.py)."""
    from recruiter_ai.domain.access import ensure_verified

    ensure_verified(principal.email_verified, principal.email)
    return principal


VerifiedPrincipalDep = Annotated[Principal, Depends(require_verified_email)]

def get_llm(request: Request, settings: SettingsDep) -> LLMGateway:
    # T14: every call is recorded; the organization comes from the principal
    # (set_llm_scope in get_principal).
    return build_gateway(settings, session_factory=getattr(request.app.state, "session_factory", None))


LlmDep = Annotated[LLMGateway, Depends(get_llm)]

from recruiter_ai.infra.embeddings import EmbeddingGateway, EmbeddingProviderNotConfigured, build_embedding_gateway
from recruiter_ai.llm.gateway import ProviderError

def get_embedding_gateway(settings: SettingsDep) -> EmbeddingGateway:
    try:
        return build_embedding_gateway(settings)
    except EmbeddingProviderNotConfigured as exc:
        # The recruiter is told the AI service is not available, as for any
        # other AI call without a key, not that something went wrong.
        raise ProviderError(str(exc)) from exc

EmbeddingDep = Annotated[EmbeddingGateway, Depends(get_embedding_gateway)]


from arq import ArqRedis

def get_arq_pool(request: Request) -> ArqRedis:
    return request.app.state.arq_pool

ArqDep = Annotated[ArqRedis, Depends(get_arq_pool)]


def require_platform_staff(principal: PrincipalDep) -> Principal:
    """D30: Recruiter AI staff only. Everyone else gets 404, so the admin API does
    not announce itself to customers."""
    if principal.platform_role not in ("owner", "operator"):
        raise HTTPException(status_code=404, detail="Not Found")
    return principal


PlatformStaffDep = Annotated[Principal, Depends(require_platform_staff)]


def require_platform_owner(principal: PlatformStaffDep) -> Principal:
    """D30: changes to accounts, money and staff are for owners."""
    if principal.platform_role != "owner":
        raise HTTPException(status_code=403, detail="Only a Recruiter AI owner can do this.")
    return principal


PlatformOwnerDep = Annotated[Principal, Depends(require_platform_owner)]
