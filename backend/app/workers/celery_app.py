from celery import Celery
from celery.schedules import crontab

from app.core.config import settings

celery_app = Celery("resumeextractor", broker=settings.broker_url, backend=settings.result_backend,
                    include=["app.workers.tasks"])

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    result_expires=3600,
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,  # re-deliver if a worker dies mid-task (claiming makes this safe)
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    worker_concurrency=settings.WORKER_CONCURRENCY,
    task_time_limit=600,
    task_soft_time_limit=540,
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    task_eager_propagates=False,
    task_routes={
        "app.workers.tasks.expand_archive_task": {"queue": "archives"},
        "app.workers.tasks.process_resume_task": {"queue": "resumes"},
        "app.workers.tasks.send_campaign_task": {"queue": "emails"},
        "app.workers.tasks.*": {"queue": "maintenance"},
    },
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "cleanup-temp-files": {"task": "app.workers.tasks.cleanup_temp_task", "schedule": crontab(minute="*/15")},
        "requeue-stale": {"task": "app.workers.tasks.requeue_stale_task", "schedule": crontab(minute="*/5")},
        "apply-retention": {"task": "app.workers.tasks.retention_task", "schedule": crontab(hour=2, minute=0)},
    },
)
