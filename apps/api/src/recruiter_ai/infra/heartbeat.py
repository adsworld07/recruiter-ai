"""The worker's sign of life (CTO review F6).

The worker writes one Redis key that runs out by itself. ARQ has one too, but it
lasts an hour, so a dead worker went on looking alive. This one is gone within
90 seconds, and `/readyz` then answers 503.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

KEY = "recruiter-ai:worker:heartbeat"
LASTS_SECONDS = 90
EVERY_SECONDS = 20.0  # four chances before it runs out, on a slow machine too


async def beat(redis: Any) -> None:
    await redis.set(KEY, datetime.now(UTC).isoformat(), ex=LASTS_SECONDS)


async def keep_beating(redis: Any) -> None:
    while True:
        try:
            await beat(redis)
        except Exception as exc:  # Redis restarting: the next beat tries again
            logger.warning("worker_heartbeat_failed error=%s", type(exc).__name__)
        await asyncio.sleep(EVERY_SECONDS)


async def worker_alive(redis: Any) -> bool:
    return bool(await redis.get(KEY))
