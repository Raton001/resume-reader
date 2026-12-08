# ResumeExtractor

Bulk resume extraction & candidate management. Upload hundreds or thousands of resumes — individually or as
ZIP/RAR archives — and ResumeExtractor extracts each candidate's **name, email, and phone number**, stores them in
PostgreSQL, flags low-confidence results and duplicates for review, and exports clean, formatted **Excel** workbooks.
**Email Campaigns** then sends a personalised email (name, company, job position…) to every row of an uploaded
spreadsheet, from SMTP sender accounts that are themselves imported from Excel.

| | |
|---|---|
| **Frontend** | Next.js 16 (App Router, Cache Components) · TypeScript · Tailwind CSS 4 · shadcn/ui · TanStack Query · React Hook Form · Zod |
| **Backend** | Python 3.13 · FastAPI · SQLAlchemy 2 · Pydantic 2 · Alembic |
| **Workers** | Celery 5 + Redis (separate `archives`, `resumes`, `emails`, `maintenance` queues; Celery Beat for scheduled jobs) |
| **Database** | PostgreSQL 17 (with `pg_trgm` for fast search) |
| **Parsing** | PyMuPDF (PDF), python-docx (DOCX), pure-Python Word 97 reader + `antiword` fallback (DOC), charset-normalizer (TXT), `phonenumbers`, `email-validator` |
| **Archives** | `zipfile`, `rarfile` (with `unar`/`bsdtar` in the image) |
| **Export / spreadsheets** | OpenPyXL (Excel export, recipients and SMTP-account imports) |
| **Email** | `smtplib` (STARTTLS / SSL), sender passwords encrypted with Fernet (`cryptography`) |
| **AI (optional)** | Pluggable provider interface; OpenAI(-compatible) implementation included |

> **Installing on another laptop (Windows or Mac)?** Follow the step-by-step [INSTALL.md](INSTALL.md)
> (also available as [ResumeExtractor_Installation_Guide.pdf](ResumeExtractor_Installation_Guide.pdf)).
>
> **Sending emails to candidates?** See the [Email Campaigns user guide](docs/EMAIL_CAMPAIGNS.md).

---

## Quick start (Docker)

Requirements: Docker with Compose v2.

```bash
cp .env.example .env
# Edit .env and set at least:
#   POSTGRES_PASSWORD, SECRET_KEY, INITIAL_ADMIN_EMAIL, INITIAL_ADMIN_PASSWORD
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # → SECRET_KEY

docker compose up -d --build
```

Open **http://localhost:3000** and sign in with `INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD`.
The first super admin and organization are created automatically on first start (only when the database has
no users). Database migrations run automatically when the `backend` container starts.

Try it with the fictional sample resumes in [`samples/`](samples/README.md): upload `resumes_january.zip`,
`resumes_february.rar` and everything in `samples/individual/`.

| Service | Purpose | Port |
|---|---|---|
| `frontend` | Next.js app; proxies `/api/*` to the backend (same origin) | `3000` |
| `backend` | FastAPI (runs `alembic upgrade head` on start) | internal `8000` |
| `worker` | Celery worker (archive extraction, resume processing, email sending) | — |
| `beat` | Celery Beat (temp cleanup, stale-job recovery, retention) | — |
| `postgres` | PostgreSQL 17 | `127.0.0.1:5434` |
| `redis` | Broker / rate limiting | `127.0.0.1:6380` |
| `clamav` | Optional malware scanner (`--profile clamav`) | internal `3310` |

Interactive API docs: **http://localhost:3000/api/docs** (Swagger) and `/api/redoc`.

---

## Local development (without containerizing the app)

```bash
# 1. Infrastructure only
docker compose up -d postgres redis

# 2. Backend  (uses backend/.env — see .env.example; DATABASE_URL must point at localhost:5434)
cd backend
python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8000
.venv/bin/celery -A app.workers.celery_app worker -Q archives,resumes,emails,maintenance -l INFO   # another terminal
.venv/bin/celery -A app.workers.celery_app beat -l INFO                                    # optional

# 3. Frontend
cd frontend
npm install
npm run dev            # http://localhost:3000 — proxies /api to BACKEND_INTERNAL_URL (default http://localhost:8000)
```

Create additional organizations/admins with the CLI (prompts for the password):

```bash
python -m app.cli create-admin --org "Acme Recruiting" --email admin@acme.example --name "Jane Admin"
python -m app.cli run-retention      # apply retention policies immediately
```

`make help` lists shortcuts for the common commands.

---

## Testing

The backend suite (152 tests) runs against a real PostgreSQL database (`resumeextractor_test`, created
automatically on the compose Postgres) with Celery in eager mode. Migrations are applied from scratch at the
start of every run, so the Alembic migrations are tested too.

```bash
docker compose up -d postgres
cd backend && .venv/bin/pytest            # or: make test
.venv/bin/ruff check app tests            # lint
cd ../frontend && npx tsc --noEmit && npm run lint && npm run build
```

| Area | File |
|---|---|
| PDF / DOCX / DOC / TXT extraction, normalization | `tests/test_extraction.py` |
| Email, phone (international), name, location extraction; AI fallback & hallucination rejection | `tests/test_parsing.py` |
| ZIP, RAR, nested archives, depth/size/count limits, zip bombs, ZIP-slip, symlinks, invalid files | `tests/test_archives.py` |
| Upload → processing → candidates; large archive (150 resumes); search/filter/sort/paginate; edit/delete/download | `tests/test_api_flow.py` |
| Authentication, sessions, CSRF, bearer tokens, password reset, rate limiting, RBAC | `tests/test_auth.py` |
| Organization-level data isolation | `tests/test_isolation.py` |
| Duplicate detection, merge, keep-separate | `tests/test_duplicates.py` |
| Excel export scopes & formatting, formula-injection safety | `tests/test_excel.py` |
| Security headers, body limits, spoofed content, traversal, SQLi, XSS, malware hook, audit log | `tests/test_security.py` |
| Duplicate-job prevention, retries, stale recovery, cancellation, retention, AI toggle | `tests/test_processing.py` |
| SMTP-account import & re-import, encryption, templates & fallbacks, campaigns, daily limits, pause/resume/cancel, failed & interrupted sends, retries | `tests/test_emails.py` |

Test fixtures generate genuine files in every format (`tests/factory.py`), including real Word 97 `.doc` files
(via a minimal OLE2 writer) and RAR archives, so the suite needs no external tools.
`python backend/scripts/generate_samples.py` regenerates `samples/`.

---

## How extraction works

1. **Validation** — extension *and* content signature must agree (`%PDF`, OLE2, DOCX package parts, ZIP/RAR
   magic, text heuristics). Mismatches are rejected; unsupported files are ignored and logged.
2. **Archive expansion** (background) — entries are streamed to random filenames in a private temp directory
   (never using member paths), recursively up to `ARCHIVE_MAX_DEPTH`.
3. **Text extraction** — PyMuPDF (plus font size/bold layout hints from page 1), python-docx (body, tables,
   text boxes, headers, styles), Word 97 piece-table reader (with `antiword` fallback) and charset detection.
   Scanned PDFs without a text layer fail with a clear "OCR not enabled" message.
4. **Section detection** — headings such as *References/Referees*, *Experience*, *Contact* are recognized so
   referee, employer and recruiter details are penalized or excluded.
5. **Field extraction** —
   * **Email**: regex + syntax validation (`email-validator`, no deliverability check); role addresses
     (`hr@`, `careers@`…) and referee emails are not chosen.
   * **Phone**: Google `libphonenumber` matcher with the organization's default region; candidates scored by
     position, labels (mobile/phone vs fax/office), number type and section. Stored as E.164 + country code.
     The first number is never assumed to be the candidate's.
   * **Name**: combined signals — explicit `Name:` labels, largest font / Title style / bold text on top,
     header position, agreement with the email local part. Company names, job titles, headings and places are
     rejected. ALL-CAPS names are title-cased.
   * **Location**: labeled address/location fields, then a gazetteer of countries, Malaysian states and major cities.
6. **AI fallback (optional)** — only when a required field is missing or below `AI_FALLBACK_THRESHOLD`.
   Every AI value is **verified against the resume text** (name must appear verbatim, email must be one of the
   addresses present, phone digits must appear); anything else is rejected. Resume text is passed as untrusted data.
7. **Confidence & status** — per-field confidences (stored in `field_confidence`) and a weighted overall score.
   Missing or low-confidence required fields → **Needs Review** with human-readable notes. Values are never
   invented: anything not found is `null`. "Valid format" never means "verified".
8. **Duplicates** — matched on normalized email or E.164 phone within the organization; pairs are queued for
   review. Merging is always a user action; merged records are soft-deleted and their source resumes move to
   the surviving record.

### Processing statuses

`Uploaded → Queued → Processing → Completed | Needs Review | Failed` (plus `Cancelled`).
Jobs are claimed atomically (`UPDATE … WHERE status IN (queued) RETURNING`), so a task delivered twice is
processed once. Transient errors (DB, AI timeouts/429/5xx, scanner unavailable) are retried with exponential
backoff up to `TASK_MAX_RETRIES`, then marked Failed — files never stay stuck. A Beat job re-dispatches work
orphaned by a crashed worker or lost broker messages.

---

## Email campaigns

Send one personalised email to every person in a spreadsheet. Step-by-step instructions for end users:
**[docs/EMAIL_CAMPAIGNS.md](docs/EMAIL_CAMPAIGNS.md)**.

1. **Email Senders** *(admins)* — download the Excel template, fill in one row per mailbox (Host, Port, Security,
   Username, Password, From Email, From Name, Reply To, Daily Limit) and import it. **Test** checks the login
   without sending. Re-importing the same Host + Username updates the account; empty optional cells keep the
   current values.
2. **Email Campaigns** — upload a recipients `.xlsx`/`.csv` (only an Email column is required; Name, Company,
   Position and any other column become placeholders). Invalid and duplicate addresses are skipped.
3. Pick the sender, write the subject and body with placeholders such as `{{name}}`, `{{first_name}}`,
   `{{company}}`, `{{position}}`, `{{interview_date}}`, with fallbacks for empty cells: `{{ company | our client }}`.
   Edits autosave; the preview renders the email for any recipient; **Send test to me** emails it to the signed-in
   user with a `[TEST]` subject.
4. **Start sending** — the `emails` worker queue sends one message at a time (`EMAIL_SEND_DELAY_SECONDS`), and
   the campaign can be paused, resumed, cancelled, or have failed recipients retried.

How sending behaves:

* **Daily limit per sender** (rolling 24 h). When it is reached, or the server rejects the login, or the sender is
  disabled, the campaign **pauses itself** with the reason; unsent recipients continue on resume.
* **Never emailed twice automatically.** Recipients are claimed with `FOR UPDATE SKIP LOCKED`; if a worker dies
  mid-send, that recipient is marked failed ("delivery unknown") rather than resent. A Beat job re-dispatches
  campaigns whose worker disappeared.
* **No template engine**: placeholders are plain substitutions (no code execution from templates), and line breaks
  are stripped from subjects to prevent header injection.

Before real use:

* **You need a real SMTP mailbox.** Gmail / Google Workspace: `smtp.gmail.com`, port 587, STARTTLS and a Google
  *app password*. Microsoft 365: `smtp.office365.com`, 587, STARTTLS (SMTP AUTH must be enabled for the mailbox).
* **Set daily limits below the provider's** (Gmail ≈ 500/day personal, ≈ 2,000/day Workspace), or the provider
  may block the account.
* **"Send test to me" goes to the signed-in user's email.** The bootstrap admin often has a placeholder address
  (e.g. `admin@example.com`); create a user with your real address under **User Management** to receive tests.
* **Keep `SECRET_KEY` stable.** Sender passwords are encrypted with a key derived from it; changing it means
  re-importing every sender account (the passwords become unreadable and sending fails with a clear error).
* **Delete test sender accounts and campaigns** (e.g. ones pointing at a local Mailpit) before going live.
* **No unsubscribe link is added.** For bulk outreach, PDPA and anti-spam rules may expect an opt-out; include
  one in the message body (e.g. "reply 'no thanks' and I won't contact you again").

Current limits (by design): plain-text emails only (no HTML or attachments), no scheduled sending, one sender
account per campaign (switchable while paused), up to `EMAIL_MAX_RECIPIENTS` (5,000) rows and
`EMAIL_MAX_SPREADSHEET_MB` (10 MB) per spreadsheet.

**Trying it locally without sending real email:** run [Mailpit](https://mailpit.axllent.org) on the compose
network and import a sender with Host `re-mailpit`, Port `1025`, Security `NONE` and any username/password. Every
email is caught at http://localhost:8025 instead of being delivered.

```bash
docker run -d --rm --name re-mailpit --network resumeextractor_default -p 127.0.0.1:8025:8025 \
  -e MP_SMTP_AUTH_ACCEPT_ANY=1 -e MP_SMTP_AUTH_ALLOW_INSECURE=1 axllent/mailpit
docker stop re-mailpit   # when done
```

---

## Security & data protection

* **Auth**: Argon2 password hashing; JWT sessions bound to a server-side `user_sessions` row (revocable:
  logout, logout-all, password change/reset, deactivation). httpOnly + SameSite cookies for the browser;
  bearer tokens (`POST /api/auth/token`) for API clients.
* **CSRF**: double-submit token (HMAC of the session id) required on every state-changing cookie request.
* **RBAC**: Recruiter (upload, review, edit, merge, export) < Admin (delete, users, org settings) <
  Super Admin (retention policy, audit log, manage admins). At least one active super admin is enforced.
* **Tenant isolation**: every tenant table has `organization_id`; every query filters on the caller's
  organization; foreign IDs return 404 (covered by `tests/test_isolation.py`).
* **Uploads**: size limits (per resume, per archive, per request body), magic-byte validation, ZIP-slip and
  symlink rejection, zip-bomb limits (ratio, total bytes, entry count, depth), filename sanitization,
  malware-scan hook (ClamAV via `MALWARE_SCANNER=clamav`).
* **Storage**: random keys outside any web root, `0700`/`0600` permissions, downloads only through
  authenticated, org-scoped endpoints with `Content-Disposition: attachment` and `nosniff`.
* **Web**: strict security headers/CSP on both the app and API, `no-store` on API responses, React escaping,
  parameterized SQL (SQLAlchemy) with escaped `LIKE` patterns, Excel formula-injection neutralization.
* **Rate limiting**: Redis fixed-window limits on login (per IP and per account), password reset, uploads and
  overall API usage per user.
* **Audit log**: sign-ins/failures, uploads, resume-text views, resume downloads, edits, deletes, merges,
  exports, user and settings changes — without storing candidate contact data in the log.
* **Secrets**: only from environment variables; production refuses to start without a strong `SECRET_KEY` and
  `COOKIE_SECURE=true`. SMTP sender passwords are stored encrypted (Fernet, key derived from `SECRET_KEY`),
  are never returned by the API, and are erased when the sender is deleted.

### Personal data (PDPA)

Resumes are personal data. ResumeExtractor is designed to support obligations under laws such as Malaysia's
Personal Data Protection Act 2010:

* Uploaders must confirm they are authorized to process the resumes (consent recorded per batch) and see the
  organization's configurable **privacy notice**.
* **Retention**: super admins set a retention period; a nightly job permanently deletes candidates, resume
  files and batches older than it. Deleted records are purged after 30 days; Excel exports expire after
  `EXPORT_RETENTION_DAYS`; bulk archives are deleted once their resumes are extracted; temp files are cleaned
  every 15 minutes.
* **Access & correction**: candidate records can be viewed, corrected and deleted by authorized staff.
* **Minimization in logs**: processing and audit logs record metadata, not contact details.

This software helps you implement controls; it is not legal advice. Review your own obligations.

---

## Deployment

1. Provision PostgreSQL, Redis and persistent storage for `/data/storage` (shared by `backend` and `worker`).
2. Set production environment variables:
   `ENVIRONMENT=production`, strong `SECRET_KEY`, `COOKIE_SECURE=true`, `FRONTEND_URL=https://your-domain`,
   `CORS_ORIGINS=https://your-domain`, SMTP settings (password reset), and optionally `AI_PROVIDER`/`OPENAI_API_KEY`
   and `MALWARE_SCANNER=clamav`. Keep `SECRET_KEY` the same across redeploys: Email Campaign sender passwords are
   encrypted with it.
3. Terminate TLS at a reverse proxy/load balancer in front of the `frontend` service (only `frontend` needs to be
   public; it proxies `/api`). Allow request bodies up to your upload limit (e.g. nginx `client_max_body_size 250m`)
   and generous timeouts for large uploads.
4. Build images: `docker compose build` (the frontend bakes in `BACKEND_INTERNAL_URL` at build time).
5. Start: `docker compose up -d`. Scale processing with `WORKER_CONCURRENCY` and/or
   `docker compose up -d --scale worker=3`. The worker host must be allowed to reach your SMTP servers
   (outbound ports 587/465) for Email Campaigns.
6. Back up PostgreSQL and the `storage` volume together. Monitor `/api/health`.
7. Remove the host port bindings for `postgres`/`redis` in `docker-compose.yml` if not needed.

---

## Project structure

```
backend/
  app/
    api/routes/       auth, uploads, candidates, duplicates, exports, dashboard, users, organization, emails
    core/             config, db, security (Argon2/JWT/CSRF), crypto (secret encryption), rate limiting, logging
    models/           SQLAlchemy models + enums
    schemas/          Pydantic request/response models
    services/
      parsing/        sections, emails, phones, names, locations, engine
      ai/             provider interface + OpenAI implementation
      archive.py      safe ZIP/RAR extraction
      text_extraction.py, file_validation.py, storage.py, malware.py
      uploads.py, processing.py, candidates.py, duplicates.py, excel.py, retention.py, audit.py
      spreadsheet.py, smtp_accounts.py, email_templates.py, campaigns.py   (Email Campaigns)
    workers/          Celery app + tasks
  alembic/            migrations
  tests/              pytest suite + fixture factory
  scripts/            sample generator
frontend/
  src/app/(auth)/     login, forgot/reset password
  src/app/(app)/      dashboard, upload, candidates, uploads (history), duplicates, exports, users, settings,
                      emails (campaigns), email-senders
  src/components/     app shell, shared UI, batch progress, candidate dialogs, shadcn/ui
  src/lib/            API client, types, formatting, validation
  src/proxy.ts        signed-out redirect (excludes /api so uploads stream untouched)
docs/                 API guide, OpenAPI spec, Email Campaigns user guide
samples/              fictional sample resumes
```

See [docs/API.md](docs/API.md) for the REST API and [docs/EMAIL_CAMPAIGNS.md](docs/EMAIL_CAMPAIGNS.md) for the
Email Campaigns user guide.
