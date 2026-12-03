"""Security hardening checks."""

import pytest

from app.services.storage import get_storage
from tests.conftest import upload
from tests.factory import PEOPLE, resume_text, zip_bytes


def test_security_headers(client):
    r = client.get("/api/candidates")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"


def test_request_body_size_limit(client):
    r = client.post("/api/candidates/detect-duplicates", content=b"x", headers={"content-length": str(50 * 1024 * 1024)})
    assert r.status_code == 413


def test_spoofed_content_rejected(client):
    r = client.post("/api/uploads", files=[("files", ("cv.pdf", b"MZ\x90\x00 not a pdf")),
                                           ("files", ("cv.docx", zip_bytes({"evil.sh": b"rm -rf /"})))],
                    data={"consent": "true"})
    assert r.status_code == 201
    body = r.json()
    assert body["accepted"] == []
    assert all("does not match" in x["reason"] for x in body["rejected"])


def test_upload_filename_traversal_sanitised(client):
    res = upload(client, [("../../../../etc/cron.d/cv.txt", resume_text(PEOPLE[0]).encode())])
    assert res["accepted"][0]["original_filename"] == "cv.txt"
    root = get_storage().root
    assert all(root in p.resolve().parents for p in root.rglob("*") if p.is_file())


def test_oversized_resume_rejected(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "MAX_RESUME_FILE_SIZE_MB", 1)
    big = b"Jane Doe\n" + b"a" * (2 * 1024 * 1024)
    r = client.post("/api/uploads", files=[("files", ("big.txt", big))], data={"consent": "true"})
    assert r.json()["rejected"][0]["reason"].startswith("File exceeds limit")


def test_xss_payload_stored_as_data(client):
    upload(client, [("x.txt", resume_text(PEOPLE[0]).encode())])
    cid = client.get("/api/candidates").json()["items"][0]["id"]
    payload = "<script>alert(1)</script>"
    r = client.put(f"/api/candidates/{cid}", json={"location": payload})
    assert r.headers["content-type"] == "application/json"
    assert r.json()["location"] == payload  # stored verbatim, rendered escaped by React


@pytest.mark.parametrize("q", ["' OR 1=1 --", "\"; DROP TABLE candidates; --", "%' UNION SELECT * FROM users --"])
def test_sql_injection_in_search_is_inert(client, q):
    upload(client, [("x.txt", resume_text(PEOPLE[0]).encode())])
    r = client.get("/api/candidates", params={"q": q})
    assert r.status_code == 200 and r.json()["total"] == 0
    assert client.get("/api/candidates").json()["total"] == 1


def test_invalid_sort_rejected(client):
    assert client.get("/api/candidates", params={"sort": "password_hash"}).status_code == 422


def test_storage_key_traversal_blocked():
    storage = get_storage()
    for key in ("../../etc/passwd", "/etc/passwd", "uploads/../../x", "uploads/a b"):
        with pytest.raises(ValueError):
            storage.path(key)


def test_malware_scanner_hook(client, monkeypatch):
    from app.services import uploads as uploads_service
    from app.services.malware import MalwareDetected, MalwareScanner

    class Detects(MalwareScanner):
        def scan(self, path):
            raise MalwareDetected("Eicar-Test-Signature")

    monkeypatch.setattr(uploads_service, "get_scanner", lambda: Detects())
    r = client.post("/api/uploads", files=[("files", ("cv.txt", resume_text(PEOPLE[0]).encode()))], data={"consent": "true"})
    assert r.json()["accepted"] == []
    assert "Malware" in r.json()["rejected"][0]["reason"]
    assert not any(p.is_file() for p in (get_storage().root / "uploads").rglob("*"))


def test_audit_log_records_sensitive_actions(client):
    upload(client, [("x.txt", resume_text(PEOPLE[0]).encode())])
    cid = client.get("/api/candidates").json()["items"][0]["id"]
    client.get(f"/api/candidates/{cid}/resume")
    client.get(f"/api/candidates/{cid}/text")
    client.post("/api/exports/excel", json={"scope": "all"})
    actions = {a["action"] for a in client.get("/api/audit-logs", params={"page_size": 100}).json()["items"]}
    assert {"auth.login", "upload.create", "candidate.download_resume", "candidate.view_text", "export.create"} <= actions
    # Audit details never contain the candidate's contact data
    assert "nur.aisyah@example.com" not in client.get("/api/audit-logs").text
