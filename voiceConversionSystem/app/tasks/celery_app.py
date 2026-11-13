from celery import Celery

from app.core.config import get_settings

settings = get_settings()
celery_app = Celery(
    "voiceforge",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.tasks.generation"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_routes={"app.tasks.generation.process_generation": {"queue": "audio"}},
    result_expires=3600,
)
