import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth
from app.core.db import get_db
from app.models import Candidate, DuplicateCandidate
from app.models.enums import DuplicateStatus
from app.schemas import DuplicateOut, Page
from app.services.audit import audit
from app.services.candidates import serialize_candidates

router = APIRouter(prefix="/duplicates", tags=["duplicates"])


@router.get("", response_model=Page[DuplicateOut])
def list_duplicates(
    status: DuplicateStatus = DuplicateStatus.PENDING,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
):
    q = select(DuplicateCandidate).where(
        DuplicateCandidate.organization_id == auth.org_id, DuplicateCandidate.status == status
    )
    if status == DuplicateStatus.PENDING:
        # Hide pairs where either side has since been deleted / merged.
        active = select(Candidate.id).where(Candidate.deleted_at.is_(None), Candidate.merged_into_id.is_(None))
        q = q.where(DuplicateCandidate.candidate_id.in_(active), DuplicateCandidate.duplicate_of_id.in_(active))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(DuplicateCandidate.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    cand_ids = {r.candidate_id for r in rows} | {r.duplicate_of_id for r in rows}
    cands = {c.id: c for c in db.scalars(select(Candidate).where(Candidate.id.in_(cand_ids))).all()} if cand_ids else {}
    serialized = {c.id: c for c in serialize_candidates(db, list(cands.values()))}
    items = [
        DuplicateOut(id=r.id, status=r.status, match_reasons=r.match_reasons, created_at=r.created_at,
                     candidate=serialized[r.candidate_id], duplicate_of=serialized[r.duplicate_of_id])
        for r in rows if r.candidate_id in serialized and r.duplicate_of_id in serialized
    ]
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.post("/{duplicate_id}/dismiss", response_model=DuplicateOut)
def keep_separate(duplicate_id: uuid.UUID, request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    """Mark a possible duplicate as 'not a duplicate' — both records are kept."""
    dup = db.scalar(select(DuplicateCandidate).where(
        DuplicateCandidate.id == duplicate_id, DuplicateCandidate.organization_id == auth.org_id))
    if not dup:
        raise HTTPException(status_code=404, detail="Duplicate record not found")
    if dup.status != DuplicateStatus.PENDING:
        raise HTTPException(status_code=409, detail="Duplicate was already resolved")
    dup.status = DuplicateStatus.DISMISSED
    dup.resolved_by_id = auth.user.id
    dup.resolved_at = datetime.now(UTC)
    audit(db, action="duplicate.keep_separate", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="duplicate", entity_id=dup.id)
    db.commit()
    c = serialize_candidates(db, [db.get(Candidate, dup.candidate_id), db.get(Candidate, dup.duplicate_of_id)])
    return DuplicateOut(id=dup.id, status=dup.status, match_reasons=dup.match_reasons, created_at=dup.created_at,
                        candidate=c[0], duplicate_of=c[1])
