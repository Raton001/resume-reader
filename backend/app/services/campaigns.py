"""Email campaigns: recipients from a spreadsheet, mail-merge rendering and batched background sending."""

import logging
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.db import session_scope
from app.models import EmailCampaign, EmailRecipient, SmtpAccount
from app.models.enums import CampaignStatus, RecipientStatus
from app.services.email_templates import DEFAULT_BODY, DEFAULT_SUBJECT, recipient_values, render
from app.services.smtp_accounts import (
    SmtpAccountError,
    SmtpConnectionLost,
    SmtpSendError,
    build_message,
    connect,
    send,
    sent_last_24h,
)
from app.services.smtp_accounts import _quit as quit_smtp
from app.services.spreadsheet import SpreadsheetError, Table, find_column, pick

log = logging.getLogger(__name__)

COL_EMAIL = ("email", "email_address", "e_mail", "mail", "candidate_email", "recipient_email", "email_id", "to")
COL_NAME = ("name", "full_name", "candidate_name", "candidate", "recipient_name", "contact_name", "contact")
COL_FIRST = ("first_name", "firstname", "given_name")
COL_LAST = ("last_name", "lastname", "surname", "family_name")
COL_COMPANY = ("company", "company_name", "organization", "organisation", "employer", "current_company", "firm",
               "client")
COL_POSITION = ("position", "job_position", "job_title", "title", "role", "designation", "job", "position_title",
                "vacancy")

BATCH_SIZE = 100                 # recipients claimed per task run
TASK_TIME_BUDGET_SECONDS = 480   # stay below Celery's soft time limit (540 s), then continue in a new task
INTERRUPTED_AFTER = timedelta(minutes=15)


# --------------------------------------------------------------------------- creation
def create_campaign(db: Session, *, org_id: uuid.UUID, user_id: uuid.UUID, name: str, filename: str,
                    table: Table, default_account_id: uuid.UUID | None) -> EmailCampaign:
    email_col = find_column(table.headers, COL_EMAIL)
    if not email_col:
        raise SpreadsheetError(
            "No email column found. Add a column named 'Email' (other columns such as Name, Company and "
            "Position are optional)."
        )
    if not table.rows:
        raise SpreadsheetError("The file has headings but no recipient rows.")

    campaign = EmailCampaign(
        id=uuid.uuid4(), organization_id=org_id, created_by_id=user_id, name=name[:200],
        source_filename=filename[:500], columns=table.headers, smtp_account_id=default_account_id,
        subject_template=DEFAULT_SUBJECT, body_template=DEFAULT_BODY, status=CampaignStatus.DRAFT,
    )
    db.add(campaign)
    db.flush()

    seen: set[str] = set()
    recipients = []
    for row_number, row in table.rows:
        raw_email = row.get(email_col, "").strip()
        name_value = pick(row, COL_NAME).strip() or " ".join(
            p for p in (pick(row, COL_FIRST).strip(), pick(row, COL_LAST).strip()) if p
        )
        status, error, email = RecipientStatus.PENDING, None, raw_email
        if not raw_email:
            status, error = RecipientStatus.SKIPPED, "No email address"
        else:
            try:
                email = validate_email(raw_email, check_deliverability=False).normalized
            except EmailNotValidError:
                status, error = RecipientStatus.SKIPPED, "Invalid email address"
            else:
                if email.lower() in seen:
                    status, error = RecipientStatus.SKIPPED, "Duplicate email in this file"
                seen.add(email.lower())
        recipients.append(EmailRecipient(
            id=uuid.uuid4(), organization_id=org_id, campaign_id=campaign.id, row_number=row_number,
            email=email[:320], name=name_value[:200] or None,
            company=pick(row, COL_COMPANY).strip()[:200] or None,
            position=pick(row, COL_POSITION).strip()[:200] or None,
            fields={k: v[:1000] for k, v in row.items() if v}, status=status, error=error,
        ))
    db.add_all(recipients)
    db.flush()
    return campaign


def values_for(r: EmailRecipient) -> dict[str, str]:
    return recipient_values(email=r.email, name=r.name, company=r.company, position=r.position, fields=r.fields or {})


def campaign_counts(db: Session, campaign_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    out = {cid: {s.value: 0 for s in RecipientStatus} for cid in campaign_ids}
    if campaign_ids:
        for cid, status, n in db.execute(
            select(EmailRecipient.campaign_id, EmailRecipient.status, func.count())
            .where(EmailRecipient.campaign_id.in_(campaign_ids))
            .group_by(EmailRecipient.campaign_id, EmailRecipient.status)
        ).all():
            out[cid][status] = n
    for c in out.values():
        c["total"] = sum(c[s.value] for s in RecipientStatus)
        c["sendable"] = c["total"] - c[RecipientStatus.SKIPPED]
    return out


def cancel_campaign(db: Session, campaign: EmailCampaign) -> None:
    campaign.status, campaign.completed_at = CampaignStatus.CANCELLED, datetime.now(UTC)
    campaign.status_reason = None
    db.execute(update(EmailRecipient).where(
        EmailRecipient.campaign_id == campaign.id, EmailRecipient.status == RecipientStatus.PENDING,
    ).values(status=RecipientStatus.SKIPPED, error="Campaign cancelled"))


# --------------------------------------------------------------------------- sending
def _pause(db: Session, campaign: EmailCampaign, reason: str) -> None:
    campaign.status, campaign.status_reason = CampaignStatus.PAUSED, reason[:1000]
    log.info("Campaign %s paused: %s", campaign.id, reason)


def _release(db: Session, campaign: EmailCampaign, ids: list[uuid.UUID]) -> None:
    """Hand claimed-but-unsent recipients back (or skip them if the campaign was cancelled)."""
    if not ids:
        return
    values = (dict(status=RecipientStatus.SKIPPED, error="Campaign cancelled")
              if campaign.status == CampaignStatus.CANCELLED else dict(status=RecipientStatus.PENDING))
    db.execute(update(EmailRecipient).where(
        EmailRecipient.id.in_(ids), EmailRecipient.status == RecipientStatus.SENDING,
    ).values(claimed_at=None, **values))


def _claim(db: Session, campaign_id: uuid.UUID, account_id: uuid.UUID, limit: int) -> list[uuid.UUID]:
    # SKIP LOCKED: two workers on the same campaign never claim the same recipient.
    rows = db.execute(text("""
        UPDATE email_recipients SET status = 'sending', claimed_at = now(), smtp_account_id = :account
        WHERE id IN (
            SELECT id FROM email_recipients
            WHERE campaign_id = :campaign AND status = 'pending'
            ORDER BY row_number
            LIMIT :limit
            FOR UPDATE SKIP LOCKED
        )
        RETURNING id, row_number
    """), {"campaign": campaign_id, "account": account_id, "limit": limit}).all()
    return [r[0] for r in sorted(rows, key=lambda r: r[1])]


def _fail_interrupted(db: Session, campaign_id: uuid.UUID) -> None:
    """A worker died mid-send: we cannot know whether the message left, so never resend automatically."""
    db.execute(update(EmailRecipient).where(
        EmailRecipient.campaign_id == campaign_id, EmailRecipient.status == RecipientStatus.SENDING,
        EmailRecipient.claimed_at < datetime.now(UTC) - INTERRUPTED_AFTER,
    ).values(status=RecipientStatus.FAILED,
             error="Sending was interrupted; delivery unknown. Use 'Retry failed' to send again."))


def _finish_if_done(db: Session, campaign: EmailCampaign) -> bool:
    open_count = db.scalar(select(func.count()).select_from(EmailRecipient).where(
        EmailRecipient.campaign_id == campaign.id,
        EmailRecipient.status.in_([RecipientStatus.PENDING, RecipientStatus.SENDING]),
    ))
    if open_count == 0 and campaign.status == CampaignStatus.SENDING:
        campaign.status, campaign.completed_at, campaign.status_reason = CampaignStatus.COMPLETED, datetime.now(UTC), None
        return True
    return False


def send_campaign_batch(campaign_id: uuid.UUID, *, sleep: Callable[[float], None] = time.sleep,
                        time_budget: float = TASK_TIME_BUDGET_SECONDS) -> bool:
    """Send the next batch of a campaign. Returns True when another batch should be scheduled."""
    deadline = time.monotonic() + time_budget
    with session_scope() as db:
        campaign = db.get(EmailCampaign, campaign_id)
        if not campaign or campaign.deleted_at or campaign.status != CampaignStatus.SENDING:
            return False
        _fail_interrupted(db, campaign.id)
        account = db.get(SmtpAccount, campaign.smtp_account_id) if campaign.smtp_account_id else None
        if not account or account.deleted_at or not account.is_active:
            _pause(db, campaign, "The sender account is missing or disabled. Choose another sender and resume.")
            return False
        quota = account.daily_limit - sent_last_24h(db, account.id)
        if quota <= 0:
            _pause(db, campaign, f"Daily limit of {account.daily_limit} emails reached for {account.from_email}. "
                                 "Resume later, or choose another sender and resume.")
            return False
        claimed = _claim(db, campaign.id, account.id, min(quota, BATCH_SIZE))
        if not claimed:
            _finish_if_done(db, campaign)
            return False
        db.commit()

        try:
            smtp = connect(account)
        except SmtpAccountError as exc:
            _release(db, campaign, claimed)
            account.last_tested_at, account.last_test_ok, account.last_error = datetime.now(UTC), False, str(exc)
            _pause(db, campaign, f"Cannot send from {account.from_email}: {exc}")
            return False

        remaining = list(claimed)
        try:
            while remaining:
                db.refresh(campaign, attribute_names=["status"])
                if campaign.status != CampaignStatus.SENDING:  # paused or cancelled by a user
                    _release(db, campaign, remaining)
                    return False
                if time.monotonic() > deadline:
                    _release(db, campaign, remaining)
                    return True
                recipient = db.get(EmailRecipient, remaining[0])
                rendered = render(campaign.subject_template, campaign.body_template, values_for(recipient))
                msg = build_message(account, to_email=recipient.email, to_name=recipient.name,
                                    subject=rendered.subject, body=rendered.body)
                recipient.attempts += 1
                try:
                    try:
                        send(smtp, msg)
                    except SmtpConnectionLost:
                        quit_smtp(smtp)
                        smtp = connect(account)  # servers often drop long sessions: reconnect once
                        send(smtp, msg)
                    recipient.status, recipient.sent_at, recipient.error = RecipientStatus.SENT, datetime.now(UTC), None
                except SmtpSendError as exc:
                    recipient.status, recipient.error = RecipientStatus.FAILED, str(exc)
                except SmtpAccountError as exc:
                    _release(db, campaign, remaining)
                    _pause(db, campaign, f"Sending from {account.from_email} stopped: {exc}")
                    return False
                recipient.claimed_at = None
                remaining.pop(0)
                campaign.last_activity_at = datetime.now(UTC)
                db.commit()
                if remaining and settings.EMAIL_SEND_DELAY_SECONDS > 0:
                    sleep(settings.EMAIL_SEND_DELAY_SECONDS)
        finally:
            quit_smtp(smtp)

        return not _finish_if_done(db, campaign)
