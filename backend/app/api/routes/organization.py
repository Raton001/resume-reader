from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth, require_admin, require_super_admin
from app.core.db import get_db
from app.models import AuditLog, User
from app.models.enums import Role
from app.schemas import AuditOut, OrganizationOut, OrganizationUpdateIn, Page
from app.services.audit import audit

router = APIRouter(tags=["organization"])

DEFAULT_PRIVACY_NOTICE = (
    "Resumes uploaded to ResumeExtractor contain personal data. Upload only resumes you are authorised to "
    "process (for example, with the candidate's consent for recruitment purposes). Personal data is used solely "
    "for recruitment, is accessible only to members of your organization, and is retained according to your "
    "organization's retention policy before being permanently deleted. Candidates may request access to, "
    "correction of, or deletion of their data in line with applicable data protection laws such as Malaysia's "
    "Personal Data Protection Act 2010 (PDPA)."
)


@router.get("/organization", response_model=OrganizationOut)
def get_org(auth: AuthContext = Depends(get_auth)):
    out = OrganizationOut.model_validate(auth.organization)
    if not out.privacy_notice:
        out.privacy_notice = DEFAULT_PRIVACY_NOTICE
    return out


@router.patch("/organization", response_model=OrganizationOut)
def update_org(body: OrganizationUpdateIn, request: Request, auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    org = auth.organization
    data = body.model_dump(exclude_unset=True)
    # Retention policy changes are restricted to super admins.
    if ("retention_days" in data or body.clear_retention) and not auth.has_role(Role.SUPER_ADMIN):
        raise HTTPException(status_code=403, detail="Only a super admin can change the data retention policy")
    if body.name is not None:
        org.name = body.name.strip()
    if body.clear_retention:
        org.retention_days = None
    elif body.retention_days is not None:
        org.retention_days = body.retention_days
    if body.default_phone_region is not None:
        import phonenumbers

        if body.default_phone_region not in phonenumbers.SUPPORTED_REGIONS:
            raise HTTPException(status_code=422, detail="Unknown phone region code")
        org.default_phone_region = body.default_phone_region
    if body.ai_extraction_enabled is not None:
        org.ai_extraction_enabled = body.ai_extraction_enabled
    if "privacy_notice" in data:
        org.privacy_notice = (body.privacy_notice or "").strip() or None
    audit(db, action="organization.update", request=request, user_id=auth.user.id, organization_id=org.id,
          details={k: v for k, v in data.items() if k != "privacy_notice"})
    db.commit()
    return get_org(auth)


@router.get("/audit-logs", response_model=Page[AuditOut])
def audit_logs(
    action: str | None = Query(None, max_length=80),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    auth: AuthContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    q = select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.user_id).where(
        AuditLog.organization_id == auth.org_id)
    if action:
        q = q.where(AuditLog.action.like(f"{action.replace('%', '')}%"))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.execute(q.order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    items = []
    for log, email in rows:
        item = AuditOut.model_validate(log)
        item.user_email = email
        items.append(item)
    return Page(items=items, total=total, page=page, page_size=page_size)
