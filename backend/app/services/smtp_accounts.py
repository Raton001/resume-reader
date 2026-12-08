"""SMTP sender accounts: bulk import from a spreadsheet, connection tests and message delivery."""

import smtplib
import socket
import ssl
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.crypto import decrypt_secret, encrypt_secret
from app.models import EmailRecipient, SmtpAccount
from app.models.enums import RecipientStatus, SmtpSecurity
from app.services.spreadsheet import Table, find_column, pick

# Accepted column headings (after normalisation: lower case, non-alphanumerics -> "_").
COL_HOST = ("host", "smtp_host", "smtp_server", "server", "smtp")
COL_PORT = ("port", "smtp_port")
COL_USERNAME = ("username", "user", "user_name", "login", "smtp_username", "smtp_user", "account")
COL_PASSWORD = ("password", "pass", "smtp_password", "app_password", "pwd")
COL_FROM_EMAIL = ("from_email", "sender_email", "from_address", "from", "email", "email_address", "sender")
COL_FROM_NAME = ("from_name", "sender_name", "display_name", "name")
COL_SECURITY = ("security", "encryption", "tls", "ssl", "secure", "connection")
COL_LABEL = ("label", "account_name", "nickname", "description")
COL_DAILY_LIMIT = ("daily_limit", "limit", "max_per_day", "emails_per_day", "per_day")
COL_REPLY_TO = ("reply_to", "replyto")

SECURITY_VALUES = {
    "starttls": SmtpSecurity.STARTTLS, "tls": SmtpSecurity.STARTTLS, "start_tls": SmtpSecurity.STARTTLS,
    "ssl": SmtpSecurity.SSL, "ssl_tls": SmtpSecurity.SSL, "ssl/tls": SmtpSecurity.SSL, "implicit": SmtpSecurity.SSL,
    "smtps": SmtpSecurity.SSL, "none": SmtpSecurity.NONE, "plain": SmtpSecurity.NONE, "no": SmtpSecurity.NONE,
    "false": SmtpSecurity.NONE, "off": SmtpSecurity.NONE,
}


class SmtpSendError(Exception):
    """Delivery to one recipient failed; other recipients may still succeed."""


class SmtpAccountError(Exception):
    """The account itself is unusable (login refused, server unreachable): stop sending from it."""


class SmtpConnectionLost(SmtpAccountError):
    """The server dropped the connection mid-session (common after N messages); reconnecting may help."""


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    errors: list[dict] = field(default_factory=list)  # {"row": n, "error": "..."}
    accounts: list[SmtpAccount] = field(default_factory=list)


def _valid_email(value: str) -> str | None:
    try:
        return validate_email(value, check_deliverability=False).normalized
    except EmailNotValidError:
        return None


def _parse_security(raw: str, port: int) -> SmtpSecurity | None:
    if not raw:
        return SmtpSecurity.SSL if port == 465 else SmtpSecurity.STARTTLS
    key = raw.strip().lower().replace(" ", "_")
    if key in ("yes", "true", "1"):
        return SmtpSecurity.SSL if port == 465 else SmtpSecurity.STARTTLS
    return SECURITY_VALUES.get(key)


def missing_smtp_columns(table: Table) -> list[str]:
    required = {"host": COL_HOST, "password": COL_PASSWORD}
    missing = [name for name, aliases in required.items() if not find_column(table.headers, aliases)]
    if not find_column(table.headers, COL_USERNAME) and not find_column(table.headers, COL_FROM_EMAIL):
        missing.append("username or from_email")
    return missing


def import_accounts(db: Session, *, org_id: uuid.UUID, user_id: uuid.UUID, table: Table) -> ImportResult:
    """Create or update (same host + username) one account per row. Rows with errors are skipped."""
    result = ImportResult()
    seen: set[tuple[str, str]] = set()
    for row_number, row in table.rows:
        host = pick(row, COL_HOST).strip().lower()
        username = pick(row, COL_USERNAME).strip()
        password = pick(row, COL_PASSWORD)
        from_email_raw = pick(row, COL_FROM_EMAIL).strip() or (username if "@" in username else "")
        username = username or from_email_raw
        port_raw = pick(row, COL_PORT).strip()

        def err(msg: str, row_number: int = row_number) -> None:
            result.errors.append({"row": row_number, "error": msg})

        if not host:
            err("Missing SMTP host")
            continue
        if any(c in host for c in " /:@") or len(host) > 255:
            err(f"Invalid SMTP host '{host}'")
            continue
        try:
            port = int(port_raw) if port_raw else None
        except ValueError:
            err(f"Invalid port '{port_raw}'")
            continue
        if port is not None and not 1 <= port <= 65535:
            err(f"Invalid port '{port_raw}'")
            continue
        if not username:
            err("Missing username / from email")
            continue
        if not password:
            err("Missing password")
            continue
        from_email = _valid_email(from_email_raw)
        if not from_email:
            err(f"Invalid from email '{from_email_raw}'" if from_email_raw else "Missing from email")
            continue
        security_raw = pick(row, COL_SECURITY)
        security = _parse_security(security_raw, port or 587)
        if security is None:
            err(f"Unknown security '{security_raw}' (use STARTTLS, SSL or none)")
            continue
        limit_raw = pick(row, COL_DAILY_LIMIT).strip()
        try:
            daily_limit = int(float(limit_raw)) if limit_raw else None
        except ValueError:
            err(f"Invalid daily limit '{limit_raw}'")
            continue
        if daily_limit is not None and daily_limit < 1:
            err("Daily limit must be at least 1")
            continue
        reply_to_raw = pick(row, COL_REPLY_TO).strip()
        reply_to = _valid_email(reply_to_raw) if reply_to_raw else None
        if reply_to_raw and not reply_to:
            err(f"Invalid reply-to '{reply_to_raw}'")
            continue
        key = (host, username.lower())
        if key in seen:
            err(f"Duplicate of an earlier row ({username} @ {host})")
            continue
        seen.add(key)

        values = dict(host=host, username=username[:320], password_encrypted=encrypt_secret(password),
                      from_email=from_email)
        # Optional columns: an empty cell keeps the existing value when updating, or gets a default when creating.
        optional = dict(
            label=pick(row, COL_LABEL).strip()[:200] or None,
            port=port,
            security=security if (security_raw or port) else None,
            from_name=pick(row, COL_FROM_NAME).strip()[:200] or None,
            reply_to=reply_to,
            daily_limit=daily_limit,
        )
        given = {k: v for k, v in optional.items() if v is not None}
        account = db.scalar(select(SmtpAccount).where(
            SmtpAccount.organization_id == org_id, SmtpAccount.deleted_at.is_(None),
            func.lower(SmtpAccount.host) == host, func.lower(SmtpAccount.username) == username.lower(),
        ))
        if account:
            for k, v in {**values, **given}.items():
                setattr(account, k, v)
            # New credentials: the previous test result no longer applies.
            account.last_tested_at = account.last_test_ok = account.last_error = None
            result.updated += 1
        else:
            defaults = dict(label=from_email[:200], port=587, security=security,
                            daily_limit=settings.EMAIL_DEFAULT_DAILY_LIMIT)
            account = SmtpAccount(id=uuid.uuid4(), organization_id=org_id, created_by_id=user_id,
                                  **{**defaults, **values, **given})
            db.add(account)
            result.created += 1
        result.accounts.append(account)
    db.flush()
    return result


def sent_last_24h(db: Session, account_id: uuid.UUID) -> int:
    since = datetime.now(UTC) - timedelta(hours=24)
    return db.scalar(select(func.count()).select_from(EmailRecipient).where(
        EmailRecipient.smtp_account_id == account_id,
        EmailRecipient.status == RecipientStatus.SENT,
        EmailRecipient.sent_at >= since,
    )) or 0


def sent_counts_last_24h(db: Session, account_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not account_ids:
        return {}
    since = datetime.now(UTC) - timedelta(hours=24)
    rows = db.execute(select(EmailRecipient.smtp_account_id, func.count()).where(
        EmailRecipient.smtp_account_id.in_(account_ids),
        EmailRecipient.status == RecipientStatus.SENT,
        EmailRecipient.sent_at >= since,
    ).group_by(EmailRecipient.smtp_account_id)).all()
    return dict(rows)


# --------------------------------------------------------------------------- delivery
def _short(exc: BaseException) -> str:
    if isinstance(exc, smtplib.SMTPResponseException):
        msg = exc.smtp_error.decode(errors="replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
        return f"{exc.smtp_code} {msg}"[:300]
    return (f"{exc.__class__.__name__}: {exc}" if str(exc) else exc.__class__.__name__)[:300]


def connect(account: SmtpAccount) -> smtplib.SMTP:
    """Open an authenticated connection. Raises SmtpAccountError with a user-readable reason."""
    timeout = settings.EMAIL_SMTP_TIMEOUT_SECONDS
    context = ssl.create_default_context()
    try:
        password = decrypt_secret(account.password_encrypted)
    except Exception as exc:
        raise SmtpAccountError("Stored password cannot be decrypted; re-import this account") from exc
    try:
        if account.security == SmtpSecurity.SSL:
            smtp = smtplib.SMTP_SSL(account.host, account.port, timeout=timeout, context=context)
        else:
            smtp = smtplib.SMTP(account.host, account.port, timeout=timeout)
            if account.security == SmtpSecurity.STARTTLS:
                smtp.starttls(context=context)
        try:
            smtp.login(account.username, password)
        except smtplib.SMTPNotSupportedError:
            pass  # server without AUTH (e.g. an internal relay)
        return smtp
    except smtplib.SMTPAuthenticationError as exc:
        raise SmtpAccountError(f"Login rejected: {_short(exc)}") from exc
    except socket.gaierror as exc:
        raise SmtpAccountError(f"Unknown SMTP host '{account.host}'") from exc
    except ssl.SSLError as exc:
        raise SmtpAccountError(f"TLS error ({_short(exc)}). Check the port and security setting "
                               "(465 = SSL, 587 = STARTTLS)") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise SmtpAccountError(f"Cannot connect to {account.host}:{account.port}: {_short(exc)}") from exc


def test_account(db: Session, account: SmtpAccount) -> tuple[bool, str | None]:
    """Connect and log in without sending anything; the result is stored on the account."""
    try:
        smtp = connect(account)
        try:
            smtp.noop()
        finally:
            _quit(smtp)
        ok, error = True, None
    except SmtpAccountError as exc:
        ok, error = False, str(exc)
    account.last_tested_at, account.last_test_ok, account.last_error = datetime.now(UTC), ok, error
    return ok, error


def _quit(smtp: smtplib.SMTP) -> None:
    try:
        smtp.quit()
    except (smtplib.SMTPException, OSError):
        smtp.close()


def build_message(account: SmtpAccount, *, to_email: str, to_name: str | None, subject: str, body: str) -> EmailMessage:
    msg = EmailMessage()
    sender_domain = account.from_email.rsplit("@", 1)[-1]
    msg["From"] = Address(display_name=_one_line(account.from_name or ""), addr_spec=account.from_email)
    msg["To"] = Address(display_name=_one_line(to_name or ""), addr_spec=to_email)
    if account.reply_to:
        msg["Reply-To"] = account.reply_to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=sender_domain)
    msg.set_content(body)
    return msg


def _one_line(value: str) -> str:
    return " ".join(value.split())[:200]


def send(smtp: smtplib.SMTP, msg: EmailMessage) -> None:
    """Send one message on an open connection.

    Raises SmtpSendError when only this recipient failed, SmtpAccountError when the connection is gone.
    """
    try:
        refused = smtp.send_message(msg)
    except smtplib.SMTPRecipientsRefused as exc:
        reason = next(iter(exc.recipients.values()), (0, b""))
        raise SmtpSendError(f"Recipient refused: {reason[0]} {reason[1].decode(errors='replace') if isinstance(reason[1], bytes) else reason[1]}"[:300]) from exc
    except (smtplib.SMTPDataError, smtplib.SMTPHeloError) as exc:
        if 400 <= exc.smtp_code < 500:  # temporary (often rate limiting): stop this account for now
            raise SmtpAccountError(f"Server temporarily refused messages: {_short(exc)}") from exc
        raise SmtpSendError(f"Message rejected: {_short(exc)}") from exc
    except smtplib.SMTPSenderRefused as exc:
        raise SmtpAccountError(f"Sender address refused: {_short(exc)}") from exc
    except (smtplib.SMTPServerDisconnected, OSError) as exc:
        raise SmtpConnectionLost(f"Connection lost: {_short(exc)}") from exc
    except smtplib.SMTPException as exc:
        raise SmtpAccountError(f"SMTP error: {_short(exc)}") from exc
    if refused:
        code, text = next(iter(refused.values()))
        raise SmtpSendError(f"Recipient refused: {code} {text.decode(errors='replace') if isinstance(text, bytes) else text}"[:300])


def send_single(account: SmtpAccount, msg: EmailMessage) -> None:
    smtp = connect(account)
    try:
        send(smtp, msg)
    finally:
        _quit(smtp)
