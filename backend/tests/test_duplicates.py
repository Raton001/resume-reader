"""Duplicate detection, review, merge and keep-separate."""

from dataclasses import replace

from tests.conftest import upload
from tests.factory import PEOPLE, resume_text

NUR = PEOPLE[0]


def test_duplicates_detected_during_processing(client):
    upload(client, [("nur_v1.txt", resume_text(NUR).encode())])
    # Same email, different phone
    upload(client, [("nur_v2.txt", resume_text(replace(NUR, phone="+60 17-000 1111")).encode())])
    # Same phone (different format), different email
    upload(client, [("nur_v3.txt", resume_text(replace(NUR, email="aisyah.ahmad@example.net", phone="0123456789")).encode())])

    dups = client.get("/api/duplicates").json()
    assert dups["total"] == 2
    reasons = sorted(tuple(d["match_reasons"]) for d in dups["items"])
    assert reasons == [("email",), ("phone",)]
    # Never deleted automatically
    assert client.get("/api/candidates").json()["total"] == 3
    assert client.get("/api/dashboard/stats").json()["duplicate_candidates"] == 2
    flagged = client.get("/api/candidates", params={"duplicates_only": "true"}).json()
    assert flagged["total"] == 3


def test_detect_duplicates_endpoint_is_idempotent(client):
    upload(client, [("a.txt", resume_text(NUR).encode()), ("b.txt", resume_text(NUR).encode())])
    assert client.get("/api/duplicates").json()["total"] == 1
    assert client.post("/api/candidates/detect-duplicates").json()["new_pairs"] == 0


def test_merge_preserves_sources_and_soft_deletes(client):
    upload(client, [("nur_v1.txt", resume_text(replace(NUR, location="")).encode())])
    upload(client, [("nur_v2.txt", resume_text(NUR).encode())])
    dup = client.get("/api/duplicates").json()["items"][0]
    primary, secondary = dup["duplicate_of"]["id"], dup["candidate"]["id"]

    r = client.post("/api/candidates/merge", json={"primary_id": primary, "secondary_ids": [secondary],
                                                    "full_name": "Nur Aisyah Ahmad"})
    assert r.status_code == 200
    merged = r.json()
    assert merged["full_name"] == "Nur Aisyah Ahmad"
    detail = client.get(f"/api/candidates/{primary}").json()
    assert sorted(s["original_filename"] for s in detail["sources"]) == ["nur_v1.txt", "nur_v2.txt"]
    # Both resumes remain downloadable from the merged record
    for s in detail["sources"]:
        assert client.get(f"/api/candidates/{primary}/resume", params={"file_id": s["id"]}).status_code == 200
    assert client.get(f"/api/candidates/{secondary}").status_code == 404
    assert client.get("/api/candidates").json()["total"] == 1
    assert client.get("/api/duplicates").json()["total"] == 0
    assert client.get("/api/duplicates", params={"status": "merged"}).json()["total"] == 1


def test_keep_separate(client):
    upload(client, [("a.txt", resume_text(NUR).encode()), ("b.txt", resume_text(NUR).encode())])
    dup = client.get("/api/duplicates").json()["items"][0]
    r = client.post(f"/api/duplicates/{dup['id']}/dismiss")
    assert r.status_code == 200 and r.json()["status"] == "dismissed"
    assert client.post(f"/api/duplicates/{dup['id']}/dismiss").status_code == 409
    assert client.get("/api/duplicates").json()["total"] == 0
    assert client.get("/api/candidates").json()["total"] == 2
    # A dismissed pair is not re-flagged by a later scan
    assert client.post("/api/candidates/detect-duplicates").json()["new_pairs"] == 0


def test_merge_validation(client):
    upload(client, [("a.txt", resume_text(NUR).encode())])
    cid = client.get("/api/candidates").json()["items"][0]["id"]
    r = client.post("/api/candidates/merge", json={"primary_id": cid, "secondary_ids": [cid]})
    assert r.status_code == 422
