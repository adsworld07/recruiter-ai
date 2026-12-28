"""System health and readiness probes."""

import logging
from typing import Any

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from recruiter_ai.infra.heartbeat import worker_alive
from recruiter_ai.infra.ratelimit import from_website
from recruiter_ai.infra.storage import check_storage_health

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/livez")
async def livez(request: Request, response: Response) -> dict[str, str]:
    """Process liveness probe. X-Recruiter-AI-Via says whether the website vouched for
    the request: a release checks it, because without it rate limits count every
    visitor as one (F7)."""
    response.headers["X-Recruiter-AI-Via"] = "website" if from_website(request) else "direct"
    return {"status": "ok"}


async def check_db_health(engine: Any) -> bool:
    """Execute a lightweight SELECT 1 query to verify database connectivity."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as e:
        logger.error("Readiness check: database unreachable: %s", type(e).__name__)
        return False


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    """Comprehensive readiness probe verifying all critical operational dependencies."""
    components: dict[str, str] = {
        "database": "down",
        "redis": "down",
        "storage": "down",
        "workers": "down",
    }

    # 1. Database Connectivity
    engine = getattr(request.app.state, "engine", None)
    if engine is not None and await check_db_health(engine):
        components["database"] = "up"

    # 2. Redis Connectivity
    try:
        arq_pool = getattr(request.app.state, "arq_pool", None)
        if arq_pool is not None:
            await arq_pool.ping()
            components["redis"] = "up"
    except Exception as e:
        logger.error("Readiness check: redis unreachable: %s", type(e).__name__)

    # 3. Storage Backend Health
    try:
        settings = getattr(request.app.state, "settings", None)
        if check_storage_health(settings):
            components["storage"] = "up"
        else:
            logger.error("Readiness check: storage backend reported unhealthy")
    except Exception as e:
        logger.error("Readiness check: storage check exception: %s", type(e).__name__)

    # 4. The worker. Without it nothing is read and nothing is sent, so the
    # service is not ready (F6). Its sign of life runs out within 90 seconds.
    try:
        arq_pool = getattr(request.app.state, "arq_pool", None)
        if arq_pool is not None and await worker_alive(arq_pool):
            components["workers"] = "up"
        else:
            logger.error("Readiness check: no worker is running")
    except Exception as e:
        logger.error("Readiness check: worker state unknown: %s", type(e).__name__)

    is_ready = all(state == "up" for state in components.values())

    status_code = status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE
    payload: dict[str, Any] = {
        "status": "ready" if is_ready else "not_ready",
        "components": components,
    }

    return JSONResponse(status_code=status_code, content=payload)
