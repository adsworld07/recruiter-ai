"""In-request retries for transient model-provider failures.

The worker retries whole jobs with backoff; an HTTP request has no such
safety net, and a single throttled or 5xx call used to surface as a failure
(or, in role reading, as a search silently missing its function). Recruiter-
facing generation calls go through this: a short, bounded wait, then the
original error if the provider is still unavailable.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

from recruiter_ai.llm.gateway import TransientProviderError

T = TypeVar("T")

# Kept short: a recruiter is waiting on the request.
DELAYS_SECONDS: tuple[float, ...] = (1.5, 4.0)


async def with_transient_retry(make_call: Callable[[], Awaitable[T]]) -> T:
    for delay in (*DELAYS_SECONDS, None):
        try:
            return await make_call()
        except TransientProviderError:
            if delay is None:
                raise
            await asyncio.sleep(delay)
    raise AssertionError("unreachable")
