"""Screening link tokens (G-30).

The database never stores a usable link. The token in a candidate's email is
derived from the communication id with a server secret (so a retry after an
uncertain delivery reproduces the same link), and only its SHA-256 hash is
stored. A database copy alone cannot open any candidate's screening page.

Rotating SECRET_KEY changes every derived token: links already emailed stop
working (they also expire after 14 days).
"""

from __future__ import annotations

import hashlib
import hmac
from uuid import UUID

from recruiter_ai.infra.settings import get_settings

_CONTEXT = b"recruiter-ai:screening-link:v1:"


def derive_screening_token(communication_id: UUID) -> str:
    key = get_settings().secret_key.get_secret_value().encode()
    digest = hmac.new(key, _CONTEXT + str(communication_id).encode(), hashlib.sha256).hexdigest()
    return digest[:32]  # 128 bits, lowercase hex


def hash_screening_token(token: str) -> str:
    return hashlib.sha256(token.strip().lower().encode()).hexdigest()
