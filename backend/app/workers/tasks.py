"""Celery tasks. Business logic lives in app.services; tasks add retry / error handling."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

import redis
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError, OperationalError

from app.core.config import settings
from app.core.db import session_scope
from app.models import EmailCampaign, UploadedFile
from app.models.enums import CampaignStatus, FileKind, FileStatus
from app.services.ai import AITransientError
from app.services.campaigns import send_campaign_batch
from app.services.malware import ScannerUnavailable
from app.services.processing import process_resume_file
from app.services.retention import apply_retention
from app.services.storage import get_storage
from app.services.uploads import claim_file, expand_archive, fail_file, requeue_file
from app.workers.celery_app import celery_app

log = logging.getLogger(__name__)
TRANSIENT_ERRORS = (OperationalError, AITransientError, ScannerUnavailable, redis.RedisError, ConnectionError, TimeoutError)


def _backoff(retries: int) -> int:
    return min(10 * (2 ** retries), 300)


@celery_app.task(bind=True, name="app.workers.tasks.process_resume_task", max_retries=settings.TASK_MAX_RETRIES)
def process_resume_task(self, file_id: str) -> str:
    fid = uuid.UUID(file_id)
    try:
        with session_scope() as db:
            return process_resume_file(db, fid)
    except TRANSIENT_ERRORS as exc:
        log.warning("Transient error processing %s (attempt %s): %s", file_id, self.request.retries + 1, exc)
        with session_scope() as db:
            if self.request.retries >= self.max_retries:
                fail_file(db, fid, f"Processing failed after {self.max_retries + 1} attempts: {exc}")
                return FileStatus.FAILED
            requeue_file(db, fid, str(exc))
        raise self.retry(exc=exc, countdown=_backoff(self.request.retries))
    except DBAPIError as exc:
        log.exception("Database error processing %s", file_id)
        with session_scope() as db:
            fail_file(db, fid, f"Database error: {exc.__class__.__name__}")
        return FileStatus.FAILED
    except Exception as exc:  # unexpected bug: record it, never leave the file stuck in PROCESSING
        log.exception("Unexpected error processing %s", file_id)
        with session_scope() as db:
            fail_file(db, fid, f"Unexpected processing error: {exc.__class__.__name__}: {exc}"[:500])
        return FileStatus.FAILED


@celery_app.task(bind=True, name="app.workers.tasks.expand_archive_task", max_retries=settings.TASK_MAX_RETRIES)
def expand_archive_task(self, file_id: str) -> int:
    fid = uuid.UUID(file_id)
    try:
        with session_scope() as db:
            archive = claim_file(db, fid)
            if archive is None:
                return 0
            new_ids = expand_archive(db, archive)
    except TRANSIENT_ERRORS as exc:
        with session_scope() as db:
            if self.request.retries >= self.max_retries:
                fail_file(db, fid, f"Archive extraction failed: {exc}", stage="archive")
                return 0
            requeue_file(db, fid, str(exc))
        raise self.retry(exc=exc, countdown=_backoff(self.request.retries))
    except Exception as exc:
        log.exception("Unexpected error expanding archive %s", file_id)
        with session_scope() as db:
            fail_file(db, fid, f"Unexpected archive error: {exc.__class__.__name__}: {exc}"[:500], stage="archive")
        return 0
    dispatch_resumes(new_ids)
    return len(new_ids)


@celery_app.task(bind=True, name="app.workers.tasks.send_campaign_task", max_retries=settings.TASK_MAX_RETRIES)
def send_campaign_task(self, campaign_id: str) -> bool:
    """Send one batch of a campaign, then chain the next batch (keeps each task under the time limit)."""
    try:
        more = send_campaign_batch(uuid.UUID(campaign_id))
    except (OperationalError, ConnectionError, TimeoutError) as exc:
        log.warning("Transient error sending campaign %s: %s", campaign_id, exc)
        raise self.retry(exc=exc, countdown=_backoff(self.request.retries))
    if more:
        dispatch_campaign(uuid.UUID(campaign_id))
    return more


@celery_app.task(name="app.workers.tasks.cleanup_temp_task")
def cleanup_temp_task() -> int:
    return get_storage().cleanup_temp(settings.TEMP_FILE_MAX_AGE_MINUTES)


@celery_app.task(name="app.workers.tasks.retention_task")
def retention_task() -> dict:
    with session_scope() as db:
        return apply_retention(db)


@celery_app.task(name="app.workers.tasks.requeue_stale_task")
def requeue_stale_task() -> int:
    """Re-dispatch files stuck in QUEUED/PROCESSING (e.g. broker restart or worker crash)."""
    cutoff = datetime.now(UTC) - timedelta(minutes=settings.STALE_PROCESSING_MINUTES)
    stale = (UploadedFile.status == FileStatus.PROCESSING) & (UploadedFile.processing_started_at < cutoff)
    # QUEUED files are only considered lost when the broker queues are empty; otherwise they are just
    # waiting behind a large backlog and re-dispatching would only bloat the queue.
    if _broker_queues_empty():
        stale = stale | ((UploadedFile.status == FileStatus.QUEUED) & (UploadedFile.queued_at < cutoff))
    with session_scope() as db:
        rows = db.execute(
            select(UploadedFile.id, UploadedFile.kind).where(UploadedFile.deleted_at.is_(None), stale).limit(1000)
        ).all()
        # Exhausted files are failed rather than retried forever.
        db.execute(
            update(UploadedFile)
            .where(UploadedFile.id.in_([r[0] for r in rows]), UploadedFile.attempts > settings.TASK_MAX_RETRIES + 1)
            .values(status=FileStatus.FAILED, error_message="Processing repeatedly timed out")
        )
    for fid, kind in rows:
        if kind == FileKind.ARCHIVE:
            dispatch_archive(fid)
        else:
            dispatch_resumes([fid])
    # Campaigns still marked as sending but idle (task lost on a broker restart): continue them.
    with session_scope() as db:
        idle = db.scalars(select(EmailCampaign.id).where(
            EmailCampaign.status == CampaignStatus.SENDING, EmailCampaign.deleted_at.is_(None),
            func.coalesce(EmailCampaign.last_activity_at, EmailCampaign.started_at) < cutoff,
        )).all()
    for cid in idle:
        dispatch_campaign(cid)
    return len(rows) + len(idle)


def _broker_queues_empty() -> bool:
    try:
        client = redis.Redis.from_url(settings.broker_url, socket_timeout=2)
        return all(client.llen(q) == 0 for q in ("resumes", "archives"))
    except redis.RedisError:
        return False


# --------------------------------------------------------------------------- dispatch helpers
def dispatch_resumes(file_ids: list[uuid.UUID]) -> None:
    for fid in file_ids:
        res = process_resume_task.apply_async(args=[str(fid)])
        _store_task_id(fid, res.id)


def dispatch_archive(file_id: uuid.UUID) -> None:
    res = expand_archive_task.apply_async(args=[str(file_id)])
    _store_task_id(file_id, res.id)


def dispatch_campaign(campaign_id: uuid.UUID) -> None:
    send_campaign_task.apply_async(args=[str(campaign_id)])


def _store_task_id(fid: uuid.UUID, task_id: str) -> None:
    if settings.CELERY_TASK_ALWAYS_EAGER:
        return
    with session_scope() as db:
        db.execute(
            update(UploadedFile)
            .where(UploadedFile.id == fid, UploadedFile.status == FileStatus.QUEUED)
            .values(task_id=task_id, queued_at=datetime.now(UTC))
        )


def revoke(task_ids: list[str]) -> None:
    if settings.CELERY_TASK_ALWAYS_EAGER or not task_ids:
        return
    try:
        celery_app.control.revoke(task_ids)
    except Exception:  # revocation is best-effort; cancelled status already prevents processing
        log.warning("Could not revoke tasks", exc_info=True)
