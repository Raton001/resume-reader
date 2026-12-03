"""Background processing semantics: duplicate-job prevention, retries, cancellation, retention."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.models import Candidate, UploadBatch, UploadedFile
from app.models.enums import FileStatus
from app.services.ai import AITransientError
from app.services.processing import process_resume_file
from app.services.retention import apply_retention
from app.services.storage import get_storage
from app.services.uploads import cancel_batch, claim_file
from app.workers import tasks
from tests.conftest import make_user, upload
from tests.factory import PEOPLE, resume_text


def _queued_file(db, org, text: bytes = None) -> UploadedFile:
    storage = get_storage()
    batch = UploadBatch(id=uuid.uuid4(), organization_id=org.id, name="t")
    db.add(batch)
    key = storage.new_key(org.id, "uploads", "txt")
    size, sha = storage.save_bytes(text or resume_text(PEOPLE[0]).encode(), key)
    f = UploadedFile(id=uuid.uuid4(), organization_id=org.id, batch_id=batch.id, kind="resume",
                     original_filename="cv.txt", file_type="txt", size_bytes=size, sha256=sha, storage_key=key,
                     status=FileStatus.QUEUED)
    db.add(f)
    db.commit()
    return f


def test_claim_prevents_duplicate_processing(db):
    org, _ = make_user(db)
    f = _queued_file(db, org)
    assert claim_file(db, f.id) is not None
    assert claim_file(db, f.id) is None  # second delivery of the same job is ignored


def test_task_delivered_twice_creates_one_candidate(db):
    org, _ = make_user(db)
    f = _queued_file(db, org)
    assert tasks.process_resume_task.apply(args=[str(f.id)]).get() == "completed"
    assert tasks.process_resume_task.apply(args=[str(f.id)]).get() == "skipped"
    assert len(db.scalars(select(Candidate)).all()) == 1


def test_stale_processing_is_reclaimed(db):
    org, _ = make_user(db)
    f = _queued_file(db, org)
    claim_file(db, f.id)
    db.execute(update(UploadedFile).where(UploadedFile.id == f.id)
               .values(processing_started_at=datetime.now(UTC) - timedelta(hours=1)))
    db.commit()
    assert process_resume_file(db, f.id) == "completed"


def test_transient_error_requeues_then_fails(db, monkeypatch):
    org, _ = make_user(db)
    f = _queued_file(db, org)

    def boom(*a, **k):
        raise AITransientError("provider timeout")

    monkeypatch.setattr(tasks, "process_resume_file", boom)
    result = tasks.process_resume_task.apply(args=[str(f.id)])
    # Eager mode runs the retries inline; after exhausting them the file is marked failed, never stuck.
    assert result.get(propagate=False) in ("failed", FileStatus.FAILED) or result.failed()
    db.expire_all()
    assert db.get(UploadedFile, f.id).status == FileStatus.FAILED


def test_unexpected_error_marks_failed(db, monkeypatch):
    org, _ = make_user(db)
    f = _queued_file(db, org)
    monkeypatch.setattr(tasks, "process_resume_file", lambda *a: 1 / 0)
    tasks.process_resume_task.apply(args=[str(f.id)])
    db.expire_all()
    row = db.get(UploadedFile, f.id)
    assert row.status == FileStatus.FAILED and "ZeroDivisionError" in row.error_message


def test_cancel_pending_files(db):
    org, _ = make_user(db)
    f1, f2 = _queued_file(db, org), None
    batch = db.get(UploadBatch, f1.batch_id)
    f2 = UploadedFile(id=uuid.uuid4(), organization_id=org.id, batch_id=batch.id, kind="resume",
                      original_filename="b.txt", file_type="txt", size_bytes=1, sha256="x", storage_key=f1.storage_key,
                      status=FileStatus.QUEUED)
    db.add(f2)
    db.commit()
    cancel_batch(db, batch)
    assert process_resume_file(db, f2.id) == "skipped"
    db.expire_all()
    assert {db.get(UploadedFile, f.id).status for f in (f1, f2)} == {FileStatus.CANCELLED}
    assert db.get(UploadBatch, batch.id).status == "cancelled"


def test_cancel_endpoint(client, db):
    res = upload(client, [("a.txt", resume_text(PEOPLE[0]).encode())])
    # Already finished in eager mode -> cannot cancel
    assert client.post(f"/api/uploads/{res['batch']['id']}/cancel").status_code == 409


def test_retention_policy_purges_old_data(client, db, org_admin):
    org, _, _ = org_admin
    upload(client, [("a.txt", resume_text(PEOPLE[0]).encode())])
    assert client.patch("/api/organization", json={"retention_days": 30}).status_code == 200
    old = datetime.now(UTC) - timedelta(days=31)
    for model in (Candidate, UploadedFile, UploadBatch):
        db.execute(update(model).values(created_at=old))
    db.commit()
    stats = apply_retention(db)
    assert stats["candidates"] == 1 and stats["files"] >= 1 and stats["batches"] == 1
    assert client.get("/api/candidates").json()["total"] == 0
    assert not any(p.is_file() for p in (get_storage().root / "uploads").rglob("*"))


def test_soft_deleted_candidates_purged_after_grace(client, db):
    upload(client, [("a.txt", resume_text(PEOPLE[0]).encode())])
    cid = client.get("/api/candidates").json()["items"][0]["id"]
    client.delete(f"/api/candidates/{cid}")
    assert apply_retention(db)["candidates"] == 0  # within grace period
    db.execute(update(Candidate).values(deleted_at=datetime.now(UTC) - timedelta(days=31)))
    db.commit()
    assert apply_retention(db)["candidates"] == 1


@pytest.mark.parametrize("ai_enabled", [True, False])
def test_org_ai_toggle(client, db, monkeypatch, ai_enabled):
    from app.services import processing
    from app.services.ai import AIExtraction, AIProvider

    calls = []

    class Fake(AIProvider):
        def extract_contact(self, text):
            calls.append(1)
            return AIExtraction(full_name="Zainal Abidin Yusof")

    monkeypatch.setattr(processing, "get_ai_provider", lambda: Fake())
    client.patch("/api/organization", json={"ai_extraction_enabled": ai_enabled})
    upload(client, [("z.txt", b"PROFILE\nzainal@example.com\nZainal Abidin Yusof works in logistics.")])
    cand = client.get("/api/candidates").json()["items"][0]
    assert bool(calls) is ai_enabled
    assert (cand["full_name"] == "Zainal Abidin Yusof") is ai_enabled
