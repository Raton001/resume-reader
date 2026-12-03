import uuid

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import AuditLog


def client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        # The right-most entry is appended by our own reverse proxy (Next.js); left entries are client-controlled.
        return fwd.split(",")[-1].strip()[:64]
    return request.client.host if request.client else None


def audit(
    db: Session,
    *,
    action: str,
    request: Request | None = None,
    organization_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    entity_id: str | uuid.UUID | None = None,
    details: dict | None = None,
) -> None:
    """Record an audit event. Never put resume contents or full contact details in ``details``."""
    db.add(
        AuditLog(
            organization_id=organization_id,
            user_id=user_id,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id else None,
            ip_address=client_ip(request),
            user_agent=(request.headers.get("user-agent") or "")[:400] if request else None,
            details=details,
        )
    )
