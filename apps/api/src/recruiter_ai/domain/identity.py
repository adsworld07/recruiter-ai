from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession

from recruiter_ai.domain.enums import MembershipRole
from recruiter_ai.domain.models.organization import Organization
from recruiter_ai.domain.models.recruiter_profile import RecruiterProfile
from recruiter_ai.domain.models.user import Membership, User
from recruiter_ai.domain.repositories import ConflictError, get_user_by_email
from recruiter_ai.infra.passwords import hash_password, verify_password


class RegisterInput(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=256)
    name: str | None = None
    organization_name: str = Field(min_length=1, max_length=200)
    # Pilot sign-up code (domain/access.py); not needed for an allowed domain.
    access_code: str | None = Field(default=None, max_length=200)


class LoginInput(BaseModel):
    email: EmailStr
    password: str


class RegisteredAccount(BaseModel):
    user_id: UUID
    organization_id: UUID
    email: str
    organization_name: str


async def register_account(session: AsyncSession, data: RegisterInput) -> RegisteredAccount:
    existing = await get_user_by_email(session, str(data.email))
    if existing is not None:
        raise ConflictError("An account with this email already exists")

    org = Organization(name=data.organization_name)
    user = User(
        email=str(data.email),
        password_hash=hash_password(data.password),
        name=data.name,
    )
    session.add(org)
    session.add(user)
    await session.flush()

    session.add(
        Membership(
            organization_id=org.id,
            user_id=user.id,
            # G-16: whoever creates the workspace administers it.
            role=MembershipRole.ADMIN.value,
        )
    )
    session.add(
        RecruiterProfile(
            user_id=user.id,
            organization_id=org.id,
            preferences={},
        )
    )
    await session.flush()
    return RegisteredAccount(
        user_id=user.id,
        organization_id=org.id,
        email=user.email,
        organization_name=org.name,
    )


async def authenticate_user(session: AsyncSession, data: LoginInput) -> User | None:
    user = await get_user_by_email(session, str(data.email))
    if user is None:
        return None
    if not verify_password(user.password_hash, data.password):
        return None
    return user
