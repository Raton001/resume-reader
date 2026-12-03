"""Excel (.xlsx) export of candidates using OpenPyXL."""

import io
import re
import uuid
from datetime import UTC, date, datetime, timedelta

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import Candidate, ExportHistory, UploadedFile
from app.services.storage import get_storage

COLUMNS = [
    ("Serial Number", 8),
    ("Candidate Name", 18),
    ("Email Address", 22),
    ("Contact Number", 16),
    ("Country Code", 10),
    ("Location", 16),
    ("Resume Filename", 20),
    ("Extraction Confidence", 12),
    ("Processing Status", 14),
    ("Upload Date", 14),
]
STATUS_LABELS = {"completed": "Completed", "needs_review": "Needs Review"}
HEADER_FILL = PatternFill("solid", start_color="1E293B", end_color="1E293B")
HEADER_FONT = Font(bold=True, color="FFFFFF", name="Calibri", size=11)
THIN = Side(style="thin", color="CBD5E1")
_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _safe_text(value: str | None) -> str:
    """Remove characters illegal in XML and neutralise spreadsheet formula injection (=, +, -, @)."""
    if value is None:
        return ""
    v = _ILLEGAL_XML.sub("", str(value))
    if v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        v = "'" + v
    return v


def build_workbook(rows: list[tuple[Candidate, UploadedFile | None]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Candidates"

    ws.append([c[0] for c in COLUMNS])
    for cell in ws[1]:
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(bottom=THIN)
    ws.row_dimensions[1].height = 30

    widths = [len(c[0]) for c in COLUMNS]
    for i, (cand, f) in enumerate(rows, start=1):
        upload_date = cand.created_at.astimezone(UTC).date() if cand.created_at else None
        values = [
            i,
            _safe_text(cand.full_name),
            _safe_text(cand.email),
            cand.phone or "",  # written as an explicit text cell below
            cand.phone_country_code or "",
            _safe_text(cand.location),
            _safe_text(f.original_filename if f else None),
            cand.extraction_confidence if cand.extraction_confidence is not None else None,
            STATUS_LABELS.get(cand.status, cand.status),
            upload_date,
        ]
        r = i + 1
        for col, v in enumerate(values, start=1):
            cell = ws.cell(row=r, column=col)
            if col in (4, 5):
                # Text format preserves "+" and leading zeros; data_type 's' prevents numeric coercion.
                cell.value = str(v)
                cell.data_type = "s"
                cell.number_format = "@"
            elif col == 8 and v is not None:
                cell.value = float(v)
                cell.number_format = "0%"
            elif col == 10 and isinstance(v, date):
                cell.value = v
                cell.number_format = "yyyy-mm-dd"
            elif isinstance(v, str):
                cell.value = v
                cell.data_type = "s"
            else:
                cell.value = v
            display = v.isoformat() if isinstance(v, date) else ("100%" if col == 8 else str(v if v is not None else ""))
            widths[col - 1] = max(widths[col - 1], len(display))

    for idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = min(max(w + 3, COLUMNS[idx - 1][1]), 60)
    ws.freeze_panes = "A2"
    last_row = max(len(rows) + 1, 2)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{last_row}"
    ws.sheet_view.zoomScale = 100
    wb.properties.title = "ResumeExtractor candidate export"
    wb.properties.creator = settings.APP_NAME

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def unique_export_filename(db: Session, org_id: uuid.UUID, today: date | None = None) -> str:
    today = today or datetime.now(UTC).date()
    base = f"ResumeExtractor_Export_{today.isoformat()}"
    existing = set(
        db.scalars(
            select(ExportHistory.filename).where(
                ExportHistory.organization_id == org_id, ExportHistory.filename.like(f"{base}%")
            )
        ).all()
    )
    name = f"{base}.xlsx"
    n = 2
    while name in existing:
        name = f"{base}_{n}.xlsx"
        n += 1
    return name


def create_export(
    db: Session, *, org_id: uuid.UUID, user_id: uuid.UUID, candidates: list[Candidate], scope: str, filters: dict | None
) -> ExportHistory:
    file_ids = [c.primary_file_id for c in candidates if c.primary_file_id]
    files: dict = {}
    for chunk_start in range(0, len(file_ids), 5000):
        chunk = file_ids[chunk_start: chunk_start + 5000]
        files.update({f.id: f for f in db.scalars(select(UploadedFile).where(UploadedFile.id.in_(chunk))).all()})
    data = build_workbook([(c, files.get(c.primary_file_id)) for c in candidates])
    storage = get_storage()
    key = storage.new_key(org_id, "exports", "xlsx")
    size, _ = storage.save_bytes(data, key)
    export = ExportHistory(
        id=uuid.uuid4(),
        organization_id=org_id,
        created_by_id=user_id,
        filename=unique_export_filename(db, org_id),
        storage_key=key,
        scope=scope,
        filters=filters,
        row_count=len(candidates),
        size_bytes=size,
        expires_at=datetime.now(UTC) + timedelta(days=settings.EXPORT_RETENTION_DAYS),
    )
    db.add(export)
    return export
