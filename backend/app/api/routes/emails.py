"""Email campaigns: SMTP sender accounts (imported from Excel) and mail-merge campaigns to a recipients sheet."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth, require_admin
from app.core.config import settings
from app.core.crypto import encrypt_secret
from app.core.db import get_db
from app.core.rate_limit import limiter
from app.models import EmailCampaign, EmailRecipient, SmtpAccount, User
from app.models.enums import CampaignStatus, RecipientStatus
from app.schemas import (
    CampaignOut,
    CampaignUpdateIn,
    Message,
    Page,
    PreviewIn,
    PreviewOut,
    RecipientOut,
    SmtpAccountOut,
    SmtpAccountUpdateIn,
    SmtpImportResult,
    SmtpTestResult,
    TestSendIn,
)
from app.services.audit import audit
from app.services.campaigns import campaign_counts, cancel_campaign, create_campaign, values_for
from app.services.email_templates import STANDARD_FIELDS, render, unknown_placeholders
from app.services.smtp_accounts import (
    SmtpAccountError,
    SmtpSendError,
    build_message,
    import_accounts,
    missing_smtp_columns,
    send_single,
    sent_counts_last_24h,
    test_account,
)
from app.services.spreadsheet import SpreadsheetError, Table, read_table, sample_workbook
from app.workers.tasks import dispatch_campaign

router = APIRouter(prefix="/email", tags=["email campaigns"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EDITABLE = (CampaignStatus.DRAFT, CampaignStatus.PAUSED)


def _read_upload(file: UploadFile) -> Table:
    limit = settings.EMAIL_MAX_SPREADSHEET_MB * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"The file is larger than {settings.EMAIL_MAX_SPREADSHEET_MB} MB")
    if not data:
        raise HTTPException(status_code=422, detail="The file is empty")
    try:
        return read_table(file.filename or "", data, max_rows=settings.EMAIL_MAX_RECIPIENTS)
    except SpreadsheetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _rate_limit(auth: AuthContext, name: str, per_minute: int) -> None:
    allowed, retry = limiter.hit(f"{name}:{auth.user.id}", per_minute)
    if not allowed:
        raise HTTPException(status_code=429, detail="Too many requests", headers={"Retry-After": str(retry)})


def _xlsx(data: bytes, filename: str) -> Response:
    return Response(data, media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "private, no-store"})


# =========================================================================== SMTP sender accounts
def _get_account(db: Session, auth: AuthContext, account_id: uuid.UUID) -> SmtpAccount:
    account = db.scalar(select(SmtpAccount).where(
        SmtpAccount.id == account_id, SmtpAccount.organization_id == auth.org_id, SmtpAccount.deleted_at.is_(None)))
    if not account:
        raise HTTPException(status_code=404, detail="Sender account not found")
    return account


def _serialize_accounts(db: Session, accounts: list[SmtpAccount]) -> list[SmtpAccountOut]:
    sent = sent_counts_last_24h(db, [a.id for a in accounts])
    out = []
    for a in accounts:
        item = SmtpAccountOut.model_validate(a)
        item.sent_last_24h = sent.get(a.id, 0)
        out.append(item)
    return out


def _pause_campaigns_using(db: Session, account: SmtpAccount, reason: str) -> None:
    db.execute(update(EmailCampaign).where(
        EmailCampaign.smtp_account_id == account.id, EmailCampaign.status == CampaignStatus.SENDING,
    ).values(status=CampaignStatus.PAUSED, status_reason=reason))


@router.get("/senders", response_model=list[SmtpAccountOut])
def list_senders(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    accounts = db.scalars(select(SmtpAccount).where(
        SmtpAccount.organization_id == auth.org_id, SmtpAccount.deleted_at.is_(None),
    ).order_by(SmtpAccount.label)).all()
    return _serialize_accounts(db, list(accounts))


@router.get("/senders/template")
def sender_template(auth: AuthContext = Depends(get_auth)):
    data = sample_workbook(
        "SMTP accounts",
        ["Label", "Host", "Port", "Security", "Username", "Password", "From Email", "From Name", "Reply To",
         "Daily Limit"],
        [["Recruitment team", "smtp.gmail.com", 587, "STARTTLS", "recruiter@yourcompany.com", "app-password-here",
          "recruiter@yourcompany.com", "Aisha from Talent Team", "", 400],
         ["Outlook mailbox", "smtp.office365.com", 587, "STARTTLS", "hr@yourcompany.com", "password-here",
          "hr@yourcompany.com", "HR Team", "careers@yourcompany.com", 300]],
        [
            "One row per sender mailbox. Required: Host, Password, and Username or From Email.",
            "Port defaults to 587. Security: STARTTLS (port 587), SSL (port 465) or NONE.",
            "Gmail / Google Workspace and Microsoft 365 usually need an app password, not your normal password.",
            "Daily Limit: most emails this account may send in 24 hours (default "
            f"{settings.EMAIL_DEFAULT_DAILY_LIMIT}). Keep it under your provider's limit.",
            "Uploading again updates accounts with the same Host + Username (e.g. to change a password); "
            "empty optional cells keep the current values.",
            "Passwords are stored encrypted and are never shown again. Delete this file after uploading.",
        ],
    )
    return _xlsx(data, "smtp_accounts_template.xlsx")


@router.post("/senders/import", response_model=SmtpImportResult)
def import_senders(request: Request, file: UploadFile = File(...), auth: AuthContext = Depends(require_admin),
                   db: Session = Depends(get_db)):
    table = _read_upload(file)
    missing = missing_smtp_columns(table)
    if missing:
        raise HTTPException(status_code=422, detail=f"Missing column(s): {', '.join(missing)}. "
                                                    "Download the template to see the expected columns.")
    result = import_accounts(db, org_id=auth.org_id, user_id=auth.user.id, table=table)
    audit(db, action="smtp.import", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="smtp_account", details={"created": result.created, "updated": result.updated,
                                               "errors": len(result.errors)})
    db.commit()
    return SmtpImportResult(created=result.created, updated=result.updated, errors=result.errors,
                            accounts=_serialize_accounts(db, result.accounts))


@router.patch("/senders/{account_id}", response_model=SmtpAccountOut)
def update_sender(account_id: uuid.UUID, body: SmtpAccountUpdateIn, request: Request,
                  auth: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    account = _get_account(db, auth, account_id)
    changes = body.model_dump(exclude_unset=True)
    if "password" in changes:
        account.password_encrypted = encrypt_secret(changes.pop("password"))
        account.last_tested_at = account.last_test_ok = account.last_error = None
    for k, v in changes.items():
        if isinstance(v, str):
            v = v.strip() or None
        if k == "label" and not v:
            continue  # the label is required; ignore blanking it
        setattr(account, k, v)
    if changes.get("is_active") is False:
        _pause_campaigns_using(db, account, f"Sender {account.from_email} was disabled. Choose another sender and resume.")
    audit(db, action="smtp.update", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="smtp_account", entity_id=account.id,
          details={"fields": sorted(body.model_dump(exclude_unset=True).keys())})
    db.commit()
    return _serialize_accounts(db, [account])[0]


@router.delete("/senders/{account_id}", response_model=Message)
def delete_sender(account_id: uuid.UUID, request: Request, auth: AuthContext = Depends(require_admin),
                  db: Session = Depends(get_db)):
    account = _get_account(db, auth, account_id)
    account.deleted_at, account.is_active = datetime.now(UTC), False
    account.password_encrypted = "deleted"  # do not keep credentials of a removed account
    _pause_campaigns_using(db, account, f"Sender {account.from_email} was deleted. Choose another sender and resume.")
    audit(db, action="smtp.delete", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="smtp_account", entity_id=account.id)
    db.commit()
    return Message(detail="Sender account deleted")


@router.post("/senders/{account_id}/test", response_model=SmtpTestResult)
def test_sender(account_id: uuid.UUID, request: Request, auth: AuthContext = Depends(require_admin),
                db: Session = Depends(get_db)):
    _rate_limit(auth, "smtp-test", 20)
    account = _get_account(db, auth, account_id)
    ok, error = test_account(db, account)
    audit(db, action="smtp.test", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="smtp_account", entity_id=account.id, details={"ok": ok})
    db.commit()
    return SmtpTestResult(ok=ok, error=error, account=_serialize_accounts(db, [account])[0])


# =========================================================================== campaigns
def _get_campaign(db: Session, auth: AuthContext, campaign_id: uuid.UUID) -> EmailCampaign:
    campaign = db.scalar(select(EmailCampaign).where(
        EmailCampaign.id == campaign_id, EmailCampaign.organization_id == auth.org_id,
        EmailCampaign.deleted_at.is_(None)))
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign


def _serialize_campaigns(db: Session, campaigns: list[EmailCampaign]) -> list[CampaignOut]:
    counts = campaign_counts(db, [c.id for c in campaigns])
    user_ids = {c.created_by_id for c in campaigns if c.created_by_id}
    names = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(user_ids))).all()} if user_ids else {}
    account_ids = {c.smtp_account_id for c in campaigns if c.smtp_account_id}
    labels = {a.id: f"{a.label} <{a.from_email}>" for a in db.scalars(
        select(SmtpAccount).where(SmtpAccount.id.in_(account_ids), SmtpAccount.deleted_at.is_(None))).all()
    } if account_ids else {}
    out = []
    for c in campaigns:
        item = CampaignOut.model_validate(c)
        item.counts = counts[c.id]
        item.created_by_name = names.get(c.created_by_id)
        item.smtp_account_label = labels.get(c.smtp_account_id)
        if c.smtp_account_id not in labels:
            item.smtp_account_id = None  # deleted sender
        out.append(item)
    return out


def _sendable_recipient(db: Session, campaign: EmailCampaign, index: int) -> tuple[EmailRecipient | None, int]:
    base = select(EmailRecipient).where(EmailRecipient.campaign_id == campaign.id,
                                        EmailRecipient.status != RecipientStatus.SKIPPED)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    if total == 0:
        return None, 0
    recipient = db.scalar(base.order_by(EmailRecipient.row_number).offset(min(index, total - 1)).limit(1))
    return recipient, total


@router.get("/campaigns", response_model=Page[CampaignOut])
def list_campaigns(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                   auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    q = select(EmailCampaign).where(EmailCampaign.organization_id == auth.org_id, EmailCampaign.deleted_at.is_(None))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(EmailCampaign.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return Page(items=_serialize_campaigns(db, list(rows)), total=total, page=page, page_size=page_size)


@router.get("/campaigns/template")
def recipients_template(auth: AuthContext = Depends(get_auth)):
    data = sample_workbook(
        "Recipients",
        ["Name", "Email", "Company", "Position"],
        [["Nur Aisyah binti Ahmad", "nur.aisyah@example.com", "Maybank", "Senior Accountant"],
         ["Rajesh Kumar", "rajesh.kumar@example.com", "Petronas", "Data Analyst"]],
        [
            "One row per recipient. Only the Email column is required.",
            "Use the column values in your email as placeholders, e.g. {{name}}, {{first_name}}, {{company}}, "
            "{{position}}.",
            "Any extra column also becomes a placeholder: a column 'Interview Date' is {{interview_date}}.",
            "Add a fallback for empty cells: {{company | your company}}.",
            "Invalid and duplicate email addresses are skipped automatically.",
        ],
    )
    return _xlsx(data, "email_recipients_template.xlsx")


@router.post("/campaigns", response_model=CampaignOut, status_code=201)
def create(request: Request, file: UploadFile = File(...), name: str | None = Form(None, max_length=200),
           auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    table = _read_upload(file)
    # Pre-select the sender when the organisation has exactly one active account.
    active = db.scalars(select(SmtpAccount.id).where(
        SmtpAccount.organization_id == auth.org_id, SmtpAccount.deleted_at.is_(None), SmtpAccount.is_active)).all()
    default_name = (file.filename or "Email campaign").rsplit(".", 1)[0]
    try:
        campaign = create_campaign(db, org_id=auth.org_id, user_id=auth.user.id,
                                   name=(name or "").strip() or default_name, filename=file.filename or "",
                                   table=table, default_account_id=active[0] if len(active) == 1 else None)
    except SpreadsheetError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    audit(db, action="campaign.create", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="email_campaign", entity_id=campaign.id, details={"rows": len(table.rows)})
    db.commit()
    return _serialize_campaigns(db, [campaign])[0]


@router.get("/campaigns/{campaign_id}", response_model=CampaignOut)
def get_campaign(campaign_id: uuid.UUID, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)):
    return _serialize_campaigns(db, [_get_campaign(db, auth, campaign_id)])[0]


@router.patch("/campaigns/{campaign_id}", response_model=CampaignOut)
def update_campaign(campaign_id: uuid.UUID, body: CampaignUpdateIn, auth: AuthContext = Depends(get_auth),
                    db: Session = Depends(get_db)):
    campaign = _get_campaign(db, auth, campaign_id)
    if campaign.status not in EDITABLE:
        raise HTTPException(status_code=409, detail="Pause the campaign before editing it")
    changes = body.model_dump(exclude_unset=True)
    if changes.get("smtp_account_id"):
        _get_account(db, auth, changes["smtp_account_id"])
    for k, v in changes.items():
        if k == "name" and not v:
            continue
        setattr(campaign, k, v)
    db.commit()
    return _serialize_campaigns(db, [campaign])[0]


@router.delete("/campaigns/{campaign_id}", response_model=Message)
def delete_campaign(campaign_id: uuid.UUID, request: Request, auth: AuthContext = Depends(get_auth),
                    db: Session = Depends(get_db)):
    campaign = _get_campaign(db, auth, campaign_id)
    if campaign.status == CampaignStatus.SENDING:
        raise HTTPException(status_code=409, detail="Pause or cancel the campaign before deleting it")
    if campaign.status == CampaignStatus.PAUSED:
        cancel_campaign(db, campaign)
    campaign.deleted_at = datetime.now(UTC)
    audit(db, action="campaign.delete", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="email_campaign", entity_id=campaign.id)
    db.commit()
    return Message(detail="Campaign deleted")


@router.get("/campaigns/{campaign_id}/recipients", response_model=Page[RecipientOut])
def list_recipients(campaign_id: uuid.UUID, status: RecipientStatus | None = None,
                    q: str | None = Query(None, max_length=200), page: int = Query(1, ge=1),
                    page_size: int = Query(50, ge=1, le=200), auth: AuthContext = Depends(get_auth),
                    db: Session = Depends(get_db)):
    campaign = _get_campaign(db, auth, campaign_id)
    query = select(EmailRecipient).where(EmailRecipient.campaign_id == campaign.id)
    if status:
        query = query.where(EmailRecipient.status == status)
    if q:
        like = f"%{q.replace('%', '').replace('_', '')}%"
        query = query.where(EmailRecipient.email.ilike(like) | EmailRecipient.name.ilike(like)
                            | EmailRecipient.company.ilike(like))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(EmailRecipient.row_number).offset((page - 1) * page_size).limit(page_size)).all()
    return Page(items=[RecipientOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("/campaigns/{campaign_id}/preview", response_model=PreviewOut)
def preview(campaign_id: uuid.UUID, body: PreviewIn, auth: AuthContext = Depends(get_auth),
            db: Session = Depends(get_db)):
    campaign = _get_campaign(db, auth, campaign_id)
    recipient, total = _sendable_recipient(db, campaign, body.index)
    unknown = unknown_placeholders([body.subject_template, body.body_template], campaign.columns)
    values = values_for(recipient) if recipient else {}
    rendered = render(body.subject_template, body.body_template, values)
    return PreviewOut(
        subject=rendered.subject, body=rendered.body, to_email=recipient.email if recipient else None,
        to_name=recipient.name if recipient else None, row_number=recipient.row_number if recipient else None,
        index=min(body.index, max(total - 1, 0)), total=total,
        missing=[m for m in rendered.missing if m not in unknown], unknown=unknown,
    )


@router.post("/campaigns/{campaign_id}/test-send", response_model=Message)
def test_send(campaign_id: uuid.UUID, body: TestSendIn, request: Request, auth: AuthContext = Depends(get_auth),
              db: Session = Depends(get_db)):
    """Send the email exactly as recipient #index would get it, but to yourself."""
    _rate_limit(auth, "campaign-test", 10)
    campaign = _get_campaign(db, auth, campaign_id)
    account = _require_sender(db, auth, campaign)
    recipient, _ = _sendable_recipient(db, campaign, body.index)
    if not recipient:
        raise HTTPException(status_code=422, detail="This campaign has no valid recipients")
    rendered = render(campaign.subject_template, campaign.body_template, values_for(recipient))
    to = str(body.to or auth.user.email)
    msg = build_message(account, to_email=to, to_name=auth.user.full_name,
                        subject=f"[TEST] {rendered.subject}", body=rendered.body)
    try:
        send_single(account, msg)
    except (SmtpAccountError, SmtpSendError) as exc:
        raise HTTPException(status_code=502, detail=f"Test email not sent: {exc}") from exc
    audit(db, action="campaign.test_send", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="email_campaign", entity_id=campaign.id)
    db.commit()
    return Message(detail=f"Test email sent to {to}")


def _require_sender(db: Session, auth: AuthContext, campaign: EmailCampaign) -> SmtpAccount:
    if not campaign.smtp_account_id:
        raise HTTPException(status_code=422, detail="Choose a sender account first")
    account = _get_account(db, auth, campaign.smtp_account_id)
    if not account.is_active:
        raise HTTPException(status_code=422, detail="The chosen sender account is disabled")
    return account


def _start(db: Session, auth: AuthContext, campaign: EmailCampaign) -> None:
    _require_sender(db, auth, campaign)
    if not campaign.subject_template.strip():
        raise HTTPException(status_code=422, detail="The subject is empty")
    if not campaign.body_template.strip():
        raise HTTPException(status_code=422, detail="The email body is empty")
    unknown = unknown_placeholders([campaign.subject_template, campaign.body_template], campaign.columns)
    if unknown:
        raise HTTPException(status_code=422, detail="Unknown placeholder(s): "
                            + ", ".join("{{" + u + "}}" for u in unknown)
                            + ". Available: " + ", ".join(sorted(set(STANDARD_FIELDS) | set(campaign.columns))))
    pending = db.scalar(select(func.count()).select_from(EmailRecipient).where(
        EmailRecipient.campaign_id == campaign.id, EmailRecipient.status == RecipientStatus.PENDING)) or 0
    if pending == 0:
        raise HTTPException(status_code=422, detail="There are no recipients left to send to")
    now = datetime.now(UTC)
    campaign.status, campaign.status_reason, campaign.completed_at = CampaignStatus.SENDING, None, None
    campaign.started_at = campaign.started_at or now
    campaign.last_activity_at = now


@router.post("/campaigns/{campaign_id}/start", response_model=CampaignOut)
def start(campaign_id: uuid.UUID, request: Request, auth: AuthContext = Depends(get_auth),
          db: Session = Depends(get_db)):
    """Start (or resume) sending in the background."""
    campaign = _get_campaign(db, auth, campaign_id)
    if campaign.status not in EDITABLE:
        raise HTTPException(status_code=409, detail=f"A {campaign.status} campaign cannot be started")
    _start(db, auth, campaign)
    audit(db, action="campaign.start", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="email_campaign", entity_id=campaign.id)
    db.commit()
    dispatch_campaign(campaign.id)
    db.expire_all()
    return _serialize_campaigns(db, [_get_campaign(db, auth, campaign_id)])[0]


@router.post("/campaigns/{campaign_id}/pause", response_model=CampaignOut)
def pause(campaign_id: uuid.UUID, request: Request, auth: AuthContext = Depends(get_auth),
          db: Session = Depends(get_db)):
    campaign = _get_campaign(db, auth, campaign_id)
    if campaign.status != CampaignStatus.SENDING:
        raise HTTPException(status_code=409, detail="The campaign is not sending")
    campaign.status, campaign.status_reason = CampaignStatus.PAUSED, "Paused by a user"
    audit(db, action="campaign.pause", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="email_campaign", entity_id=campaign.id)
    db.commit()
    return _serialize_campaigns(db, [campaign])[0]


@router.post("/campaigns/{campaign_id}/cancel", response_model=CampaignOut)
def cancel(campaign_id: uuid.UUID, request: Request, auth: AuthContext = Depends(get_auth),
           db: Session = Depends(get_db)):
    campaign = _get_campaign(db, auth, campaign_id)
    if campaign.status not in (CampaignStatus.DRAFT, CampaignStatus.SENDING, CampaignStatus.PAUSED):
        raise HTTPException(status_code=409, detail="The campaign has already finished")
    cancel_campaign(db, campaign)
    audit(db, action="campaign.cancel", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="email_campaign", entity_id=campaign.id)
    db.commit()
    return _serialize_campaigns(db, [campaign])[0]


@router.post("/campaigns/{campaign_id}/retry-failed", response_model=CampaignOut)
def retry_failed(campaign_id: uuid.UUID, request: Request, auth: AuthContext = Depends(get_auth),
                 db: Session = Depends(get_db)):
    """Queue failed recipients again and resume sending."""
    campaign = _get_campaign(db, auth, campaign_id)
    if campaign.status in (CampaignStatus.SENDING, CampaignStatus.CANCELLED):
        raise HTTPException(status_code=409, detail=f"A {campaign.status} campaign cannot be retried")
    n = db.execute(update(EmailRecipient).where(
        EmailRecipient.campaign_id == campaign.id, EmailRecipient.status == RecipientStatus.FAILED,
    ).values(status=RecipientStatus.PENDING, error=None)).rowcount
    if not n:
        raise HTTPException(status_code=422, detail="There are no failed recipients")
    _start(db, auth, campaign)
    audit(db, action="campaign.retry_failed", request=request, user_id=auth.user.id, organization_id=auth.org_id,
          entity_type="email_campaign", entity_id=campaign.id, details={"recipients": n})
    db.commit()
    dispatch_campaign(campaign.id)
    db.expire_all()
    return _serialize_campaigns(db, [_get_campaign(db, auth, campaign_id)])[0]
