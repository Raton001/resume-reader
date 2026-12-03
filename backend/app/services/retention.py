"""Data retention: purge personal data that has outlived the organization's retention policy,
permanently remove soft-deleted records after a grace period, and expire export files."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    Candidate,
    CandidateSourceFile,
    ExportHistory,
    Organization,
    UploadBatch,
    UploadedFile,
)
from app.models.enums import PENDING_STATUSES
from app.services.audit import audit
from app.services.storage import get_storage

log = logging.getLogger(__name__)
SOFT_DELETE_GRACE_DAYS = 30


def _purge_files(db: Session, files: list[UploadedFile]) -> int:
    storage = get_storage()
    for f in files:
        storage.delete(f.storage_key)
        db.delete(f)
    return len(files)


def purge_candidates(db: Session, cands: list[Candidate]) -> tuple[int, int]:
    """Hard-delete candidates and any resume files no longer referenced by another active candidate."""
    storage = get_storage()
    files_removed = 0
    for c in cands:
        file_ids = db.scalars(
            select(CandidateSourceFile.uploaded_file_id).where(CandidateSourceFile.candidate_id == c.id)
        ).all()
        db.delete(c)
        db.flush()
        for fid in file_ids:
            still_used = db.scalar(select(CandidateSourceFile.id).where(CandidateSourceFile.uploaded_file_id == fid))
            if not still_used:
                f = db.get(UploadedFile, fid)
                if f:
                    storage.delete(f.storage_key)
                    db.delete(f)
                    files_removed += 1
    return len(cands), files_removed


def apply_retention(db: Session) -> dict:
    now = datetime.now(UTC)
    stats = {"candidates": 0, "files": 0, "batches": 0, "exports": 0}

    # 1) Organization retention policy (age since upload)
    for org in db.scalars(select(Organization).where(Organization.retention_days.is_not(None))).all():
        cutoff = now - timedelta(days=org.retention_days)
        cands = db.scalars(select(Candidate).where(Candidate.organization_id == org.id, Candidate.created_at < cutoff)).all()
        n, nf = purge_candidates(db, list(cands))
        stats["candidates"] += n
        stats["files"] += nf
        old_files = db.scalars(
            select(UploadedFile).where(
                UploadedFile.organization_id == org.id,
                UploadedFile.created_at < cutoff,
                UploadedFile.status.not_in(list(PENDING_STATUSES)),
            )
        ).all()
        stats["files"] += _purge_files(db, [f for f in old_files if db.get(UploadedFile, f.id) is not None])
        db.flush()
        old_batches = db.scalars(
            select(UploadBatch).where(UploadBatch.organization_id == org.id, UploadBatch.created_at < cutoff)
        ).all()
        for b in old_batches:
            if not db.scalar(select(UploadedFile.id).where(UploadedFile.batch_id == b.id)):
                db.delete(b)
                stats["batches"] += 1
        if n:
            audit(db, action="retention.purge", organization_id=org.id,
                  details={"candidates": n, "retention_days": org.retention_days})

    # 2) Soft-deleted candidates past the grace period
    grace = now - timedelta(days=SOFT_DELETE_GRACE_DAYS)
    cands = db.scalars(select(Candidate).where(Candidate.deleted_at.is_not(None), Candidate.deleted_at < grace)).all()
    n, nf = purge_candidates(db, list(cands))
    stats["candidates"] += n
    stats["files"] += nf

    # 3) Expired export files
    storage = get_storage()
    for e in db.scalars(select(ExportHistory).where(ExportHistory.expires_at < now, ExportHistory.storage_key.is_not(None))).all():
        storage.delete(e.storage_key)
        e.storage_key = None
        stats["exports"] += 1

    db.commit()
    log.info("Retention run complete: %s", stats)
    return stats


def purge_stale_uploads(db: Session) -> None:
    """Remove failed files' stored content after the grace period (they hold personal data but no candidate)."""
    grace = datetime.now(UTC) - timedelta(days=SOFT_DELETE_GRACE_DAYS)
    db.execute(delete(UploadedFile).where(UploadedFile.deleted_at.is_not(None), UploadedFile.deleted_at < grace))
    db.commit()
