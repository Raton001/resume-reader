"""Organization-level data isolation: users must never see another organization's data."""

from tests.conftest import login, make_user, upload
from tests.factory import PEOPLE, resume_text


def test_org_data_isolation(db):
    _, user_a = make_user(db, org_name="Agency A")
    _, user_b = make_user(db, org_name="Agency B")
    a, b = login(user_a.email), login(user_b.email)

    res = upload(a, [("nur.txt", resume_text(PEOPLE[0]).encode())])
    batch_id = res["batch"]["id"]
    file_id = res["accepted"][0]["id"]
    cand = a.get("/api/candidates").json()["items"][0]
    export = a.post("/api/exports/excel", json={"scope": "all"}).json()

    # Org B sees nothing in listings
    assert b.get("/api/candidates").json()["total"] == 0
    assert b.get("/api/uploads").json()["total"] == 0
    assert b.get("/api/exports").json()["total"] == 0
    assert b.get("/api/dashboard/stats").json()["total_candidates"] == 0
    assert len(b.get("/api/users").json()) == 1

    # ...and direct access by ID returns 404
    cid = cand["id"]
    assert b.get(f"/api/candidates/{cid}").status_code == 404
    assert b.get(f"/api/candidates/{cid}/text").status_code == 404
    assert b.get(f"/api/candidates/{cid}/resume").status_code == 404
    assert b.put(f"/api/candidates/{cid}", json={"full_name": "Pwned Name"}).status_code == 404
    assert b.delete(f"/api/candidates/{cid}").status_code == 404
    assert b.get(f"/api/uploads/{batch_id}").status_code == 404
    assert b.get(f"/api/uploads/{batch_id}/files").status_code == 404
    assert b.get(f"/api/uploads/{batch_id}/logs").status_code == 404
    assert b.post(f"/api/uploads/{batch_id}/cancel").status_code == 404
    assert b.post(f"/api/uploads/files/{file_id}/retry").status_code == 404
    assert b.get(f"/api/exports/{export['id']}/download").status_code == 404
    assert b.post("/api/uploads", files=[("files", ("x.txt", b"Jane Doe"))], data={"batch_id": batch_id}).status_code == 404

    # Bulk operations silently ignore foreign IDs
    assert b.post("/api/candidates/bulk-delete", json={"ids": [cid]}).json()["detail"] == "0 candidate(s) deleted"
    r = b.post("/api/exports/excel", json={"scope": "selected", "candidate_ids": [cid]})
    assert r.status_code == 422
    assert b.post("/api/candidates/merge", json={"primary_id": cid, "secondary_ids": [cid]}).status_code == 422

    # Org A's data is intact
    assert a.get(f"/api/candidates/{cid}").json()["full_name"] == "Nur Aisyah binti Ahmad"


def test_duplicates_are_detected_per_org_only(db):
    _, user_a = make_user(db, org_name="Agency A")
    _, user_b = make_user(db, org_name="Agency B")
    a, b = login(user_a.email), login(user_b.email)
    upload(a, [("nur.txt", resume_text(PEOPLE[0]).encode())])
    upload(b, [("nur.txt", resume_text(PEOPLE[0]).encode())])
    assert a.get("/api/duplicates").json()["total"] == 0
    assert b.get("/api/duplicates").json()["total"] == 0
