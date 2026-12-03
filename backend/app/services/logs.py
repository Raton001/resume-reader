import uuid

from sqlalchemy.orm import Session

from app.models import ExtractionLog


def log_event(
    db: Session,
    *,
    org_id: uuid.UUID,
    stage: str,
    message: str,
    level: str = "info",
    batch_id: uuid.UUID | None = None,
    file_id: uuid.UUID | None = None,
    details: dict | None = None,
) -> None:
    db.add(
        ExtractionLog(
            organization_id=org_id,
            batch_id=batch_id,
            uploaded_file_id=file_id,
            level=level,
            stage=stage,
            message=message[:2000],
            details=details,
        )
    )
