from fastapi import Request
from redis import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.errors import AppError

settings = get_settings()
redis_client = Redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=2)


def enforce_rate_limit(request: Request, *, limit: int, window_seconds: int, scope: str) -> None:
    client = request.client.host if request.client else "unknown"
    key = f"rate:{scope}:{client}"
    try:
        pipeline = redis_client.pipeline()
        pipeline.incr(key)
        pipeline.ttl(key)
        count, ttl = pipeline.execute()
        if ttl == -1:
            redis_client.expire(key, window_seconds)
            ttl = window_seconds
    except RedisError as exc:
        raise AppError(
            503,
            "RATE_LIMIT_UNAVAILABLE",
            "Request protection is temporarily unavailable. Please retry shortly.",
        ) from exc
    if count > limit:
        raise AppError(
            429,
            "RATE_LIMIT_EXCEEDED",
            "Too many requests. Please retry after the current rate limit window.",
            headers={"Retry-After": str(max(ttl, 1))},
        )


def auth_rate_limit(request: Request) -> None:
    enforce_rate_limit(request, limit=10, window_seconds=60, scope="auth")


def password_reset_rate_limit(request: Request) -> None:
    enforce_rate_limit(request, limit=5, window_seconds=60, scope="password-reset")


def upload_rate_limit(request: Request) -> None:
    enforce_rate_limit(request, limit=20, window_seconds=60, scope="upload")


def generation_rate_limit(request: Request) -> None:
    enforce_rate_limit(request, limit=5, window_seconds=60, scope="generation")
