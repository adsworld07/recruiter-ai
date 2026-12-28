"""Signed JWTs for the web session cookie and the extension access token.

The signature, issuer, audience and expiry are checked first; callers then
load the database row the token is tied to (`sid`). That second step is
deliberate: sign-out, a password change and a suspension must end access at
once, which a token trusted on its signature alone cannot do.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

import jwt

from recruiter_ai.infra.settings import Settings

ALGORITHM = "HS256"
ISSUER = "recruiter_ai"
WEB_AUDIENCE = "recruiter-ai-web"
EXTENSION_AUDIENCE = "recruiter-ai-extension"
_CLAIMS = ["iss", "aud", "sub", "org", "sid", "jti", "iat", "exp"]


@dataclass(frozen=True)
class TokenClaims:
    user_id: UUID
    organization_id: UUID
    session_id: UUID


def _signing_key(settings: Settings) -> bytes:
    """A key used only for JWTs, derived so SECRET_KEY's other uses (token
    hashes) never share key material with a signature."""
    return hmac.new(settings.secret_key.get_secret_value().encode(), b"recruiter-ai-jwt-v1", hashlib.sha256).digest()


def issue_token(
    settings: Settings,
    *,
    audience: str,
    user_id: UUID,
    organization_id: UUID,
    session_id: UUID,
    issued_at: datetime,
    expires_at: datetime,
) -> str:
    """Identifiers only: a JWT is readable by whoever holds it."""
    return jwt.encode(
        {
            "iss": ISSUER,
            "aud": audience,
            "sub": str(user_id),
            "org": str(organization_id),
            "sid": str(session_id),
            # Two tokens for one session in the same second must still differ.
            "jti": str(uuid4()),
            "iat": int(issued_at.timestamp()),
            "exp": int(expires_at.timestamp()),
        },
        _signing_key(settings),
        algorithm=ALGORITHM,
    )


def decode_token(settings: Settings, raw_token: str, *, audience: str) -> TokenClaims | None:
    """The verified claims, or None for anything forged, expired or malformed."""
    try:
        claims = jwt.decode(
            raw_token,
            _signing_key(settings),
            algorithms=[ALGORITHM],
            audience=audience,
            issuer=ISSUER,
            options={"require": _CLAIMS},
        )
        return TokenClaims(UUID(claims["sub"]), UUID(claims["org"]), UUID(claims["sid"]))
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
        return None
