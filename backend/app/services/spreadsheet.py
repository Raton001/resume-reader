"""Read an uploaded .xlsx or .csv into normalised rows (used for SMTP accounts and campaign recipients)."""

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime

from charset_normalizer import from_bytes
from openpyxl import load_workbook

XLSX_MAGIC = b"PK\x03\x04"
OLE_MAGIC = b"\xd0\xcf\x11\xe0"  # legacy .xls


class SpreadsheetError(ValueError):
    """The file cannot be read; the message is safe to show to the user."""


@dataclass
class Table:
    headers: list[str]           # normalised keys, e.g. "Job Title" -> "job_title"
    labels: dict[str, str]       # normalised key -> header as written in the file
    rows: list[tuple[int, dict[str, str]]]  # (spreadsheet row number, {key: value})


def normalise_header(value: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return key[:60]


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # 587.0 -> "587"
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _xlsx_rows(data: bytes, max_rows: int):
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, OSError, ValueError) as exc:
        raise SpreadsheetError("The Excel file could not be read. Save it as .xlsx and try again.") from exc
    try:
        ws = wb.worksheets[0]
        for i, row in enumerate(ws.iter_rows(values_only=True), start=1):
            if i > max_rows + 1:  # header + max_rows
                raise SpreadsheetError(f"The file has more than {max_rows:,} rows.")
            yield i, [_cell_text(v) for v in row]
    finally:
        wb.close()


def _csv_rows(data: bytes, max_rows: int):
    match = from_bytes(data[:200_000]).best()
    text = data.decode(match.encoding if match else "utf-8", errors="replace").lstrip("﻿")
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    for i, row in enumerate(csv.reader(io.StringIO(text), dialect), start=1):
        if i > max_rows + 1:
            raise SpreadsheetError(f"The file has more than {max_rows:,} rows.")
        yield i, [c.strip() for c in row]


def read_table(filename: str, data: bytes, *, max_rows: int) -> Table:
    name = (filename or "").lower()
    if data[:4] == OLE_MAGIC or name.endswith(".xls"):
        raise SpreadsheetError("Old .xls files are not supported. In Excel choose File → Save As → .xlsx.")
    if data[:4] == XLSX_MAGIC:
        rows = _xlsx_rows(data, max_rows)
    elif name.endswith(".csv") or name.endswith(".txt"):
        rows = _csv_rows(data, max_rows)
    else:
        raise SpreadsheetError("Upload an Excel (.xlsx) or CSV file.")

    headers: list[str] | None = None
    labels: dict[str, str] = {}
    out: list[tuple[int, dict[str, str]]] = []
    for row_number, values in rows:
        if headers is None:
            if not any(values):
                continue  # leading blank rows
            headers = []
            for col, raw in enumerate(values):
                key = normalise_header(raw) or f"column_{col + 1}"
                while key in headers:  # duplicate headers: keep both
                    key += "_2"
                headers.append(key)
                labels[key] = raw or key
            continue
        if not any(values):
            continue
        out.append((row_number, {h: (values[i] if i < len(values) else "") for i, h in enumerate(headers)}))
    if headers is None:
        raise SpreadsheetError("The file is empty. The first row must contain column headings.")
    return Table(headers=headers, labels=labels, rows=out)


def pick(row: dict[str, str], aliases: tuple[str, ...]) -> str:
    """First non-empty value among the accepted column names."""
    for a in aliases:
        if row.get(a):
            return row[a]
    return ""


def find_column(headers: list[str], aliases: tuple[str, ...]) -> str | None:
    return next((a for a in aliases if a in headers), None)


def sample_workbook(title: str, headers: list[str], rows: list[list], notes: list[str]) -> bytes:
    """A small, styled .xlsx with example rows that users download, fill in and upload."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", start_color="1E293B", end_color="1E293B")
    for row in rows:
        ws.append(row)
    for i, h in enumerate(headers, start=1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if i - 1 < len(r)])
        ws.column_dimensions[get_column_letter(i)].width = min(width + 4, 50)
    ws.freeze_panes = "A2"
    help_ws = wb.create_sheet("How to use")
    for line in notes:
        help_ws.append([line])
    help_ws.column_dimensions["A"].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
