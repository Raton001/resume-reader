import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth
from app.core.db import get_db
from app.models import Candidate, ExportHistory, User
from app.models.enums import CandidateStatus, ExportScope
from app.schemas import CandidateFilters, ExportIn, ExportOut, Page
from app.services.audit import audit
from app.services.candidates import candidate_query
from app.services.excel import create_export
from app.services.storage import get_storage

router = APIRouter(prefix="/exports", tags=["exports"])
MAX_EXPORT_ROWS = 100_000
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _serialize(db: Session, exports: list[ExportHistory]) -> list[ExportOut]:
    ids = {e.created_by_id for e in exports if e.created_by_id}
    names = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(ids))).all()} if ids else {}
    out = []
    for e in exports:
        item = ExportOut.model_validate(e)
        item.created_by_name = names.get(e.created_by_id)
        item.available = e.storage_key is not None
        out.append(item)
    return out


@router.post("/excel", response_model=ExportOut, status_code=201)
def export_excel(body: ExportIn, request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    filters = body.filters or CandidateFilters()
    if body.scope == ExportScope.SELECTED:
        if not body.candidate_ids:
            raise HTTPException(status_code=422, detail="No candidates selected")
        q = candidate_query(auth.org_id, None).where(Candidate.id.in_(body.candidate_ids))
    elif body.scope == ExportScope.FILTERED:
        q = candidate_query(auth.org_id, filters)
    elif body.scope == ExportScope.COMPLETED:
        q = candidate_query(auth.org_id, CandidateFilters(status=CandidateStatus.COMPLETED))
    elif body.scope == ExportScope.NEEDS_REVIEW:
        q = candidate_query(auth.org_id, CandidateFilters(status=CandidateStatus.NEEDS_REVIEW))
    elif body.scope == ExportScope.BATCH:
        if not body.batch_id:
            raise HTTPException(status_code=422, detail="batch_id is required for batch exports")
        q = candidate_query(auth.org_id, CandidateFilters(batch_id=body.batch_id))
    else:
        q = candidate_query(auth.org_id, None)

    candidates = list(db.scalars(q.order_by(Candidate.created_at, Candidate.id).limit(MAX_EXPORT_ROWS + 1)).all())
    if len(candidates) > MAX_EXPORT_ROWS:
        raise HTTPException(status_code=413, detail=f"Exports are limited to {MAX_EXPORT_ROWS} rows; narrow the filters")
    if not candidates:
        raise HTTPException(status_code=422, detail="No candidates match this export")

    export = create_export(
        db, org_id=auth.org_id, user_id=auth.user.id, candidates=candidates, scope=body.scope,
        filters={**filters.model_dump(mode="json", exclude_none=True),
                 **({"batch_id": str(body.batch_id)} if body.batch_id else {}),
                 **({"selected": len(body.candidate_ids or [])} if body.scope == ExportScope.SELECTED else {})},
    )
    audit(db, action="export.create", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="export", entity_id=export.id, details={"scope": body.scope, "rows": len(candidates)})
    db.commit()
    return _serialize(db, [export])[0]


@router.get("", response_model=Page[ExportOut])
def list_exports(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
):
    q = select(ExportHistory).where(ExportHistory.organization_id == auth.org_id)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(ExportHistory.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return Page(items=_serialize(db, list(rows)), total=total, page=page, page_size=page_size)


@router.get("/{export_id}/download")
def download_export(export_id: uuid.UUID, request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    export = db.scalar(select(ExportHistory).where(
        ExportHistory.id == export_id, ExportHistory.organization_id == auth.org_id))
    if not export:
        raise HTTPException(status_code=404, detail="Export not found")
    if not export.storage_key or not get_storage().path(export.storage_key).exists():
        raise HTTPException(status_code=410, detail="Export file has expired; please generate a new export")
    audit(db, action="export.download", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="export", entity_id=export.id)
    db.commit()
    return FileResponse(
        get_storage().path(export.storage_key), media_type=XLSX, filename=export.filename,
        content_disposition_type="attachment", headers={"Cache-Control": "private, no-store"},
    )
