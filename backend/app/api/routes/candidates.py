import uuid
from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth, require_admin
from app.core.db import get_db
from app.models import Candidate, CandidateSourceFile, DuplicateCandidate, UploadedFile
from app.models.enums import CandidateStatus, DuplicateStatus, FileStatus
from app.schemas import (
    BulkIdsIn,
    CandidateDetailOut,
    CandidateFilters,
    CandidateOut,
    CandidateUpdateIn,
    DetectDuplicatesOut,
    MergeIn,
    Message,
    Page,
    SourceFileOut,
)
from app.services.audit import audit
from app.services.candidates import (
    apply_candidate_update,
    apply_sort,
    candidate_query,
    count,
    get_candidate_or_404,
    serialize_candidates,
)
from app.services.duplicates import MergeError, detect_all, detect_for_candidate, merge_candidates
from app.services.storage import get_storage

router = APIRouter(prefix="/candidates", tags=["candidates"])

MIME = {
    "pdf": "application/pdf",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain; charset=utf-8",
}


def filters_dep(
    q: str | None = Query(None, max_length=200, description="Global search: name, email, phone, location"),
    name: str | None = Query(None, max_length=200),
    email: str | None = Query(None, max_length=320),
    phone: str | None = Query(None, max_length=50),
    status: CandidateStatus | None = None,
    batch_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    duplicates_only: bool = False,
) -> CandidateFilters:
    return CandidateFilters(q=q, name=name, email=email, phone=phone, status=status, batch_id=batch_id,
                            date_from=date_from, date_to=date_to, duplicates_only=duplicates_only)


@router.get("", response_model=Page[CandidateOut])
def list_candidates(
    filters: CandidateFilters = Depends(filters_dep),
    sort: Literal["full_name", "email", "phone", "location", "extraction_confidence", "status", "created_at",
                  "country_code"] = "created_at",
    order: Literal["asc", "desc"] = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
):
    q = candidate_query(auth.org_id, filters)
    total = count(db, q)
    rows = db.scalars(apply_sort(q, sort, order).offset((page - 1) * page_size).limit(page_size)).all()
    return Page(items=serialize_candidates(db, list(rows)), total=total, page=page, page_size=page_size)


@router.post("/ids", response_model=list[uuid.UUID])
def matching_ids(
    filters: CandidateFilters,
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
):
    """IDs of all candidates matching filters (for 'select all N matching' in the UI)."""
    q = candidate_query(auth.org_id, filters).with_only_columns(Candidate.id).limit(100_000)
    return list(db.scalars(q).all())


@router.get("/{candidate_id}", response_model=CandidateDetailOut)
def get_candidate(candidate_id: uuid.UUID, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    cand = get_candidate_or_404(db, auth.org_id, candidate_id)
    base = serialize_candidates(db, [cand])[0]
    sources = db.execute(
        select(CandidateSourceFile, UploadedFile)
        .join(UploadedFile, UploadedFile.id == CandidateSourceFile.uploaded_file_id)
        .where(CandidateSourceFile.candidate_id == cand.id)
        .order_by(CandidateSourceFile.is_primary.desc(), CandidateSourceFile.created_at)
    ).all()
    return CandidateDetailOut(
        **base.model_dump(),
        sources=[
            SourceFileOut(id=f.id, original_filename=f.original_filename, archive_path=f.archive_path,
                          file_type=f.file_type, is_primary=link.is_primary, created_at=f.created_at)
            for link, f in sources
        ],
    )


@router.get("/{candidate_id}/text")
def get_candidate_text(candidate_id: uuid.UUID, request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    cand = get_candidate_or_404(db, auth.org_id, candidate_id)
    f = db.get(UploadedFile, cand.primary_file_id) if cand.primary_file_id else None
    audit(db, action="candidate.view_text", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="candidate", entity_id=cand.id)
    db.commit()
    return {"text": f.extracted_text if f else None}


@router.get("/{candidate_id}/resume")
def download_resume(
    candidate_id: uuid.UUID,
    request: Request,
    file_id: uuid.UUID | None = None,
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
):
    cand = get_candidate_or_404(db, auth.org_id, candidate_id)
    target = file_id or cand.primary_file_id
    link = db.scalar(select(CandidateSourceFile).where(
        CandidateSourceFile.candidate_id == cand.id, CandidateSourceFile.uploaded_file_id == target))
    f = db.get(UploadedFile, target) if link else None
    if not f or f.organization_id != auth.org_id or not f.storage_key:
        raise HTTPException(status_code=404, detail="Resume file not available")
    path = get_storage().path(f.storage_key)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Resume file not available")
    audit(db, action="candidate.download_resume", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="uploaded_file", entity_id=f.id)
    db.commit()
    return FileResponse(
        path,
        media_type=MIME.get(f.file_type, "application/octet-stream"),
        filename=f.original_filename,
        content_disposition_type="attachment",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.put("/{candidate_id}", response_model=CandidateOut)
def update_candidate(
    candidate_id: uuid.UUID,
    body: CandidateUpdateIn,
    request: Request,
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
):
    cand = get_candidate_or_404(db, auth.org_id, candidate_id)
    changes = body.model_dump(exclude_unset=True)
    apply_candidate_update(db, cand, changes, user_id=auth.user.id)
    if cand.status == CandidateStatus.COMPLETED and cand.primary_file_id:
        db.execute(update(UploadedFile).where(UploadedFile.id == cand.primary_file_id,
                                              UploadedFile.status == FileStatus.NEEDS_REVIEW)
                   .values(status=FileStatus.COMPLETED))
    db.flush()
    detect_for_candidate(db, cand)
    audit(db, action="candidate.update", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="candidate", entity_id=cand.id, details={"fields": sorted(changes.keys())})
    db.commit()
    return serialize_candidates(db, [cand])[0]


def _soft_delete(db: Session, org_id: uuid.UUID, ids: list[uuid.UUID]) -> int:
    now = datetime.now(UTC)
    res = db.execute(
        update(Candidate)
        .where(Candidate.id.in_(ids), Candidate.organization_id == org_id, Candidate.deleted_at.is_(None))
        .values(deleted_at=now)
        .returning(Candidate.id)
    ).all()
    deleted = [r[0] for r in res]
    if deleted:
        db.execute(
            update(DuplicateCandidate)
            .where(DuplicateCandidate.status == DuplicateStatus.PENDING,
                   or_(DuplicateCandidate.candidate_id.in_(deleted), DuplicateCandidate.duplicate_of_id.in_(deleted)))
            .values(status=DuplicateStatus.DISMISSED, resolved_at=now)
        )
    return len(deleted)


@router.delete("/{candidate_id}", response_model=Message)
def delete_candidate(candidate_id: uuid.UUID, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    get_candidate_or_404(db, auth.org_id, candidate_id)
    _soft_delete(db, auth.org_id, [candidate_id])
    audit(db, action="candidate.delete", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="candidate", entity_id=candidate_id)
    db.commit()
    return Message(detail="Candidate deleted")


@router.post("/bulk-delete", response_model=Message)
def bulk_delete(body: BulkIdsIn, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    n = _soft_delete(db, auth.org_id, body.ids)
    audit(db, action="candidate.bulk_delete", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          details={"count": n})
    db.commit()
    return Message(detail=f"{n} candidate(s) deleted")


@router.post("/detect-duplicates", response_model=DetectDuplicatesOut)
def detect_duplicates(request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    n = detect_all(db, auth.org_id)
    audit(db, action="candidate.detect_duplicates", request=request, user_id=auth.user.id,
          organization_id=auth.org_id, details={"new_pairs": n})
    db.commit()
    return DetectDuplicatesOut(new_pairs=n)


@router.post("/merge", response_model=CandidateOut)
def merge(body: MergeIn, request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    try:
        primary = merge_candidates(
            db, org_id=auth.org_id, primary_id=body.primary_id, secondary_ids=body.secondary_ids,
            user_id=auth.user.id,
            overrides={"full_name": body.full_name, "email": body.email, "phone": body.phone, "location": body.location},
        )
    except MergeError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    audit(db, action="candidate.merge", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="candidate", entity_id=primary.id,
          details={"merged": [str(i) for i in body.secondary_ids]})
    db.commit()
    return serialize_candidates(db, [primary])[0]
