import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth, require_admin
from app.core.config import settings
from app.core.db import get_db
from app.core.rate_limit import limiter
from app.models import Candidate, CandidateSourceFile, ExtractionLog, UploadBatch, UploadedFile, User
from app.models.enums import ARCHIVE_TYPES, FileKind, FileStatus
from app.schemas import BatchOut, LogOut, Message, Page, UploadedFileOut, UploadResult
from app.services.audit import audit
from app.services.file_validation import extension_of
from app.services.uploads import batch_counts, cancel_batch, ingest_files
from app.workers.tasks import dispatch_archive, dispatch_resumes, revoke

router = APIRouter(prefix="/uploads", tags=["uploads"])


def _get_batch(db: Session, auth: AuthContext, batch_id: uuid.UUID) -> UploadBatch:
    batch = db.scalar(
        select(UploadBatch).where(
            UploadBatch.id == batch_id, UploadBatch.organization_id == auth.org_id, UploadBatch.deleted_at.is_(None)
        )
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Upload batch not found")
    return batch


def serialize_batches(db: Session, batches: list[UploadBatch]) -> list[BatchOut]:
    ids = [b.id for b in batches]
    counts = batch_counts(db, ids)
    archives: dict[uuid.UUID, list[str]] = {}
    if ids:
        for bid, name in db.execute(
            select(UploadedFile.batch_id, UploadedFile.original_filename).where(
                UploadedFile.batch_id.in_(ids), UploadedFile.kind == FileKind.ARCHIVE, UploadedFile.parent_id.is_(None)
            )
        ).all():
            archives.setdefault(bid, []).append(name)
    users = {}
    creator_ids = {b.created_by_id for b in batches if b.created_by_id}
    if creator_ids:
        users = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(creator_ids))).all()}
    out = []
    for b in batches:
        item = BatchOut.model_validate(b)
        item.counts = counts[b.id]
        item.archive_filenames = archives.get(b.id, [])
        item.created_by_name = users.get(b.created_by_id)
        out.append(item)
    return out


def _do_upload(
    request: Request,
    db: Session,
    auth: AuthContext,
    files: list[UploadFile],
    batch_id: uuid.UUID | None,
    batch_name: str | None,
    consent: bool,
    archives_only: bool = False,
) -> UploadResult:
    allowed, retry = limiter.hit(f"upload:{auth.user.id}", settings.RATE_LIMIT_UPLOAD_PER_MINUTE)
    if not allowed:
        raise HTTPException(status_code=429, detail="Too many uploads", headers={"Retry-After": str(retry)})
    if not files:
        raise HTTPException(status_code=422, detail="No files provided")
    if len(files) > settings.MAX_FILES_PER_REQUEST:
        raise HTTPException(status_code=413, detail=f"At most {settings.MAX_FILES_PER_REQUEST} files per request")
    if archives_only:
        bad = [f.filename for f in files if extension_of(f.filename or "") not in {t.value for t in ARCHIVE_TYPES}]
        if bad:
            raise HTTPException(status_code=422, detail="Only .zip and .rar files are accepted on this endpoint")

    if batch_id:
        batch = _get_batch(db, auth, batch_id)
        if batch.status == "cancelled":
            raise HTTPException(status_code=409, detail="Batch was cancelled")
    else:
        if not consent:
            raise HTTPException(
                status_code=422,
                detail="Please confirm you are authorised to process the personal data in these resumes",
            )
        default_name = files[0].filename if len(files) == 1 else f"Upload {datetime.now(UTC):%Y-%m-%d %H:%M}"
        batch = UploadBatch(
            id=uuid.uuid4(),
            organization_id=auth.org_id,
            created_by_id=auth.user.id,
            name=(batch_name or default_name or "Upload")[:200],
            consent_confirmed=True,
        )
        db.add(batch)
        db.flush()

    accepted, rejected = ingest_files(db, batch=batch, files=files)
    audit(db, action="upload.create", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="upload_batch", entity_id=batch.id,
          details={"accepted": len(accepted), "rejected": len(rejected)})
    db.commit()

    for f in accepted:
        if f.kind == FileKind.ARCHIVE:
            dispatch_archive(f.id)
    dispatch_resumes([f.id for f in accepted if f.kind == FileKind.RESUME])

    db.expire_all()
    batch = db.get(UploadBatch, batch.id)
    return UploadResult(
        batch=serialize_batches(db, [batch])[0],
        accepted=[UploadedFileOut.model_validate(db.get(UploadedFile, f.id)) for f in accepted],
        rejected=rejected,
    )


@router.post("", response_model=UploadResult, status_code=201)
def upload_files(
    request: Request,
    files: list[UploadFile] = File(..., description="Resumes (PDF/DOC/DOCX/TXT) and/or archives (ZIP/RAR)"),
    batch_id: uuid.UUID | None = Form(None, description="Append to an existing batch (chunked uploads)"),
    batch_name: str | None = Form(None, max_length=200),
    consent: bool = Form(False, description="Uploader confirms lawful basis / consent for processing"),
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> UploadResult:
    return _do_upload(request, db, auth, files, batch_id, batch_name, consent)


@router.post("/archive", response_model=UploadResult, status_code=201)
def upload_archive(
    request: Request,
    file: UploadFile = File(...),
    batch_id: uuid.UUID | None = Form(None),
    batch_name: str | None = Form(None, max_length=200),
    consent: bool = Form(False),
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> UploadResult:
    return _do_upload(request, db, auth, [file], batch_id, batch_name, consent, archives_only=True)


@router.get("", response_model=Page[BatchOut])
def list_batches(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    q: str | None = Query(None, max_length=200),
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
):
    base = select(UploadBatch).where(UploadBatch.organization_id == auth.org_id, UploadBatch.deleted_at.is_(None))
    if q:
        base = base.where(UploadBatch.name.ilike(f"%{q.replace('%', '').replace('_', '')}%"))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    batches = db.scalars(base.order_by(UploadBatch.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return Page(items=serialize_batches(db, list(batches)), total=total, page=page, page_size=page_size)


@router.get("/{batch_id}", response_model=BatchOut)
def get_batch(batch_id: uuid.UUID, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    return serialize_batches(db, [_get_batch(db, auth, batch_id)])[0]


@router.get("/{batch_id}/status", response_model=BatchOut)
def batch_status(batch_id: uuid.UUID, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """Lightweight progress endpoint, polled by the UI while a batch is processing."""
    return serialize_batches(db, [_get_batch(db, auth, batch_id)])[0]


@router.get("/{batch_id}/files", response_model=Page[UploadedFileOut])
def batch_files(
    batch_id: uuid.UUID,
    status: FileStatus | None = None,
    kind: FileKind | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500),
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
):
    _get_batch(db, auth, batch_id)
    q = select(UploadedFile).where(UploadedFile.batch_id == batch_id, UploadedFile.deleted_at.is_(None))
    if status:
        q = q.where(UploadedFile.status == status)
    if kind:
        q = q.where(UploadedFile.kind == kind)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(UploadedFile.created_at, UploadedFile.original_filename)
                      .offset((page - 1) * page_size).limit(page_size)).all()
    links = {}
    if rows:
        links = dict(db.execute(
            select(CandidateSourceFile.uploaded_file_id, CandidateSourceFile.candidate_id)
            .join(Candidate, Candidate.id == CandidateSourceFile.candidate_id)
            .where(CandidateSourceFile.uploaded_file_id.in_([r.id for r in rows]), Candidate.deleted_at.is_(None))
        ).all())
    items = []
    for r in rows:
        item = UploadedFileOut.model_validate(r)
        item.candidate_id = links.get(r.id)
        items.append(item)
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.get("/{batch_id}/logs", response_model=Page[LogOut])
def batch_logs(
    batch_id: uuid.UUID,
    level: str | None = Query(None, pattern="^(info|warning|error)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=500),
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
):
    _get_batch(db, auth, batch_id)
    q = select(ExtractionLog).where(ExtractionLog.batch_id == batch_id, ExtractionLog.organization_id == auth.org_id)
    if level:
        q = q.where(ExtractionLog.level == level)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(ExtractionLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return Page(items=[LogOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("/{batch_id}/cancel", response_model=BatchOut)
def cancel(batch_id: uuid.UUID, request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    batch = _get_batch(db, auth, batch_id)
    if batch.status != "active":
        raise HTTPException(status_code=409, detail="Batch is not processing")
    task_ids = cancel_batch(db, batch)
    revoke(task_ids)
    audit(db, action="upload.cancel", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="upload_batch", entity_id=batch.id)
    db.commit()
    return serialize_batches(db, [batch])[0]


@router.post("/files/{file_id}/retry", response_model=UploadedFileOut)
def retry_file(file_id: uuid.UUID, request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    f = db.scalar(select(UploadedFile).where(UploadedFile.id == file_id, UploadedFile.organization_id == auth.org_id,
                                             UploadedFile.deleted_at.is_(None)))
    if not f:
        raise HTTPException(status_code=404, detail="File not found")
    if f.status not in (FileStatus.FAILED, FileStatus.CANCELLED) or not f.storage_key:
        raise HTTPException(status_code=409, detail="Only failed or cancelled files with stored content can be retried")
    f.status, f.error_message, f.queued_at = FileStatus.QUEUED, None, datetime.now(UTC)
    batch = db.get(UploadBatch, f.batch_id)
    if batch:
        batch.status, batch.completed_at = "active", None
    audit(db, action="upload.retry_file", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="uploaded_file", entity_id=f.id)
    db.commit()
    (dispatch_archive(f.id) if f.kind == FileKind.ARCHIVE else dispatch_resumes([f.id]))
    db.refresh(f)
    return UploadedFileOut.model_validate(f)


@router.delete("/{batch_id}", response_model=Message)
def delete_batch(batch_id: uuid.UUID, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    """Soft-delete a batch with its files and candidates (permanently purged after the grace period)."""
    batch = _get_batch(db, auth, batch_id)
    now = datetime.now(UTC)
    db.execute(update(UploadedFile).where(UploadedFile.batch_id == batch.id, UploadedFile.status.in_(
        [FileStatus.UPLOADED, FileStatus.QUEUED])).values(status=FileStatus.CANCELLED))
    db.execute(update(Candidate).where(Candidate.batch_id == batch.id, Candidate.deleted_at.is_(None)).values(deleted_at=now))
    db.execute(update(UploadedFile).where(UploadedFile.batch_id == batch.id).values(deleted_at=now))
    batch.deleted_at = now
    audit(db, action="upload.delete_batch", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="upload_batch", entity_id=batch.id)
    db.commit()
    return Message(detail="Batch deleted")
