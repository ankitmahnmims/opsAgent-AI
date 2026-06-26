import structlog
import redis.asyncio as aioredis
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.database.session import AsyncSessionLocal
from app.schemas.common import BaseResponse

router = APIRouter()
logger = structlog.get_logger()


@router.get("/health", response_model=BaseResponse)
async def health():
    return BaseResponse(message=f"{settings.APP_NAME} is running")


@router.get("/health/ready")
async def readiness():
    checks: dict[str, str] = {}

    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as e:
        logger.warning("readiness_db_check_failed", error=str(e))
        checks["database"] = "error"

    try:
        r = aioredis.from_url(settings.REDIS_URL, socket_connect_timeout=2)
        await r.ping()
        await r.aclose()
        checks["redis"] = "ok"
    except Exception as e:
        logger.warning("readiness_redis_check_failed", error=str(e))
        checks["redis"] = "error"

    all_ok = all(v == "ok" for v in checks.values())
    return JSONResponse(
        status_code=200 if all_ok else 503,
        content={"status": "ready" if all_ok else "degraded", "checks": checks},
    )
