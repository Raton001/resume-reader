"""Excel export: scopes, formatting, text phone numbers, formula-injection safety, unique filenames."""

import io
from dataclasses import replace
from datetime import date

from openpyxl import Workbook, load_workbook

from tests.conftest import upload
from tests.factory import PEOPLE, resume_text

HEADERS = ["Serial Number", "Candidate Name", "Email Address", "Contact Number", "Country Code", "Location",
           "Resume Filename", "Extraction Confidence", "Processing Status", "Upload Date"]


def _seed(client):
    upload(client, [(f"{i}.txt", resume_text(p).encode()) for i, p in enumerate(PEOPLE[:4])]
           + [("anon.txt", b"Experienced professional, no contact details.")])


def _export(client, **body) -> tuple[dict, Workbook]:
    r = client.post("/api/exports/excel", json=body)
    assert r.status_code == 201, r.text
    meta = r.json()
    dl = client.get(f"/api/exports/{meta['id']}/download")
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml")
    assert meta["filename"] in dl.headers["content-disposition"]
    return meta, load_workbook(io.BytesIO(dl.content))


def test_export_all_format(client):
    _seed(client)
    meta, wb = _export(client, scope="all")
    ws = wb.active
    assert meta["row_count"] == 5
    assert meta["filename"] == f"ResumeExtractor_Export_{date.today().isoformat()}.xlsx"
    assert [c.value for c in ws[1]] == HEADERS
    assert ws[1][0].font.bold
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:J6"
    assert [ws.cell(row=r, column=1).value for r in range(2, 7)] == [1, 2, 3, 4, 5]
    rows = {ws.cell(row=r, column=3).value: r for r in range(2, 7)}
    r = rows["nur.aisyah@example.com"]
    phone = ws.cell(row=r, column=4)
    assert phone.value == "+60 12-345 6789" and phone.data_type == "s" and phone.number_format == "@"
    assert ws.cell(row=r, column=5).value == "+60"
    assert ws.cell(row=r, column=9).value == "Completed"
    assert ws.cell(row=r, column=8).number_format == "0%"
    assert ws.column_dimensions["C"].width >= len("nur.aisyah@example.com")


def test_export_scopes(client):
    _seed(client)
    assert _export(client, scope="completed")[0]["row_count"] == 4
    assert _export(client, scope="needs_review")[0]["row_count"] == 1
    assert _export(client, scope="filtered", filters={"q": "example.com"})[0]["row_count"] == 2
    ids = [c["id"] for c in client.get("/api/candidates").json()["items"][:2]]
    assert _export(client, scope="selected", candidate_ids=ids)[0]["row_count"] == 2
    batch_id = client.get("/api/uploads").json()["items"][0]["id"]
    assert _export(client, scope="batch", batch_id=batch_id)[0]["row_count"] == 5
    hist = client.get("/api/exports").json()
    assert hist["total"] == 5
    names = [e["filename"] for e in hist["items"]]
    assert len(set(names)) == 5  # unique filenames
    assert client.post("/api/exports/excel", json={"scope": "selected"}).status_code == 422


def test_export_formula_injection_neutralised(client):
    evil = replace(PEOPLE[0], location="=HYPERLINK(\"http://evil.example\",\"click\")")
    upload(client, [("evil.txt", ("Address: =cmd|' /C calc'!A0\n" + resume_text(evil)).encode())])
    cid = client.get("/api/candidates").json()["items"][0]["id"]
    client.put(f"/api/candidates/{cid}", json={"full_name": "=1+2", "location": "@SUM(A1:A2)"})
    _, wb = _export(client, scope="all")
    ws = wb.active
    for col in (2, 6):
        cell = ws.cell(row=2, column=col)
        assert cell.data_type == "s"
        assert str(cell.value).startswith("'")


def test_empty_export_rejected(client):
    assert client.post("/api/exports/excel", json={"scope": "all"}).status_code == 422
