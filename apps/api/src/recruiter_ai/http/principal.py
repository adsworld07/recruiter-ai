from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    organization_id: UUID
    email: str
    name: str | None
    membership_role: str
    # Whether the person has confirmed their account email (domain/access.py).
    email_verified: bool
    # D30: Recruiter AI staff ("owner" | "operator"); None for every customer.
    platform_role: str | None = None
