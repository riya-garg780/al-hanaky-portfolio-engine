"""Test configuration. All data used in tests is SYNTHETIC (see fixtures/generate.py)."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://hanaky:hanaky@127.0.0.1:5432/hanaky_test")
os.environ["STORAGE_ROOT"] = tempfile.mkdtemp(prefix="hanaky-test-storage-")
os.environ["TASKS_EAGER"] = "true"
os.environ["AI_PROVIDER"] = "none"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed_demo, seed_reference, upsert_user  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic"
PASSWORD = "Synthetic-Test-2026"


def _ensure_fixtures():
    if not (FIXTURES / "SYNTHETIC_JPM_Statement_Q3_2026.pdf").exists():
        from fixtures.generate import main as gen
        gen()


@pytest.fixture(scope="session", autouse=True)
def database():
    assert "test" in str(engine.url.database), "Refusing to run tests against a non-test database"
    _ensure_fixtures()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed_reference(db)
        upsert_user(db, "admin@synthetic.example", "Synthetic Admin", "admin", PASSWORD)
        seed_demo(db, PASSWORD)
        upsert_user(db, "analyst2@synthetic.example", "Synthetic Analyst Two", "analyst", PASSWORD)  # no client access
        db.commit()
    yield


@pytest.fixture()
def db():
    with SessionLocal() as s:
        yield s


@pytest.fixture(scope="session")
def api():
    return TestClient(app)


_tokens: dict[str, str] = {}


def login(api, email: str) -> dict:
    if email not in _tokens:
        r = api.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        _tokens[email] = r.json()["access_token"]
    return {"Authorization": f"Bearer {_tokens[email]}"}


@pytest.fixture(scope="session")
def H(api):
    return {
        "admin": login(api, "admin@synthetic.example"),
        "analyst": login(api, "analyst@synthetic.example"),
        "reviewer": login(api, "reviewer@synthetic.example"),
        "readonly": login(api, "readonly@synthetic.example"),
        "outsider": login(api, "analyst2@synthetic.example"),
    }


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()
