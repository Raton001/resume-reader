from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth
from app.api.routes.uploads import serialize_batches
from app.core.db import get_db
from app.models import Candidate, DuplicateCandidate, UploadBatch, UploadedFile
from app.models.enums import CandidateStatus, DuplicateStatus, FileKind, FileStatus
from app.schemas import DashboardStats
from app.services.candidates import serialize_candidates

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/stats", response_model=DashboardStats)
def stats(days: int = Query(14, ge=1, le=90), auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    org = auth.org_id
    file_counts = dict(db.execute(
        select(UploadedFile.status, func.count())
        .where(UploadedFile.organization_id == org, UploadedFile.kind == FileKind.RESUME, UploadedFile.deleted_at.is_(None))
        .group_by(UploadedFile.status)
    ).all())
    total_resumes = sum(file_counts.values())
    processed = file_counts.get(FileStatus.COMPLETED, 0) + file_counts.get(FileStatus.NEEDS_REVIEW, 0)
    failed = file_counts.get(FileStatus.FAILED, 0)
    pending = sum(file_counts.get(s, 0) for s in (FileStatus.UPLOADED, FileStatus.QUEUED, FileStatus.PROCESSING))

    active = (Candidate.organization_id == org, Candidate.deleted_at.is_(None), Candidate.merged_into_id.is_(None))
    total_candidates = db.scalar(select(func.count()).select_from(Candidate).where(*active)) or 0
    needs_review = db.scalar(
        select(func.count()).select_from(Candidate).where(*active, Candidate.status == CandidateStatus.NEEDS_REVIEW)
    ) or 0
    active_ids = select(Candidate.id).where(*active)
    duplicate_candidates = db.scalar(
        select(func.count(func.distinct(DuplicateCandidate.candidate_id))).where(
            DuplicateCandidate.organization_id == org,
            DuplicateCandidate.status == DuplicateStatus.PENDING,
            DuplicateCandidate.candidate_id.in_(active_ids),
            DuplicateCandidate.duplicate_of_id.in_(active_ids),
        )
    ) or 0

    since = (datetime.now(UTC) - timedelta(days=days - 1)).date()
    day = cast(UploadedFile.processed_at, Date)
    rows = db.execute(
        select(day, UploadedFile.status, func.count())
        .where(UploadedFile.organization_id == org, UploadedFile.kind == FileKind.RESUME,
               UploadedFile.processed_at.is_not(None), day >= since)
        .group_by(day, UploadedFile.status)
    ).all()
    by_day = {since + timedelta(days=i): {"processed": 0, "failed": 0, "needs_review": 0} for i in range(days)}
    for d, status, n in rows:
        if d not in by_day:
            continue
        if status == FileStatus.FAILED:
            by_day[d]["failed"] += n
        elif status == FileStatus.NEEDS_REVIEW:
            by_day[d]["needs_review"] += n
            by_day[d]["processed"] += n
        elif status == FileStatus.COMPLETED:
            by_day[d]["processed"] += n
    activity = [{"date": d.isoformat(), **v} for d, v in sorted(by_day.items())]

    batches = db.scalars(
        select(UploadBatch).where(UploadBatch.organization_id == org, UploadBatch.deleted_at.is_(None))
        .order_by(UploadBatch.created_at.desc()).limit(5)
    ).all()
    recent = db.scalars(select(Candidate).where(*active).order_by(Candidate.created_at.desc()).limit(8)).all()
    finished = processed + failed
    return DashboardStats(
        total_resumes=total_resumes,
        processed=processed,
        failed=failed,
        pending=pending,
        total_candidates=total_candidates,
        duplicate_candidates=duplicate_candidates,
        needs_review=needs_review,
        success_rate=round(processed / finished * 100, 1) if finished else 0.0,
        activity=activity,
        recent_batches=serialize_batches(db, list(batches)),
        recent_candidates=serialize_candidates(db, list(recent)),
    )
