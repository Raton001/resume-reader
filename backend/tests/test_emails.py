"""Email campaigns: SMTP account import, recipient sheets, templates and background sending (fake SMTP server)."""

import io
import smtplib
from email import message_from_bytes, policy

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

from app.core.config import settings
from app.core.crypto import decrypt_secret
from app.models import SmtpAccount
from app.services.email_templates import render, unknown_placeholders
from tests.conftest import login, make_user

SMTP_HEADERS = ["Label", "Host", "Port", "Security", "Username", "Password", "From Email", "From Name", "Daily Limit"]


def xlsx(headers: list[str], rows: list[list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class FakeSMTP:
    """Stands in for smtplib.SMTP / SMTP_SSL. Class attributes configure behaviour and collect sent mail."""

    sent: list = []
    logins: list = []
    connections = 0
    fail_login = False
    refuse: set[str] = set()
    disconnect_once_after: int | None = None  # drop the connection after this many messages, once

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port = host, port
        FakeSMTP.connections += 1

    @classmethod
    def reset(cls):
        cls.sent, cls.logins, cls.connections = [], [], 0
        cls.fail_login, cls.refuse, cls.disconnect_once_after = False, set(), None

    def starttls(self, context=None):
        return (220, b"ready")

    def login(self, user, password):
        if FakeSMTP.fail_login:
            raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
        FakeSMTP.logins.append((user, password))

    def noop(self):
        return (250, b"OK")

    def send_message(self, msg):
        if FakeSMTP.disconnect_once_after is not None and len(FakeSMTP.sent) == FakeSMTP.disconnect_once_after:
            FakeSMTP.disconnect_once_after = None
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        to = msg["To"].addresses[0].addr_spec
        if to in FakeSMTP.refuse:
            raise smtplib.SMTPRecipientsRefused({to: (550, b"5.1.1 No such user")})
        FakeSMTP.sent.append(message_from_bytes(msg.as_bytes(), policy=policy.default))
        return {}

    def quit(self):
        pass

    def close(self):
        pass


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    FakeSMTP.reset()
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(settings, "EMAIL_SEND_DELAY_SECONDS", 0)
    return FakeSMTP


def import_sender(client, *, daily_limit=500, password="app-pass-123") -> dict:
    data = xlsx(SMTP_HEADERS, [["Team", "smtp.example.com", 587, "STARTTLS", "team@agency.com", password,
                                "team@agency.com", "Talent Team", daily_limit]])
    r = client.post("/api/email/senders/import", files={"file": ("smtp.xlsx", data)})
    assert r.status_code == 200, r.text
    return r.json()["accounts"][0]


RECIPIENT_HEADERS = ["Name", "Email", "Company", "Job Title", "Interview Date"]
RECIPIENTS = [
    ["Nur Aisyah binti Ahmad", "nur@example.com", "Maybank", "Senior Accountant", "2026-12-20"],
    ["Rajesh Kumar", "raj@example.com", "", "Data Analyst", ""],
    ["Tan Wei Ming", "tan@example.com", "Grab", "Engineer", "2026-12-21"],
]


def create_campaign(client, rows=None, headers=None) -> dict:
    data = xlsx(headers or RECIPIENT_HEADERS, rows if rows is not None else RECIPIENTS)
    r = client.post("/api/email/campaigns", files={"file": ("december.xlsx", data)}, data={"name": "December"})
    assert r.status_code == 201, r.text
    return r.json()


def ready_campaign(client, **sender) -> dict:
    account = import_sender(client, **sender)
    camp = create_campaign(client)
    r = client.patch(f"/api/email/campaigns/{camp['id']}", json={
        "smtp_account_id": account["id"],
        "subject_template": "{{ position }} role at {{ company | a leading firm }}",
        "body_template": "Hi {{first_name}},\nWe would like to talk about {{position}} at {{company|a leading firm}}.",
    })
    assert r.status_code == 200, r.text
    return r.json()


# --------------------------------------------------------------------------- templates
def test_render_placeholders_fallbacks_and_header_injection():
    out = render("{{position}} at {{ company | our client }}\nBcc: x@evil.com", "Hi {{first_name}} {{missing}}",
                 {"position": "Analyst", "first_name": "Nur"})
    assert out.subject == "Analyst at our client Bcc: x@evil.com"  # newline removed: no header injection
    assert out.body == "Hi Nur "
    assert out.missing == ["missing"]
    assert unknown_placeholders(["{{ name }} {{interview_date}} {{salary}}"], ["interview_date"]) == ["salary"]


# --------------------------------------------------------------------------- SMTP accounts
def test_import_smtp_accounts_from_excel(client, db):
    data = xlsx(SMTP_HEADERS, [
        ["Team", "smtp.gmail.com", 587, "STARTTLS", "team@agency.com", "secret-1", "team@agency.com", "Team", 300],
        ["", "smtp.office365.com", "", "", "", "secret-2", "hr@agency.com", "", ""],
        ["Bad port", "smtp.x.com", "abc", "", "a@agency.com", "pw", "a@agency.com", "", ""],
        ["No password", "smtp.x.com", 465, "SSL", "b@agency.com", "", "b@agency.com", "", ""],
        ["SSL", "mail.agency.com", 465, "", "c@agency.com", "pw3", "c@agency.com", "", ""],
    ])
    r = client.post("/api/email/senders/import", files={"file": ("smtp.xlsx", data)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["created"], body["updated"]) == (3, 0)
    assert body["errors"] == [{"row": 4, "error": "Invalid port 'abc'"}, {"row": 5, "error": "Missing password"}]
    assert "secret" not in r.text  # passwords are never returned
    by_email = {a["from_email"]: a for a in body["accounts"]}
    assert by_email["hr@agency.com"]["username"] == "hr@agency.com"  # username defaults to the from email
    assert by_email["hr@agency.com"]["port"] == 587 and by_email["hr@agency.com"]["security"] == "starttls"
    assert by_email["c@agency.com"]["security"] == "ssl"  # port 465 implies SSL
    assert by_email["team@agency.com"]["daily_limit"] == 300

    stored = db.scalar(select(SmtpAccount).where(SmtpAccount.from_email == "team@agency.com"))
    assert stored.password_encrypted != "secret-1" and decrypt_secret(stored.password_encrypted) == "secret-1"

    # Re-importing the same host + username updates the account instead of duplicating it.
    again = xlsx(SMTP_HEADERS, [["Team", "SMTP.GMAIL.COM", 587, "tls", "team@agency.com", "secret-new",
                                 "team@agency.com", "Team", 200]])
    r = client.post("/api/email/senders/import", files={"file": ("smtp.xlsx", again)})
    assert (r.json()["created"], r.json()["updated"]) == (0, 1)
    assert len(client.get("/api/email/senders").json()) == 3
    db.expire_all()
    assert decrypt_secret(db.get(SmtpAccount, stored.id).password_encrypted) == "secret-new"


def test_reimport_with_fewer_columns_keeps_existing_settings(client):
    account = import_sender(client, daily_limit=42)
    csv = b"host,username,password\nsmtp.example.com,team@agency.com,new-password\n"
    r = client.post("/api/email/senders/import", files={"file": ("pw.csv", csv)})
    assert r.json()["updated"] == 1
    updated = r.json()["accounts"][0]
    for field in ("label", "port", "security", "from_name", "daily_limit"):
        assert updated[field] == account[field], field


def test_import_smtp_accounts_csv_and_bad_files(client):
    csv = b"host,port,username,password\nsmtp.agency.com,587,ops@agency.com,pw\n"
    r = client.post("/api/email/senders/import", files={"file": ("smtp.csv", csv)})
    assert r.status_code == 200 and r.json()["created"] == 1
    r = client.post("/api/email/senders/import", files={"file": ("smtp.csv", b"server,user\nx,y\n")})
    assert r.status_code == 422 and "password" in r.json()["detail"]
    r = client.post("/api/email/senders/import", files={"file": ("smtp.xls", b"\xd0\xcf\x11\xe0rest")})
    assert r.status_code == 422 and ".xlsx" in r.json()["detail"]


def test_only_admins_manage_smtp_accounts(db, org_admin):
    org, _, admin = org_admin
    _, recruiter = make_user(db, org=org, role="recruiter")
    rc = login(recruiter.email)
    data = xlsx(SMTP_HEADERS, [["T", "smtp.x.com", 587, "", "a@agency.com", "pw", "a@agency.com", "", ""]])
    assert rc.post("/api/email/senders/import", files={"file": ("s.xlsx", data)}).status_code == 403
    account = import_sender(admin)
    assert rc.post(f"/api/email/senders/{account['id']}/test").status_code == 403
    assert rc.get("/api/email/senders").status_code == 200  # recruiters can pick a sender


def test_smtp_connection_test(client, fake_smtp):
    account = import_sender(client, password="pw-1")
    r = client.post(f"/api/email/senders/{account['id']}/test").json()
    assert r["ok"] is True and r["account"]["last_test_ok"] is True
    assert fake_smtp.logins == [("team@agency.com", "pw-1")]
    fake_smtp.fail_login = True
    r = client.post(f"/api/email/senders/{account['id']}/test").json()
    assert r["ok"] is False and "Login rejected" in r["error"]


# --------------------------------------------------------------------------- campaigns
def test_create_campaign_from_recipient_sheet(client):
    rows = RECIPIENTS + [["Bad", "not-an-email", "", "", ""], ["Dup", "NUR@example.com", "", "", ""],
                         ["Blank", "", "X", "", ""]]
    camp = create_campaign(client, rows=rows)
    assert camp["name"] == "December" and camp["status"] == "draft"
    assert camp["columns"] == ["name", "email", "company", "job_title", "interview_date"]
    assert camp["counts"]["pending"] == 3 and camp["counts"]["skipped"] == 3 and camp["counts"]["total"] == 6
    skipped = client.get(f"/api/email/campaigns/{camp['id']}/recipients", params={"status": "skipped"}).json()
    assert [(r["row_number"], r["error"]) for r in skipped["items"]] == [
        (5, "Invalid email address"), (6, "Duplicate email in this file"), (7, "No email address")]
    pending = client.get(f"/api/email/campaigns/{camp['id']}/recipients", params={"status": "pending"}).json()
    assert pending["items"][0]["position"] == "Senior Accountant"  # "Job Title" column -> position


def test_create_campaign_requires_email_column(client):
    data = xlsx(["Name", "Company"], [["A", "B"]])
    r = client.post("/api/email/campaigns", files={"file": ("x.xlsx", data)})
    assert r.status_code == 422 and "email" in r.json()["detail"].lower()


def test_preview_renders_recipient_and_flags_unknown_placeholders(client):
    camp = create_campaign(client)
    body = {"subject_template": "{{position}} at {{company | a leading firm}}",
            "body_template": "Hi {{first_name}}, interview on {{interview_date}}. {{salary}}", "index": 1}
    r = client.post(f"/api/email/campaigns/{camp['id']}/preview", json=body).json()
    assert r["to_email"] == "raj@example.com" and r["total"] == 3 and r["row_number"] == 3
    assert r["subject"] == "Data Analyst at a leading firm"
    assert r["body"].startswith("Hi Rajesh, interview on .")
    assert r["unknown"] == ["salary"] and r["missing"] == ["interview_date"]


def test_send_campaign_end_to_end(client, fake_smtp):
    camp = ready_campaign(client)
    r = client.post(f"/api/email/campaigns/{camp['id']}/start")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed" and r.json()["counts"]["sent"] == 3

    assert len(fake_smtp.sent) == 3 and fake_smtp.connections == 1  # one connection for the whole batch
    first = fake_smtp.sent[0]
    assert first["To"] == "Nur Aisyah binti Ahmad <nur@example.com>"
    assert first["From"] == "Talent Team <team@agency.com>"
    assert first["Subject"] == "Senior Accountant role at Maybank"
    assert first.get_content().startswith("Hi Nur,\nWe would like to talk about Senior Accountant at Maybank.")
    assert fake_smtp.sent[1]["Subject"] == "Data Analyst role at a leading firm"  # empty company -> fallback

    # Finished campaigns cannot be edited or restarted.
    assert client.patch(f"/api/email/campaigns/{camp['id']}", json={"name": "x"}).status_code == 409
    assert client.post(f"/api/email/campaigns/{camp['id']}/start").status_code == 409


def test_start_validates_campaign(client):
    camp = create_campaign(client)
    r = client.post(f"/api/email/campaigns/{camp['id']}/start")
    assert r.status_code == 422 and "sender" in r.json()["detail"]
    account = import_sender(client)
    client.patch(f"/api/email/campaigns/{camp['id']}",
                 json={"smtp_account_id": account["id"], "body_template": "Hi {{nickname}}"})
    r = client.post(f"/api/email/campaigns/{camp['id']}/start")
    assert r.status_code == 422 and "{{nickname}}" in r.json()["detail"]


def test_daily_limit_pauses_campaign(client, fake_smtp):
    camp = ready_campaign(client, daily_limit=2)
    r = client.post(f"/api/email/campaigns/{camp['id']}/start").json()
    assert r["status"] == "paused" and "Daily limit of 2" in r["status_reason"]
    assert r["counts"]["sent"] == 2 and r["counts"]["pending"] == 1
    senders = client.get("/api/email/senders").json()
    assert senders[0]["sent_last_24h"] == 2


def test_login_failure_pauses_without_losing_recipients(client, fake_smtp):
    camp = ready_campaign(client)
    fake_smtp.fail_login = True
    r = client.post(f"/api/email/campaigns/{camp['id']}/start").json()
    assert r["status"] == "paused" and "Login rejected" in r["status_reason"]
    assert r["counts"]["pending"] == 3 and r["counts"]["sending"] == 0
    assert client.get("/api/email/senders").json()[0]["last_test_ok"] is False

    fake_smtp.fail_login = False  # e.g. password fixed by re-importing
    r = client.post(f"/api/email/campaigns/{camp['id']}/start").json()
    assert r["status"] == "completed" and r["counts"]["sent"] == 3


def test_refused_recipient_fails_and_can_be_retried(client, fake_smtp):
    camp = ready_campaign(client)
    fake_smtp.refuse = {"raj@example.com"}
    r = client.post(f"/api/email/campaigns/{camp['id']}/start").json()
    assert r["status"] == "completed" and r["counts"]["sent"] == 2 and r["counts"]["failed"] == 1
    failed = client.get(f"/api/email/campaigns/{camp['id']}/recipients", params={"status": "failed"}).json()
    assert "550" in failed["items"][0]["error"]

    fake_smtp.refuse = set()
    r = client.post(f"/api/email/campaigns/{camp['id']}/retry-failed").json()
    assert r["status"] == "completed" and r["counts"]["sent"] == 3 and r["counts"]["failed"] == 0


def test_dropped_connection_reconnects_and_continues(client, fake_smtp):
    camp = ready_campaign(client)
    fake_smtp.disconnect_once_after = 1
    r = client.post(f"/api/email/campaigns/{camp['id']}/start").json()
    assert r["status"] == "completed" and r["counts"]["sent"] == 3
    assert fake_smtp.connections == 2 and len(fake_smtp.sent) == 3  # nobody emailed twice


def test_cancel_skips_pending_and_disabling_sender_pauses(client, db):
    camp = ready_campaign(client)
    r = client.post(f"/api/email/campaigns/{camp['id']}/cancel").json()
    assert r["status"] == "cancelled" and r["counts"]["skipped"] == 3

    camp2 = ready_campaign(client)
    from app.models import EmailCampaign
    db.get(EmailCampaign, camp2["id"]).status = "sending"  # as if a worker were mid-campaign
    db.commit()
    client.patch(f"/api/email/senders/{camp2['smtp_account_id']}", json={"is_active": False})
    r = client.get(f"/api/email/campaigns/{camp2['id']}").json()
    assert r["status"] == "paused" and "disabled" in r["status_reason"]


def test_test_send_goes_to_current_user(client, org_admin, fake_smtp):
    camp = ready_campaign(client)
    r = client.post(f"/api/email/campaigns/{camp['id']}/test-send", json={"index": 2})
    assert r.status_code == 200, r.text
    msg = fake_smtp.sent[0]
    assert msg["To"].addresses[0].addr_spec == org_admin[1].email
    assert msg["Subject"] == "[TEST] Engineer role at Grab"
    fake_smtp.fail_login = True
    r = client.post(f"/api/email/campaigns/{camp['id']}/test-send", json={})
    assert r.status_code == 502 and "Login rejected" in r.json()["detail"]


def test_campaigns_and_senders_are_isolated_between_organizations(client, db):
    camp = ready_campaign(client)
    _, other_user = make_user(db, org_name="Other Agency")
    other = login(other_user.email)
    assert other.get(f"/api/email/campaigns/{camp['id']}").status_code == 404
    assert other.get(f"/api/email/campaigns/{camp['id']}/recipients").status_code == 404
    assert other.get("/api/email/campaigns").json()["total"] == 0
    assert other.get("/api/email/senders").json() == []
    other_camp = create_campaign(other)
    r = other.patch(f"/api/email/campaigns/{other_camp['id']}", json={"smtp_account_id": camp["smtp_account_id"]})
    assert r.status_code == 404  # cannot borrow another organisation's sender


def test_templates_download(client):
    for path, first_header in (("/api/email/senders/template", "Label"), ("/api/email/campaigns/template", "Name")):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxml")
        ws = load_workbook(io.BytesIO(r.content)).active
        assert ws["A1"].value == first_header
