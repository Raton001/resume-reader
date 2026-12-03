# ResumeExtractor REST API

Base path: `/api`. The full machine-readable spec is in [`openapi.json`](openapi.json); when the stack is running,
interactive docs are at `/api/docs` (Swagger UI) and `/api/redoc`.

## Authentication

| Client | How |
|---|---|
| Browser | `POST /api/auth/login` sets an httpOnly `re_session` cookie and a readable `re_csrf` cookie. Send `X-CSRF-Token: <re_csrf>` on every `POST`/`PUT`/`PATCH`/`DELETE`. |
| API / scripts | `POST /api/auth/token` → `{"access_token": "...", "expires_at": "..."}`. Send `Authorization: Bearer <token>`. No CSRF header needed. |

```bash
TOKEN=$(curl -s -X POST localhost:3000/api/auth/token -H 'Content-Type: application/json' \
  -d '{"email":"admin@example.com","password":"..."}' | jq -r .access_token)
curl -H "Authorization: Bearer $TOKEN" localhost:3000/api/candidates
```

All data is scoped to the caller's organization; IDs from other organizations return `404`.
Errors are JSON: `{"detail": "message"}` (validation errors also include `errors: [{loc, msg}]`).
`429` responses include `Retry-After`.

Roles: **recruiter** < **admin** < **super_admin**. Endpoints marked *(admin)* / *(super admin)* require at least that role.

## Endpoints

### Auth
| Method | Path | Description |
|---|---|---|
| POST | `/auth/login` | Browser sign-in (sets cookies). Body `{email, password}` |
| POST | `/auth/token` | API sign-in, returns a bearer token |
| POST | `/auth/logout` | Revoke the current session |
| POST | `/auth/logout-all` | Revoke all of the user's sessions |
| GET | `/auth/me` | Current user, organization, role, CSRF token, whether an AI provider is configured |
| POST | `/auth/forgot-password` | Email a reset link (always returns the same generic message) |
| POST | `/auth/reset-password` | `{token, password}` — one-time, expiring token; revokes all sessions |
| POST | `/auth/change-password` | `{current_password, new_password}` |

### Uploads
| Method | Path | Description |
|---|---|---|
| POST | `/uploads` | `multipart/form-data`: `files` (repeatable; PDF/DOC/DOCX/TXT/ZIP/RAR), `consent=true` (required for a new batch), optional `batch_name`, optional `batch_id` to append (chunked uploads). Returns `{batch, accepted[], rejected[{filename, reason}]}` |
| POST | `/uploads/archive` | Same, single `file` that must be ZIP or RAR |
| GET | `/uploads` | Batch history: `page`, `page_size`, `q` |
| GET | `/uploads/{batch_id}` | Batch with counts |
| GET | `/uploads/{batch_id}/status` | Lightweight progress for polling: `counts.{total, queued, processing, completed, needs_review, failed, cancelled, pending, archives_pending, progress}` |
| GET | `/uploads/{batch_id}/files` | Per-file status: `status`, `kind` (`resume`/`archive`), `page`, `page_size` |
| GET | `/uploads/{batch_id}/logs` | Processing log: `level` (`info`/`warning`/`error`) |
| POST | `/uploads/{batch_id}/cancel` | Cancel files not yet started |
| POST | `/uploads/files/{file_id}/retry` | Re-queue a failed/cancelled file |
| DELETE | `/uploads/{batch_id}` | *(admin)* Soft-delete batch, files and candidates |

### Candidates
| Method | Path | Description |
|---|---|---|
| GET | `/candidates` | Filters: `q` (name/email/phone/location), `name`, `email`, `phone`, `status` (`completed`/`needs_review`), `batch_id`, `date_from`, `date_to` (YYYY-MM-DD), `duplicates_only`. Sort: `sort` (`full_name`, `email`, `phone`, `country_code`, `location`, `extraction_confidence`, `status`, `created_at`), `order` (`asc`/`desc`). Paging: `page`, `page_size` (≤ 200) |
| POST | `/candidates/ids` | IDs of all candidates matching a filter body (for "select all") |
| GET | `/candidates/{id}` | Detail incl. per-field confidence, review notes and all source resumes |
| GET | `/candidates/{id}/text` | Extracted resume text (audited) |
| GET | `/candidates/{id}/resume` | Download the original file; `file_id` selects a merged source (audited) |
| PUT | `/candidates/{id}` | Edit `full_name`, `email`, `phone`, `location`, `status`. Email/phone are format-validated; phone is normalized to E.164 |
| DELETE | `/candidates/{id}` | *(admin)* Soft delete (purged after 30 days) |
| POST | `/candidates/bulk-delete` | *(admin)* `{ids: [...]}` |
| POST | `/candidates/detect-duplicates` | Re-scan the organization; returns `{new_pairs}` |
| POST | `/candidates/merge` | `{primary_id, secondary_ids[], full_name?, email?, phone?, location?}` |

### Duplicates
| Method | Path | Description |
|---|---|---|
| GET | `/duplicates` | `status` (`pending`/`merged`/`dismissed`), paging. Each item: `{candidate, duplicate_of, match_reasons}` |
| POST | `/duplicates/{id}/dismiss` | Keep both records ("not the same person") |

### Exports
| Method | Path | Description |
|---|---|---|
| POST | `/exports/excel` | `{scope, candidate_ids?, filters?, batch_id?}` where `scope` ∈ `all`, `selected`, `filtered`, `completed`, `needs_review`, `batch`. Returns the export record |
| GET | `/exports` | Export history |
| GET | `/exports/{id}/download` | Download the `.xlsx` (`410` once expired) |

Workbook columns: Serial Number, Candidate Name, Email Address, Contact Number, Country Code, Location,
Resume Filename, Extraction Confidence, Processing Status, Upload Date — bold header, frozen header row,
autofilter, auto-sized columns, phone numbers stored as text. Filenames: `ResumeExtractor_Export_YYYY-MM-DD.xlsx`
(`_2`, `_3`… for further exports the same day).

### Dashboard, users, organization
| Method | Path | Description |
|---|---|---|
| GET | `/dashboard/stats` | Totals, success rate, 14-day activity, recent batches & candidates |
| GET / POST | `/users` | *(admin)* List / create users in the organization |
| PATCH / DELETE | `/users/{id}` | *(admin)* Change role / activate / delete (admins cannot manage super admins) |
| GET | `/organization` | Organization settings (incl. privacy notice) |
| PATCH | `/organization` | *(admin)* `name`, `default_phone_region`, `ai_extraction_enabled`, `privacy_notice`; *(super admin)* `retention_days` / `clear_retention` |
| GET | `/audit-logs` | *(super admin)* `action` prefix filter, paging |
| GET | `/health` | Liveness + database check |

## Example: bulk upload and wait

```bash
H="Authorization: Bearer $TOKEN"
BATCH=$(curl -s -H "$H" -F consent=true -F batch_name="January" \
  -F files=@resumes_january.zip -F files=@candidate_001.pdf \
  localhost:3000/api/uploads | jq -r .batch.id)

until [ "$(curl -s -H "$H" localhost:3000/api/uploads/$BATCH/status | jq -r .status)" != "active" ]; do sleep 2; done

EXPORT=$(curl -s -H "$H" -H 'Content-Type: application/json' \
  -d "{\"scope\":\"batch\",\"batch_id\":\"$BATCH\"}" localhost:3000/api/exports/excel | jq -r .id)
curl -s -H "$H" -OJ localhost:3000/api/exports/$EXPORT/download
```
