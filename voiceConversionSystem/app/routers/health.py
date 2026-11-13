import logging

from fastapi import APIRouter, HTTPException, Response
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.rate_limit import redis_client
from app.core.responses import success
from app.database.session import engine
from app.ml.engine import model_is_configured

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def liveness():
    return success({"status": "alive"})


@router.get("/ready")
def readiness(response: Response):
    checks: dict[str, str] = {}
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks["database"] = "ready"
    except SQLAlchemyError:
        logger.exception("Database readiness check failed")
        checks["database"] = "unavailable"
    try:
        redis_client.ping()
        checks["redis"] = "ready"
    except RedisError:
        logger.exception("Redis readiness check failed")
        checks["redis"] = "unavailable"
    checks["model"] = "configured" if model_is_configured() else "unavailable"
    ready = checks["database"] == "ready" and checks["redis"] == "ready"
    response.status_code = 200 if ready else 503
    return success(
        {
            "status": "ready" if ready else "not_ready",
            "checks": checks,
            "model_available": checks["model"] == "configured",
        }
    )
