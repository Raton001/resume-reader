"""Upload ingestion, archive expansion, batch progress and cancellation."""

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import UploadBatch, UploadedFile
from app.models.enums import (
    ARCHIVE_TYPES,
    PENDING_STATUSES,
    BatchStatus,
    FileKind,
    FileStatus,
    FileType,
)
from app.schemas import BatchCounts
from app.services.archive import ArchiveError, extract_archive
from app.services.file_validation import SUPPORTED_EXTENSIONS, InvalidFile, detect_type, extension_of, safe_display_name
from app.services.logs import log_event
from app.services.malware import MalwareDetected, get_scanner
from app.services.storage import FileTooLarge, get_storage

log = logging.getLogger(__name__)
MB = 1024 * 1024


def now() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- ingestion
def ingest_files(db: Session, *, batch: UploadBatch, files: list[UploadFile]) -> tuple[list[UploadedFile], list[dict]]:
    """Validate and store uploaded files. Returns (accepted rows, rejected [{filename, reason}])."""
    storage = get_storage()
    scanner = get_scanner()
    accepted: list[UploadedFile] = []
    rejected: list[dict] = []

    for upload in files:
        name = safe_display_name(upload.filename or "")
        ext = extension_of(name)
        if ext not in SUPPORTED_EXTENSIONS:
            rejected.append({"filename": name, "reason": f"Unsupported file type '.{ext}'" if ext else "No file extension"})
            continue
        is_archive = ext in {t.value for t in ARCHIVE_TYPES}
        limit = (settings.MAX_UPLOAD_FILE_SIZE_MB if is_archive else settings.MAX_RESUME_FILE_SIZE_MB) * MB
        key = storage.new_key(batch.organization_id, "uploads", ext)
        try:
            size, sha = storage.save_stream(upload.file, key, max_bytes=limit)
        except FileTooLarge as exc:
            rejected.append({"filename": name, "reason": str(exc)})
            continue
        path = storage.path(key)
        try:
            ftype = detect_type(path, name)
            scanner.scan(path)
        except InvalidFile as exc:
            storage.delete(key)
            rejected.append({"filename": name, "reason": str(exc)})
            continue
        except MalwareDetected as exc:
            storage.delete(key)
            rejected.append({"filename": name, "reason": "Malware detected; file was discarded"})
            log_event(db, org_id=batch.organization_id, batch_id=batch.id, stage="security", level="error",
                      message=f"Malware detected in upload '{name}': {exc}")
            continue

        row = UploadedFile(
            id=uuid.uuid4(),
            organization_id=batch.organization_id,
            batch_id=batch.id,
            kind=FileKind.ARCHIVE if ftype in ARCHIVE_TYPES else FileKind.RESUME,
            original_filename=name,
            file_type=ftype.value,
            size_bytes=size,
            sha256=sha,
            storage_key=key,
            status=FileStatus.QUEUED,
            queued_at=now(),
        )
        db.add(row)
        accepted.append(row)

    if accepted and batch.status != BatchStatus.ACTIVE:
        batch.status = BatchStatus.ACTIVE
        batch.completed_at = None
    for r in rejected:
        log_event(db, org_id=batch.organization_id, batch_id=batch.id, stage="upload", level="warning",
                  message=f"Rejected '{r['filename']}': {r['reason']}")
    return accepted, rejected


# --------------------------------------------------------------------------- job claiming
def claim_file(db: Session, file_id: uuid.UUID) -> UploadedFile | None:
    """Atomically move a file to PROCESSING. Returns None if another worker owns it or it is done/cancelled.

    This is what prevents duplicate processing when a task is delivered twice.
    """
    stale_before = now().timestamp() - settings.STALE_PROCESSING_MINUTES * 60
    stmt = (
        update(UploadedFile)
        .where(
            UploadedFile.id == file_id,
            UploadedFile.deleted_at.is_(None),
            (UploadedFile.status.in_([FileStatus.UPLOADED, FileStatus.QUEUED]))
            | (
                (UploadedFile.status == FileStatus.PROCESSING)
                & (UploadedFile.processing_started_at < datetime.fromtimestamp(stale_before, UTC))
            ),
        )
        .values(
            status=FileStatus.PROCESSING,
            processing_started_at=now(),
            attempts=UploadedFile.attempts + 1,
            updated_at=now(),
        )
        .returning(UploadedFile.id)
    )
    claimed = db.execute(stmt).scalar_one_or_none()
    db.commit()
    if claimed is None:
        return None
    return db.get(UploadedFile, file_id, populate_existing=True)


def requeue_file(db: Session, file_id: uuid.UUID, reason: str) -> None:
    db.execute(
        update(UploadedFile)
        .where(UploadedFile.id == file_id, UploadedFile.status == FileStatus.PROCESSING)
        .values(status=FileStatus.QUEUED, error_message=f"Retrying after temporary error: {reason}"[:1000])
    )
    db.commit()


def fail_file(db: Session, file_id: uuid.UUID, message: str, stage: str = "processing") -> None:
    f = db.get(UploadedFile, file_id, populate_existing=True)
    if not f:
        return
    f.status = FileStatus.FAILED
    f.error_message = message[:2000]
    f.processed_at = now()
    log_event(db, org_id=f.organization_id, batch_id=f.batch_id, file_id=f.id, stage=stage, level="error", message=message)
    db.commit()
    finalize_batch_if_done(db, f.batch_id)


# --------------------------------------------------------------------------- archives
def expand_archive(db: Session, archive: UploadedFile) -> list[uuid.UUID]:
    """Extract resumes from a claimed archive row. Returns new resume file ids to process."""
    storage = get_storage()
    scanner = get_scanner()
    batch = db.get(UploadBatch, archive.batch_id)
    if batch is None or batch.status == BatchStatus.CANCELLED:
        archive.status = FileStatus.CANCELLED
        archive.processed_at = now()
        db.commit()
        return []

    new_ids: list[uuid.UUID] = []
    with storage.temp_dir() as tmp:
        try:
            report = extract_archive(storage.path(archive.storage_key), FileType(archive.file_type), tmp,
                                     label=archive.original_filename)
        except ArchiveError as exc:
            archive.status = FileStatus.FAILED
            archive.error_message = str(exc)
            archive.processed_at = now()
            log_event(db, org_id=archive.organization_id, batch_id=archive.batch_id, file_id=archive.id,
                      stage="archive", level="error", message=f"Archive '{archive.original_filename}' failed: {exc}")
            db.commit()
            finalize_batch_if_done(db, archive.batch_id)
            return []

        for entry in report.entries:
            try:
                scanner.scan(entry.path)
            except MalwareDetected as exc:
                report.ignored.append((entry.archive_path, "Malware detected; file was discarded"))
                log_event(db, org_id=archive.organization_id, batch_id=archive.batch_id, stage="security",
                          level="error", message=f"Malware detected in '{entry.archive_path}': {exc}")
                continue
            key = storage.new_key(archive.organization_id, "uploads", entry.file_type.value)
            with open(entry.path, "rb") as fh:
                size, sha = storage.save_stream(fh, key, max_bytes=settings.MAX_RESUME_FILE_SIZE_MB * MB + 1)
            entry.path.unlink(missing_ok=True)
            row = UploadedFile(
                id=uuid.uuid4(),
                organization_id=archive.organization_id,
                batch_id=archive.batch_id,
                parent_id=archive.id,
                kind=FileKind.RESUME,
                original_filename=entry.filename,
                archive_path=entry.archive_path,
                file_type=entry.file_type.value,
                size_bytes=size,
                sha256=sha,
                storage_key=key,
                status=FileStatus.QUEUED,
                queued_at=now(),
            )
            db.add(row)
            new_ids.append(row.id)

    for path, reason in report.ignored[:500]:
        log_event(db, org_id=archive.organization_id, batch_id=archive.batch_id, file_id=archive.id,
                  stage="archive", level="warning", message=f"Ignored '{path}': {reason}")
    if len(report.ignored) > 500:
        log_event(db, org_id=archive.organization_id, batch_id=archive.batch_id, file_id=archive.id,
                  stage="archive", level="warning", message=f"{len(report.ignored) - 500} more entries ignored")
    batch.ignored_files_count = (batch.ignored_files_count or 0) + len(report.ignored)
    archive.status = FileStatus.COMPLETED
    archive.processed_at = now()
    archive.error_message = None
    log_event(db, org_id=archive.organization_id, batch_id=archive.batch_id, file_id=archive.id, stage="archive",
              message=f"Extracted {len(new_ids)} resume(s) from '{archive.original_filename}', "
                      f"ignored {len(report.ignored)} entr{'y' if len(report.ignored) == 1 else 'ies'}")
    # Data minimisation: the individual resumes are preserved; the bulk archive copy is removed.
    storage.delete(archive.storage_key)
    archive.storage_key = None
    db.commit()
    finalize_batch_if_done(db, archive.batch_id)
    return new_ids


# --------------------------------------------------------------------------- progress
def batch_counts(db: Session, batch_ids: list[uuid.UUID]) -> dict[uuid.UUID, BatchCounts]:
    out = {bid: BatchCounts() for bid in batch_ids}
    if not batch_ids:
        return out
    rows = db.execute(
        select(UploadedFile.batch_id, UploadedFile.kind, UploadedFile.status, func.count())
        .where(UploadedFile.batch_id.in_(batch_ids), UploadedFile.deleted_at.is_(None))
        .group_by(UploadedFile.batch_id, UploadedFile.kind, UploadedFile.status)
    ).all()
    for bid, kind, status, n in rows:
        c = out[bid]
        if kind == FileKind.ARCHIVE:
            if status in PENDING_STATUSES:
                c.archives_pending += n
            continue
        c.total += n
        setattr(c, status, getattr(c, status) + n)
    for c in out.values():
        c.pending = c.uploaded + c.queued + c.processing
        done = c.total - c.pending
        c.progress = round(done / c.total * 100, 1) if c.total else (0.0 if c.archives_pending else 100.0)
    return out


def finalize_batch_if_done(db: Session, batch_id: uuid.UUID) -> None:
    pending = db.scalar(
        select(func.count()).select_from(UploadedFile).where(
            UploadedFile.batch_id == batch_id,
            UploadedFile.status.in_(list(PENDING_STATUSES)),
            UploadedFile.deleted_at.is_(None),
        )
    )
    if pending:
        return
    batch = db.get(UploadBatch, batch_id, populate_existing=True)
    if batch and batch.status == BatchStatus.ACTIVE:
        batch.status = BatchStatus.COMPLETED
        batch.completed_at = now()
        db.commit()


def cancel_batch(db: Session, batch: UploadBatch) -> list[str]:
    """Cancel all not-yet-started files. Files already processing finish normally. Returns task ids to revoke."""
    rows = db.execute(
        update(UploadedFile)
        .where(UploadedFile.batch_id == batch.id, UploadedFile.status.in_([FileStatus.UPLOADED, FileStatus.QUEUED]))
        .values(status=FileStatus.CANCELLED, processed_at=now(), error_message="Cancelled by user")
        .returning(UploadedFile.task_id)
    ).all()
    batch.status = BatchStatus.CANCELLED
    batch.completed_at = now()
    log_event(db, org_id=batch.organization_id, batch_id=batch.id, stage="upload", level="warning",
              message=f"Batch cancelled; {len(rows)} pending file(s) cancelled")
    db.commit()
    return [r[0] for r in rows if r[0]]


def file_path(f: UploadedFile) -> Path:
    return get_storage().path(f.storage_key)
