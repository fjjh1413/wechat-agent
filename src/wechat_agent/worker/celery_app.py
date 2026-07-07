from celery import Celery

from wechat_agent.config import Settings, get_settings


def create_celery_app(settings: Settings | None = None) -> Celery:
    settings = settings or get_settings()
    broker_url = settings.celery_broker_url or settings.redis_url
    result_backend = settings.celery_result_backend or settings.redis_url
    app = Celery(
        "wechat_agent",
        broker=broker_url,
        backend=result_backend,
        include=["wechat_agent.worker.tasks"],
    )
    app.conf.update(
        accept_content=["json"],
        enable_utc=True,
        result_serializer="json",
        task_always_eager=settings.celery_task_always_eager,
        task_default_queue=settings.celery_task_default_queue,
        task_eager_propagates=settings.celery_task_eager_propagates,
        task_serializer="json",
        task_store_eager_result=settings.celery_task_store_eager_result,
        task_track_started=True,
        timezone="UTC",
    )
    return app


celery_app = create_celery_app()
