import os
import re
import shutil
import tempfile
from pathlib import Path

# --- Test configuration must be set before the app is imported ---------------------------------
BACKEND = Path(__file__).resolve().parents[1]


def _base_db_url() -> str:
    if os.environ.get("TEST_DATABASE_URL"):
        return os.environ["TEST_DATABASE_URL"]
    env_file = BACKEND / ".env"
    url = None
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if line.startswith("DATABASE_URL="):
                url = line.split("=", 1)[1].strip()
    url = url or os.environ.get("DATABASE_URL", "postgresql+psycopg://resume:resume@localhost:5434/resumeextractor")
    return re.sub(r"/[^/]+$", "/resumeextractor_test", url)


TEST_DB_URL = _base_db_url()
STORAGE = Path(tempfile.mkdtemp(prefix="re_test_storage_"))
os.environ.update(
    ENVIRONMENT="test",
    DATABASE_URL=TEST_DB_URL,
    CELERY_TASK_ALWAYS_EAGER="true",
    STORAGE_DIR=str(STORAGE),
    AI_PROVIDER="none",
    SECRET_KEY="test-secret-key-" + "x" * 40,
    INITIAL_ADMIN_EMAIL="",
    INITIAL_ADMIN_PASSWORD="",
    RATE_LIMIT_ENABLED="true",
    MALWARE_SCANNER="none",
)

import psycopg  # noqa: E402
import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from alembic import command  # noqa: E402

PASSWORD = "Str0ng-Passw0rd!"


def _ensure_database() -> None:
    m = re.match(r"postgresql\+psycopg://([^:]+):([^@]+)@([^:/]+):(\d+)/(.+)", TEST_DB_URL)
    user, pw, host, port, name = m.groups()
    with psycopg.connect(f"host={host} port={port} user={user} password={pw} dbname=postgres", autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
            c.execute(f'CREATE DATABASE "{name}"')


@pytest.fixture(scope="session", autouse=True)
def _database():
    _ensure_database()
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")  # also verifies the migrations themselves
    yield
    shutil.rmtree(STORAGE, ignore_errors=True)


@pytest.fixture(autouse=True)
def _clean():
    from app.core.db import engine
    from app.core.rate_limit import limiter

    limiter.reset()
    yield
    with engine.begin() as conn:
        tables = conn.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'alembic_version'"
        )).scalars().all()
        conn.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " CASCADE"))
    for p in STORAGE.iterdir():
        shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink()


@pytest.fixture
def db():
    from app.core.db import SessionLocal

    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture
def tmp(tmp_path: Path) -> Path:
    return tmp_path


def make_user(db, *, org=None, role="super_admin", email=None, org_name="Acme Recruiting"):
    import uuid

    from app.bootstrap import create_org_with_admin
    from app.core.security import hash_password
    from app.models import OrganizationMember, User

    email = email or f"user-{uuid.uuid4().hex[:8]}@example.com"
    if org is None:
        org, user = create_org_with_admin(db, org_name=org_name, email=email, password=PASSWORD, role=role)
        return org, user
    user = User(id=uuid.uuid4(), email=email, full_name="Test User", password_hash=hash_password(PASSWORD))
    db.add(user)
    db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role=role))
    db.commit()
    return org, user


def login(email: str, password: str = PASSWORD) -> TestClient:
    from app.main import app

    client = TestClient(app)
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return client


@pytest.fixture
def org_admin(db):
    org, user = make_user(db)
    return org, user, login(user.email)


@pytest.fixture
def client(org_admin) -> TestClient:
    return org_admin[2]


def upload(client: TestClient, files: list[tuple[str, bytes]], **form) -> dict:
    data = {"consent": "true", **{k: str(v) for k, v in form.items()}}
    r = client.post("/api/uploads", files=[("files", (n, b)) for n, b in files], data=data)
    assert r.status_code == 201, r.text
    return r.json()
