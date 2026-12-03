"""Processing of a single resume file: text extraction -> parsing -> candidate -> duplicate detection."""

import logging
import uuid

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Organization, UploadBatch
from app.models.enums import BatchStatus, CandidateStatus, FileStatus, FileType
from app.services.ai import get_ai_provider
from app.services.candidates import upsert_candidate_from_parse
from app.services.duplicates import detect_for_candidate
from app.services.logs import log_event
from app.services.parsing.engine import parse_resume
from app.services.storage import get_storage
from app.services.text_extraction import ExtractionError, extract_document
from app.services.uploads import claim_file, finalize_batch_if_done, now

log = logging.getLogger(__name__)


def process_resume_file(db: Session, file_id: uuid.UUID) -> str:
    """Process one resume. Returns the resulting status, or "skipped" if the job was not claimable.

    Transient errors (DB connectivity, AI timeouts) propagate to the caller so the task can be retried.
    """
    f = claim_file(db, file_id)
    if f is None:
        return "skipped"
    batch = db.get(UploadBatch, f.batch_id)
    if batch and batch.status == BatchStatus.CANCELLED:
        f.status = FileStatus.CANCELLED
        f.processed_at = now()
        db.commit()
        return FileStatus.CANCELLED

    org = db.get(Organization, f.organization_id)
    try:
        doc = extract_document(get_storage().path(f.storage_key), FileType(f.file_type))
    except ExtractionError as exc:
        f.status = FileStatus.FAILED
        f.error_message = str(exc)
        f.processed_at = now()
        log_event(db, org_id=f.organization_id, batch_id=f.batch_id, file_id=f.id, stage="text",
                  level="error", message=f"'{f.original_filename}': {exc}")
        db.commit()
        finalize_batch_if_done(db, f.batch_id)
        return FileStatus.FAILED

    ai = get_ai_provider() if (org is None or org.ai_extraction_enabled) else None
    parsed = parse_resume(doc, region=(org.default_phone_region if org else settings.DEFAULT_PHONE_REGION), ai=ai)

    cand, created = upsert_candidate_from_parse(db, file=f, parsed=parsed,
                                                review_threshold=settings.REVIEW_CONFIDENCE_THRESHOLD)
    db.flush()
    new_dupes = detect_for_candidate(db, cand)

    f.extracted_text = doc.text
    f.status = FileStatus.NEEDS_REVIEW if cand.status == CandidateStatus.NEEDS_REVIEW else FileStatus.COMPLETED
    f.error_message = None
    f.processed_at = now()
    # Log extraction metadata only (confidence, method, notes) — not the personal data itself.
    log_event(
        db, org_id=f.organization_id, batch_id=f.batch_id, file_id=f.id, stage="parse",
        level="warning" if f.status == FileStatus.NEEDS_REVIEW else "info",
        message=f"'{f.original_filename}' processed ({doc.method}, {parsed.method}); "
                f"confidence {cand.extraction_confidence:.0%}" + (f"; {new_dupes} possible duplicate(s)" if new_dupes else ""),
        details={"field_confidence": cand.field_confidence, "notes": parsed.notes, "ai_error": parsed.ai_error,
                 "pages": doc.page_count},
    )
    db.commit()
    finalize_batch_if_done(db, f.batch_id)
    return f.status
