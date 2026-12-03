"""End-to-end API flow: upload -> background processing (eager) -> candidates -> management."""

import io

from tests.conftest import upload
from tests.factory import PEOPLE, Person, build_rar, make_doc, make_docx, make_pdf, make_scanned_like_pdf, resume_text, zip_bytes


def _files(tmp):
    return {
        "nur.pdf": make_pdf(tmp / "nur.pdf", PEOPLE[0]).read_bytes(),
        "raj.docx": make_docx(tmp / "raj.docx", PEOPLE[1]).read_bytes(),
        "tan.doc": make_doc(tmp / "tan.doc", PEOPLE[2]).read_bytes(),
        "emily.txt": resume_text(PEOPLE[3]).encode(),
    }


def test_upload_individual_files_and_process(client, tmp):
    res = upload(client, list(_files(tmp).items()) + [("virus.exe", b"MZ")], batch_name="January intake")
    assert res["batch"]["name"] == "January intake"
    assert len(res["accepted"]) == 4
    assert res["rejected"] == [{"filename": "virus.exe", "reason": "Unsupported file type '.exe'"}]

    status = client.get(f"/api/uploads/{res['batch']['id']}/status").json()
    assert status["counts"]["total"] == 4
    assert status["counts"]["completed"] == 4
    assert status["counts"]["progress"] == 100
    assert status["status"] == "completed"

    cands = client.get("/api/candidates").json()
    assert cands["total"] == 4
    by_email = {c["email"]: c for c in cands["items"]}
    nur = by_email["nur.aisyah@example.com"]
    assert nur["full_name"] == "Nur Aisyah binti Ahmad"
    assert nur["phone_e164"] == "+60123456789" and nur["phone_country_code"] == "+60"
    assert nur["resume_filename"] == "nur.pdf" and nur["status"] == "completed"
    assert by_email["weiming.tan@example.net"]["phone_country_code"] == "+65"


def test_upload_zip_and_rar_archives(client, tmp):
    pdf = make_pdf(tmp / "a.pdf", PEOPLE[4]).read_bytes()
    z = zip_bytes({"jan/carlos.pdf": pdf, "jan/siti.txt": resume_text(PEOPLE[5]).encode(), "jan/readme.md": b"# hi"})
    r = build_rar({"feb/emily.txt": resume_text(PEOPLE[3]).encode(), "nested.zip": zip_bytes({"tan.txt": resume_text(PEOPLE[2]).encode()})})
    res = upload(client, [("resumes_january.zip", z), ("resumes_february.rar", r),
                          ("candidate_001.pdf", make_pdf(tmp / "c.pdf", PEOPLE[0]).read_bytes())])
    batch = client.get(f"/api/uploads/{res['batch']['id']}").json()
    assert batch["counts"]["total"] == 5
    assert batch["ignored_files_count"] == 1
    assert sorted(batch["archive_filenames"]) == ["resumes_february.rar", "resumes_january.zip"]
    files = client.get(f"/api/uploads/{res['batch']['id']}/files", params={"kind": "resume"}).json()
    paths = sorted(f["archive_path"] or f["original_filename"] for f in files["items"])
    assert "resumes_february.rar/nested.zip/tan.txt" in paths
    assert all(f["candidate_id"] for f in files["items"])
    logs = client.get(f"/api/uploads/{res['batch']['id']}/logs", params={"level": "warning"}).json()
    assert any("readme.md" in log["message"] for log in logs["items"])


def test_archive_endpoint_only_accepts_archives(client):
    r = client.post("/api/uploads/archive", files={"file": ("cv.txt", b"hello")}, data={"consent": "true"})
    assert r.status_code == 422
    r = client.post("/api/uploads/archive", files={"file": ("a.zip", zip_bytes({"x.txt": resume_text(PEOPLE[0]).encode()}))},
                    data={"consent": "true"})
    assert r.status_code == 201


def test_consent_required(client):
    r = client.post("/api/uploads", files=[("files", ("a.txt", b"Jane Doe"))])
    assert r.status_code == 422 and "authorised" in r.json()["detail"]


def test_failed_and_review_statuses(client, tmp):
    scanned = make_scanned_like_pdf(tmp / "scan.pdf").read_bytes()
    no_contact = b"Experienced professional.\nSkills: Python"
    res = upload(client, [("scan.pdf", scanned), ("anon.txt", no_contact)])
    files = {f["original_filename"]: f for f in client.get(f"/api/uploads/{res['batch']['id']}/files").json()["items"]}
    assert files["scan.pdf"]["status"] == "failed"
    assert "OCR" in files["scan.pdf"]["error_message"]
    assert files["anon.txt"]["status"] == "needs_review"
    cands = client.get("/api/candidates", params={"status": "needs_review"}).json()
    assert cands["total"] == 1
    c = cands["items"][0]
    assert c["full_name"] is None and c["email"] is None and c["phone"] is None
    assert "No email address found" in c["review_notes"]


def test_large_archive_upload(client):
    people = [Person(f"Candidate Number{chr(65 + i % 26)}{chr(65 + i // 26)}x", f"candidate{i}@example.com",
                     f"+60 12-{1000000 + i:07d}"[:15], "Kuala Lumpur, Malaysia") for i in range(150)]
    z = zip_bytes({f"batch/{i:03d}.txt": resume_text(p).encode() for i, p in enumerate(people)})
    res = upload(client, [("bulk.zip", z)])
    counts = client.get(f"/api/uploads/{res['batch']['id']}/status").json()["counts"]
    assert counts["total"] == 150
    assert counts["completed"] + counts["needs_review"] == 150
    page = client.get("/api/candidates", params={"page": 2, "page_size": 100}).json()
    assert page["total"] == 150 and len(page["items"]) == 50


def test_search_filter_sort_paginate(client, tmp):
    upload(client, list(_files(tmp).items()))
    assert client.get("/api/candidates", params={"q": "aisyah"}).json()["total"] == 1
    assert client.get("/api/candidates", params={"q": "example.org"}).json()["total"] == 1
    assert client.get("/api/candidates", params={"phone": "6591234567"}).json()["items"][0]["full_name"] == "Tan Wei Ming"
    assert client.get("/api/candidates", params={"name": "emily"}).json()["total"] == 1
    assert client.get("/api/candidates", params={"q": "%"}).json()["total"] == 0  # LIKE wildcards are escaped
    names = [c["full_name"] for c in client.get("/api/candidates", params={"sort": "full_name", "order": "asc"}).json()["items"]]
    assert names == sorted(names)
    p = client.get("/api/candidates", params={"page_size": 3, "page": 2}).json()
    assert p["total"] == 4 and len(p["items"]) == 1
    assert client.get("/api/candidates", params={"date_from": "2000-01-01", "date_to": "2000-12-31"}).json()["total"] == 0
    ids = client.post("/api/candidates/ids", json={"q": "example.com"}).json()
    assert len(ids) == 2


def test_edit_view_download_delete(client, tmp):
    upload(client, [("nur.pdf", make_pdf(tmp / "n.pdf", PEOPLE[0]).read_bytes())])
    cand = client.get("/api/candidates").json()["items"][0]
    cid = cand["id"]

    r = client.put(f"/api/candidates/{cid}", json={"phone": "not a phone"})
    assert r.status_code == 422
    r = client.put(f"/api/candidates/{cid}", json={"email": "bad@"})
    assert r.status_code == 422
    r = client.put(f"/api/candidates/{cid}", json={"full_name": "Nur Aisyah Ahmad", "phone": "013-999 8888", "location": "Shah Alam"})
    assert r.status_code == 200
    body = r.json()
    assert body["phone_e164"] == "+60139998888" and body["field_confidence"]["full_name"] == 1.0

    detail = client.get(f"/api/candidates/{cid}").json()
    assert detail["sources"][0]["original_filename"] == "nur.pdf"
    assert "REFERENCES" in client.get(f"/api/candidates/{cid}/text").json()["text"]

    dl = client.get(f"/api/candidates/{cid}/resume")
    assert dl.status_code == 200 and dl.content.startswith(b"%PDF")
    assert dl.headers["content-type"] == "application/pdf"
    assert "attachment" in dl.headers["content-disposition"] and "nur.pdf" in dl.headers["content-disposition"]

    assert client.delete(f"/api/candidates/{cid}").status_code == 200
    assert client.get(f"/api/candidates/{cid}").status_code == 404
    assert client.get("/api/candidates").json()["total"] == 0


def test_bulk_delete(client, tmp):
    upload(client, list(_files(tmp).items()))
    ids = [c["id"] for c in client.get("/api/candidates").json()["items"]][:3]
    r = client.post("/api/candidates/bulk-delete", json={"ids": ids})
    assert r.json()["detail"] == "3 candidate(s) deleted"
    assert client.get("/api/candidates").json()["total"] == 1


def test_retry_failed_file(client, tmp):
    res = upload(client, [("scan.pdf", make_scanned_like_pdf(tmp / "s.pdf").read_bytes())])
    f = res["accepted"][0]
    r = client.post(f"/api/uploads/files/{f['id']}/retry")
    assert r.status_code == 200 and r.json()["status"] == "failed" and r.json()["attempts"] == 2


def test_dashboard_and_history(client, tmp):
    upload(client, list(_files(tmp).items()) + [("scan.pdf", make_scanned_like_pdf(tmp / "s.pdf").read_bytes())])
    s = client.get("/api/dashboard/stats").json()
    assert s["total_resumes"] == 5 and s["processed"] == 4 and s["failed"] == 1
    assert s["total_candidates"] == 4 and s["success_rate"] == 80.0
    assert len(s["activity"]) == 14 and s["activity"][-1]["processed"] == 4
    assert len(s["recent_batches"]) == 1 and len(s["recent_candidates"]) == 4
    hist = client.get("/api/uploads").json()
    assert hist["total"] == 1 and hist["items"][0]["counts"]["failed"] == 1


def test_append_to_batch_chunked_upload(client, tmp):
    res = upload(client, [("a.txt", resume_text(PEOPLE[0]).encode())])
    bid = res["batch"]["id"]
    r = client.post("/api/uploads", files=[("files", ("b.txt", resume_text(PEOPLE[1]).encode()))], data={"batch_id": bid})
    assert r.status_code == 201
    assert client.get(f"/api/uploads/{bid}/status").json()["counts"]["total"] == 2


def test_too_many_files_rejected(client):
    from app.core.config import settings

    files = [("files", (f"{i}.txt", io.BytesIO(b"x"))) for i in range(settings.MAX_FILES_PER_REQUEST + 1)]
    r = client.post("/api/uploads", files=files, data={"consent": "true"})
    assert r.status_code == 413
