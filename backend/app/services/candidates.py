"""Candidate creation from parsed resumes, editing, and the shared filtered query used by list + export."""

import uuid
from datetime import UTC, datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import Select, exists, func, or_, select
from sqlalchemy.orm import Session

from app.models import Candidate, CandidateSourceFile, DuplicateCandidate, Organization, UploadedFile
from app.models.enums import CandidateStatus, DuplicateStatus
from app.schemas import CandidateFilters, CandidateOut
from app.services.duplicates import pending_duplicate_counts
from app.services.parsing.emails import normalize_email, syntactically_valid
from app.services.parsing.engine import ParsedResume
from app.services.parsing.phones import parse_phone

SORTABLE = {
    "full_name": Candidate.full_name,
    "email": Candidate.email_normalized,
    "phone": Candidate.phone_e164,
    "location": Candidate.location,
    "extraction_confidence": Candidate.extraction_confidence,
    "status": Candidate.status,
    "created_at": Candidate.created_at,
    "country_code": Candidate.phone_country_code,
}


def upsert_candidate_from_parse(
    db: Session, *, file: UploadedFile, parsed: ParsedResume, review_threshold: float
) -> tuple[Candidate, bool]:
    """Create (or refresh, on re-processing) the candidate for a resume file. Returns (candidate, created)."""
    link = db.scalar(select(CandidateSourceFile).where(CandidateSourceFile.uploaded_file_id == file.id))
    cand = db.get(Candidate, link.candidate_id) if link else None
    created = cand is None
    if created:
        cand = Candidate(id=uuid.uuid4(), organization_id=file.organization_id, batch_id=file.batch_id,
                         primary_file_id=file.id)
        db.add(cand)
        db.flush()
        db.add(CandidateSourceFile(candidate_id=cand.id, uploaded_file_id=file.id, is_primary=True))
    cand.full_name = parsed.full_name.value
    cand.email = parsed.email.value
    cand.email_normalized = normalize_email(parsed.email.value)
    cand.phone = parsed.phone.value
    cand.phone_e164 = parsed.phone_e164
    cand.phone_country_code = parsed.phone_country_code
    cand.location = parsed.location.value
    cand.field_confidence = parsed.field_confidence()
    cand.extraction_confidence = parsed.overall_confidence()
    cand.extraction_method = parsed.method
    cand.review_notes = parsed.notes or None
    cand.status = CandidateStatus.NEEDS_REVIEW if parsed.needs_review(review_threshold) else CandidateStatus.COMPLETED
    return cand, created


def apply_candidate_update(db: Session, cand: Candidate, data: dict, *, user_id: uuid.UUID) -> None:
    """Apply manual edits with validation. Manually confirmed fields get confidence 1.0."""
    org = db.get(Organization, cand.organization_id)
    fc = dict(cand.field_confidence or {})
    if data.get("full_name") is not None:
        name = data["full_name"].strip()
        cand.full_name = name or None
        fc["full_name"] = 1.0 if name else 0.0
    if data.get("email") is not None:
        raw = data["email"].strip()
        if raw:
            valid = syntactically_valid(raw)
            if not valid:
                raise HTTPException(status_code=422, detail="Email address format is invalid")
            cand.email, cand.email_normalized, fc["email"] = valid, normalize_email(valid), 1.0
        else:
            cand.email = cand.email_normalized = None
            fc["email"] = 0.0
    if data.get("phone") is not None:
        raw = data["phone"].strip()
        if raw:
            info = parse_phone(raw, org.default_phone_region if org else "MY")
            if not info:
                raise HTTPException(status_code=422, detail="Phone number is not a valid number for its region")
            cand.phone, cand.phone_e164, cand.phone_country_code = info["international"], info["e164"], info["country_code"]
            fc["phone"] = 1.0
        else:
            cand.phone = cand.phone_e164 = cand.phone_country_code = None
            fc["phone"] = 0.0
    if data.get("location") is not None:
        loc = data["location"].strip()
        cand.location = loc or None
        fc["location"] = 1.0 if loc else 0.0
    cand.field_confidence = fc
    cand.extraction_confidence = round(
        fc.get("full_name", 0) * 0.4 + fc.get("email", 0) * 0.3 + fc.get("phone", 0) * 0.3, 3
    )
    if data.get("status") is not None:
        cand.status = data["status"]
    if cand.extraction_method == "rules" or cand.extraction_method == "rules+ai":
        cand.extraction_method = f"{cand.extraction_method}+manual"
    cand.updated_by_id = user_id


# --------------------------------------------------------------------------- querying
def candidate_query(org_id: uuid.UUID, f: CandidateFilters | None) -> Select:
    q = select(Candidate).where(
        Candidate.organization_id == org_id, Candidate.deleted_at.is_(None), Candidate.merged_into_id.is_(None)
    )
    if not f:
        return q
    if f.q:
        term = f"%{_escape_like(f.q.strip())}%"
        digits = "".join(ch for ch in f.q if ch.isdigit())
        conds = [Candidate.full_name.ilike(term, escape="\\"), Candidate.email_normalized.ilike(term, escape="\\"),
                 Candidate.location.ilike(term, escape="\\")]
        if len(digits) >= 3:
            conds.append(Candidate.phone_e164.like(f"%{digits}%"))
        q = q.where(or_(*conds))
    if f.name:
        q = q.where(Candidate.full_name.ilike(f"%{_escape_like(f.name.strip())}%", escape="\\"))
    if f.email:
        q = q.where(Candidate.email_normalized.ilike(f"%{_escape_like(f.email.strip().lower())}%", escape="\\"))
    if f.phone:
        digits = "".join(ch for ch in f.phone if ch.isdigit())
        if digits:
            q = q.where(Candidate.phone_e164.like(f"%{digits}%"))
    if f.status:
        q = q.where(Candidate.status == f.status)
    if f.batch_id:
        q = q.where(Candidate.batch_id == f.batch_id)
    if f.date_from:
        q = q.where(Candidate.created_at >= datetime.combine(f.date_from, time.min, tzinfo=UTC))
    if f.date_to:
        q = q.where(Candidate.created_at < datetime.combine(f.date_to + timedelta(days=1), time.min, tzinfo=UTC))
    if f.duplicates_only:
        q = q.where(
            exists().where(
                DuplicateCandidate.status == DuplicateStatus.PENDING,
                or_(DuplicateCandidate.candidate_id == Candidate.id, DuplicateCandidate.duplicate_of_id == Candidate.id),
            )
        )
    return q


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def apply_sort(q: Select, sort: str | None, order: str | None) -> Select:
    col = SORTABLE.get(sort or "created_at", Candidate.created_at)
    direction = col.desc() if (order or "desc") == "desc" else col.asc()
    return q.order_by(direction.nulls_last(), Candidate.id)


def serialize_candidates(db: Session, cands: list[Candidate]) -> list[CandidateOut]:
    if not cands:
        return []
    file_ids = [c.primary_file_id for c in cands if c.primary_file_id]
    files = {
        f.id: f for f in db.scalars(select(UploadedFile).where(UploadedFile.id.in_(file_ids))).all()
    } if file_ids else {}
    dupes = pending_duplicate_counts(db, [c.id for c in cands])
    out = []
    for c in cands:
        f = files.get(c.primary_file_id)
        item = CandidateOut.model_validate(c)
        item.resume_filename = f.original_filename if f else None
        item.resume_file_type = f.file_type if f else None
        item.processed_at = f.processed_at if f else None
        item.duplicate_count = dupes.get(c.id, 0)
        out.append(item)
    return out


def get_candidate_or_404(db: Session, org_id: uuid.UUID, candidate_id: uuid.UUID) -> Candidate:
    cand = db.scalar(
        select(Candidate).where(
            Candidate.id == candidate_id, Candidate.organization_id == org_id, Candidate.deleted_at.is_(None)
        )
    )
    if not cand:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return cand


def count(db: Session, q: Select) -> int:
    return db.scalar(select(func.count()).select_from(q.order_by(None).subquery())) or 0

