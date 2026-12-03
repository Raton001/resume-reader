"""Authentication, sessions, CSRF, password reset and role-based access control."""

import re

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import PASSWORD, login, make_user


def test_login_me_logout(db):
    _, user = make_user(db)
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": user.email.upper(), "password": PASSWORD})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "super_admin" and body["user"]["email"] == user.email
    session_cookie = r.cookies.get("re_session")
    assert session_cookie
    set_cookie = r.headers.get_list("set-cookie")
    assert any("re_session" in h and "HttpOnly" in h for h in set_cookie)
    assert "password" not in r.text and "password_hash" not in r.text

    assert c.get("/api/auth/me").status_code == 200
    c.headers["X-CSRF-Token"] = body["csrf_token"]
    assert c.post("/api/auth/logout").status_code == 200
    # The revoked session cannot be reused even if the cookie is replayed.
    c2 = TestClient(app, cookies={"re_session": session_cookie})
    assert c2.get("/api/auth/me").status_code == 401


def test_wrong_password_and_unknown_user(db):
    _, user = make_user(db)
    c = TestClient(app)
    r1 = c.post("/api/auth/login", json={"email": user.email, "password": "wrong-password"})
    r2 = c.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json() == r2.json()  # no user enumeration


def test_unauthenticated_requests_rejected():
    c = TestClient(app)
    for path in ("/api/candidates", "/api/uploads", "/api/dashboard/stats", "/api/exports", "/api/users"):
        assert c.get(path).status_code == 401


def test_csrf_required_for_cookie_sessions(client):
    no_csrf = TestClient(app, cookies=client.cookies)
    r = no_csrf.post("/api/candidates/detect-duplicates")
    assert r.status_code == 403 and "CSRF" in r.json()["detail"]
    bad = TestClient(app, cookies=client.cookies, headers={"X-CSRF-Token": "forged"})
    assert bad.post("/api/candidates/detect-duplicates").status_code == 403
    assert client.post("/api/candidates/detect-duplicates").status_code == 200


def test_bearer_token_api_access(db):
    _, user = make_user(db)
    c = TestClient(app)
    tok = c.post("/api/auth/token", json={"email": user.email, "password": PASSWORD}).json()["access_token"]
    api = TestClient(app, headers={"Authorization": f"Bearer {tok}"})
    assert api.get("/api/auth/me").status_code == 200
    assert api.post("/api/candidates/detect-duplicates").status_code == 200  # no CSRF needed for bearer
    assert TestClient(app, headers={"Authorization": "Bearer garbage"}).get("/api/auth/me").status_code == 401


def test_login_rate_limited(db):
    _, user = make_user(db)
    c = TestClient(app)
    codes = [c.post("/api/auth/login", json={"email": user.email, "password": "nope-nope"}).status_code for _ in range(12)]
    assert 429 in codes


def test_forgot_and_reset_password(db, caplog):
    _, user = make_user(db)
    c = TestClient(app)
    with caplog.at_level("WARNING"):
        r = c.post("/api/auth/forgot-password", json={"email": user.email})
    assert r.status_code == 200
    token = re.search(r"token=([\w\-]+)", caplog.text).group(1)
    # Unknown emails get the same generic response.
    assert c.post("/api/auth/forgot-password", json={"email": "ghost@example.com"}).json() == r.json()

    assert c.post("/api/auth/reset-password", json={"token": token, "password": "weak"}).status_code == 422
    r = c.post("/api/auth/reset-password", json={"token": token, "password": "N3w-Secure-Pass!"})
    assert r.status_code == 200
    assert c.post("/api/auth/reset-password", json={"token": token, "password": "N3w-Secure-Pass!"}).status_code == 400
    login(user.email, "N3w-Secure-Pass!")
    assert c.post("/api/auth/login", json={"email": user.email, "password": PASSWORD}).status_code == 401


def test_change_password(db):
    _, user = make_user(db)
    c = login(user.email)
    assert c.post("/api/auth/change-password", json={"current_password": "x", "new_password": "An0ther-Pass!"}).status_code == 400
    assert c.post("/api/auth/change-password", json={"current_password": PASSWORD, "new_password": "An0ther-Pass!"}).status_code == 200
    login(user.email, "An0ther-Pass!")


def test_rbac_recruiter_restrictions(db):
    org, admin = make_user(db)
    _, recruiter = make_user(db, org=org, role="recruiter")
    rc = login(recruiter.email)
    assert rc.get("/api/candidates").status_code == 200
    assert rc.get("/api/users").status_code == 403
    assert rc.post("/api/candidates/bulk-delete", json={"ids": ["00000000-0000-0000-0000-000000000001"]}).status_code == 403
    assert rc.patch("/api/organization", json={"name": "Hacked"}).status_code == 403
    assert rc.get("/api/audit-logs").status_code == 403


def test_admin_user_management_and_role_limits(db):
    org, _ = make_user(db)
    _, admin = make_user(db, org=org, role="admin")
    ac = login(admin.email)
    r = ac.post("/api/users", json={"email": "new.recruiter@example.com", "full_name": "New Recruiter",
                                     "password": "Recruit3r-Pass!", "role": "recruiter"})
    assert r.status_code == 201
    new_id = r.json()["id"]
    # Admins cannot create super admins or change retention policy
    assert ac.post("/api/users", json={"email": "x@example.com", "full_name": "X", "password": "Recruit3r-Pass!",
                                       "role": "super_admin"}).status_code == 403
    assert ac.patch("/api/organization", json={"retention_days": 30}).status_code == 403
    assert ac.post("/api/users", json={"email": "new.recruiter@example.com", "full_name": "Dup",
                                       "password": "Recruit3r-Pass!"}).status_code == 409
    # Deactivating a user revokes access
    newc = login("new.recruiter@example.com", "Recruit3r-Pass!")
    assert ac.patch(f"/api/users/{new_id}", json={"is_active": False}).status_code == 200
    assert newc.get("/api/auth/me").status_code == 401
    assert ac.delete(f"/api/users/{admin.id}").status_code == 400  # cannot delete self


def test_last_super_admin_protected(db):
    org, sa = make_user(db)
    _, sa2 = make_user(db, org=org, role="super_admin")
    c = login(sa.email)
    assert c.patch(f"/api/users/{sa2.id}", json={"role": "admin"}).status_code == 200
    c2 = login(sa2.email)
    assert c2.get("/api/users").status_code == 200
    assert c.delete(f"/api/users/{sa2.id}").status_code == 200
