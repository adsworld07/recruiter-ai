"""Fixed-window rate limiting for abuse-prone public endpoints (G-13).

Backed by Redis (the ARQ connection) when the app runs with its lifespan, and
by an in-process store otherwise (tests, scripts). If Redis errors, the request
is allowed and the error is logged: authentication must not go down with the
cache, and the failure is visible rather than silent.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import time
from dataclasses import dataclass
from typing import Any, Protocol

from fastapi import Request

from recruiter_ai.domain.repositories import DomainError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Limit:
    scope: str
    max_requests: int
    window_seconds: int


# Defaults sized for real recruiters and candidates, not for scripts.
LOGIN_PER_ACCOUNT = Limit("login-account", 10, 15 * 60)
LOGIN_PER_IP = Limit("login-ip", 50, 15 * 60)
REGISTER_PER_IP = Limit("register-ip", 20, 60 * 60)
APPLY_PER_IP = Limit("apply-ip", 20, 60 * 60)
APPLY_PER_EMAIL = Limit("apply-email", 5, 60 * 60)
SCREENING_PER_TOKEN = Limit("screening-token", 10, 60 * 60)
INTERVIEW_PER_TOKEN = Limit("interview-token", 20, 60 * 60)
# B-14: a hiring manager going through a shortlist.
REVIEW_PER_TOKEN = Limit("review-token", 120, 60 * 60)
# A recruiter checking benchmark labels: five people, about 35 saved answers each, plus page loads.
LABEL_REVIEW_PER_TOKEN = Limit("label-review-token", 600, 60 * 60)
# D35: the job page asks once per visit whether an invitation has a resume on file.
INVITE_LOOKUP_PER_IP = Limit("invite-lookup-ip", 60, 60 * 60)
# D28: each free-time lookup calls the calendar providers once per interviewer.
CALENDAR_LOOKUPS_PER_USER = Limit("calendar-lookups-user", 60, 60 * 60)
PASSWORD_RESET_PER_IP = Limit("password-reset-ip", 10, 60 * 60)
PASSWORD_RESET_PER_EMAIL = Limit("password-reset-email", 3, 60 * 60)
VERIFY_EMAIL_PER_USER = Limit("verify-email-user", 5, 60 * 60)
VERIFY_EMAIL_PER_IP = Limit("verify-email-ip", 30, 60 * 60)
FEEDBACK_PER_USER = Limit("feedback-user", 20, 60 * 60)


class RateLimited(DomainError):
    def __init__(self) -> None:
        super().__init__("rate_limited", "Too many requests. Please wait and try again.", 429)


class RateLimiterBackend(Protocol):
    async def hit(self, key: str, window_seconds: int) -> int: ...


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._counts: dict[str, int] = {}

    async def hit(self, key: str, window_seconds: int) -> int:
        self._counts[key] = self._counts.get(key, 0) + 1
        return self._counts[key]


class RedisRateLimiter:
    def __init__(self, redis: Any) -> None:
        self._redis = redis

    async def hit(self, key: str, window_seconds: int) -> int:
        count = await self._redis.incr(key)
        if count == 1:
            await self._redis.expire(key, window_seconds)
        return int(count)


PROXY_HEADER = "x-recruiter-ai-proxy"
# Our own hops (Docker, a VPC), never a visitor.
_INSIDE = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10"))


def _address(value: str | None) -> str | None:
    try:
        return str(ipaddress.ip_address((value or "").strip()))
    except ValueError:
        return None


def from_website(request: Request) -> bool:
    """Our website's proxy vouched for this request. Vercel sets the header in
    its routing layer, replacing anything a visitor sends."""
    secret = getattr(request.app.state.settings, "proxy_secret", None)
    sent = request.headers.get(PROXY_HEADER, "")
    return secret is not None and hmac.compare_digest(sent.encode(), secret.get_secret_value().encode())


def client_ip(request: Request) -> str:
    """Who to count a request against (CTO review F7).

    A forwarding header is only as good as whoever wrote it. Vercel's word for
    the visitor (X-Real-IP) counts when it comes with the shared secret.
    Otherwise it is the address our own proxy saw connect: the LAST one in
    X-Forwarded-For that is not one of our own hops. Anything before that was
    supplied by the caller."""
    settings = getattr(request.app.state, "settings", None)
    if settings is not None and getattr(settings, "trust_forwarded_for", False):
        if from_website(request) and (visitor := _address(request.headers.get("x-real-ip"))):
            return visitor
        hops = [a for a in map(_address, request.headers.get("x-forwarded-for", "").split(",")) if a]
        for hop in reversed(hops):
            if not any(ipaddress.ip_address(hop) in net for net in _INSIDE):
                return hop
        if hops:
            return hops[-1]
    return request.client.host if request.client else "unknown"


def _now() -> float:
    # The one clock the limiter reads. A fixed window starts afresh at each
    # boundary, so anything that counts up to a limit must stay inside one
    # window; tests hold this steady instead of racing the wall clock.
    return time.time()


def _identity(value: str) -> str:
    # Never store raw emails or tokens in rate-limit keys.
    return hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()[:32]


async def enforce(request: Request, limit: Limit, identity: str) -> None:
    backend: RateLimiterBackend | None = getattr(request.app.state, "rate_limiter", None)
    if backend is None:
        return
    window = int(_now() // limit.window_seconds)
    key = f"rl:{limit.scope}:{_identity(identity)}:{window}"
    try:
        count = await backend.hit(key, limit.window_seconds)
    except Exception:
        logger.exception("rate_limiter_unavailable scope=%s (request allowed)", limit.scope)
        return
    if count > limit.max_requests:
        logger.warning("rate_limited scope=%s", limit.scope)
        raise RateLimited()
