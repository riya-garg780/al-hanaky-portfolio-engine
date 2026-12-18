"""Authentication, RBAC, client isolation, audit trail and input hardening."""
import jwt
import pytest

from app.config import get_settings
from app.security import PERMISSIONS

from .conftest import PASSWORD


def test_unauthenticated_rejected(api):
    for path in ("/api/clients", "/api/reports", "/api/dashboard", "/api/admin/users", "/api/outputs"):
        assert api.get(path).status_code == 401


def test_tampered_and_foreign_tokens_rejected(api, H):
    tok = H["readonly"]["Authorization"].split()[1]
    payload = jwt.decode(tok, options={"verify_signature": False})
    payload["role"] = "admin"
    forged = jwt.encode(payload, "attacker-secret-attacker-secret-0000", algorithm="HS256")
    assert api.get("/api/admin/users", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    none_alg = jwt.encode(payload, None, algorithm="none") if hasattr(jwt, "encode") else None
    if none_alg:
        assert api.get("/api/clients", headers={"Authorization": f"Bearer {none_alg}"}).status_code == 401


def test_query_token_only_for_downloads(api, H):
    tok = H["admin"]["Authorization"].split()[1]
    assert api.get(f"/api/admin/users?token={tok}").status_code == 401


def test_role_comes_from_database_not_token(api, H, db):
    # token claims are not trusted for authorization: role is read from the user record each request
    tok = H["readonly"]["Authorization"].split()[1]
    payload = jwt.decode(tok, get_settings().jwt_secret, algorithms=["HS256"])
    payload["role"] = "admin"
    forged = jwt.encode(payload, get_settings().jwt_secret, algorithm="HS256")
    assert api.get("/api/admin/users", headers={"Authorization": f"Bearer {forged}"}).status_code == 403


def test_lockout_after_failed_logins(api, H):
    r = api.post("/api/admin/users", headers=H["admin"], json={"email": "lockme@synthetic.example", "full_name": "Lock Me",
                                                               "role": "readonly", "password": PASSWORD, "client_ids": []})
    assert r.status_code == 200, r.text
    for _ in range(5):
        assert api.post("/api/auth/login", json={"email": "lockme@synthetic.example", "password": "wrong-password-1A"}).status_code == 401
    assert api.post("/api/auth/login", json={"email": "lockme@synthetic.example", "password": PASSWORD}).status_code == 423


def test_weak_password_rejected(api, H):
    r = api.post("/api/admin/users", headers=H["admin"], json={"email": "weak@synthetic.example", "full_name": "Weak",
                                                               "role": "analyst", "password": "short", "client_ids": []})
    assert r.status_code in (400, 422)


def test_password_hash_never_returned(api, H):
    users = api.get("/api/admin/users", headers=H["admin"]).json()
    assert users and all("password_hash" not in u for u in users)
    me = api.get("/api/auth/me", headers=H["analyst"]).json()
    assert "password_hash" not in str(me)


@pytest.mark.parametrize("role,path,method,body", [
    ("readonly", "/api/clients", "post", {"name": "X", "code": "X"}),
    ("readonly", "/api/packages", "post", {"client_id": 1, "name": "x", "period_start": "2026-01-01", "period_end": "2026-03-31"}),
    ("readonly", "/api/values/bulk", "post", {"report_id": 1}),
    ("reviewer", "/api/reports/upload", "post", None),
    ("analyst", "/api/admin/users", "get", None),
    ("analyst", "/api/admin/settings", "put", {"ai.enabled": True}),
    ("reviewer", "/api/templates/1/run", "post", {"package_id": 1}),
    ("analyst", "/api/insights/1/review", "post", {"status": "approved"}),
])
def test_rbac_matrix_enforced(api, H, role, path, method, body):
    kw = {"json": body} if body is not None else {}
    if path.endswith("upload"):
        kw = {"data": {"client_id": 1}, "files": [("files", ("a.csv", b"a,b"))]}
    r = getattr(api, method)(path, headers=H[role], **kw)
    assert r.status_code == 403, (role, path, r.status_code, r.text)


def test_permission_matrix_invariants():
    assert PERMISSIONS["publish"] == {"admin", "reviewer"}, "analysts must not self-publish"
    assert "readonly" not in set().union(*(v for k, v in PERMISSIONS.items() if k != "read"))
    assert PERMISSIONS["manage_users"] == {"admin"}


def test_client_isolation(api, H):
    clients = api.get("/api/clients", headers=H["outsider"]).json()
    assert clients == []
    alpha = next(c for c in api.get("/api/clients", headers=H["analyst"]).json() if c["name"] == "Synthetic Family Office Alpha")
    assert api.get(f"/api/clients/{alpha['id']}", headers=H["outsider"]).status_code == 404
    assert api.get("/api/portfolios", headers=H["outsider"], params={"client_id": alpha["id"]}).json() in ([], {"detail": "Not found"}) or \
        api.get("/api/portfolios", headers=H["outsider"], params={"client_id": alpha["id"]}).status_code == 404
    r = api.post("/api/reports/upload", headers=H["outsider"], data={"client_id": alpha["id"]}, files=[("files", ("a.csv", b"a,b\n1,2"))])
    assert r.status_code == 404
    r = api.post("/api/packages", headers=H["outsider"], json={"client_id": alpha["id"], "name": "x", "period_start": "2026-01-01",
                                                               "period_end": "2026-03-31"})
    assert r.status_code == 404
    assert api.get("/api/dashboard", headers=H["outsider"]).json()["total_clients"] == 0


def test_upload_rejects_unsupported_and_oversized(api, H):
    alpha = next(c for c in api.get("/api/clients", headers=H["analyst"]).json() if c["name"] == "Synthetic Family Office Alpha")
    r = api.post("/api/reports/upload", headers=H["analyst"], data={"client_id": alpha["id"]},
                 files=[("files", ("evil.exe", b"MZ\x90\x00binary")), ("files", ("empty.csv", b""))])
    assert r.status_code == 200
    assert all(x["status"] == "rejected" for x in r.json())


def test_storage_is_encrypted_at_rest(api, H, db):
    from app.models import UploadedReport
    from app.storage import get_storage
    rep = db.query(UploadedReport).filter(UploadedReport.storage_key.isnot(None)).first()
    if rep is None:
        pytest.skip("no stored report yet")
    st = get_storage()
    raw = (st.root / rep.storage_key).read_bytes()
    assert b"SYNTHETIC" not in raw and b"%PDF" not in raw[:10]
    assert st.get(rep.storage_key)[:4] in (b"%PDF", b"PK\x03\x04") or b"SYNTHETIC" in st.get(rep.storage_key)


def test_storage_path_traversal_blocked():
    from app.storage import get_storage
    with pytest.raises(Exception):
        get_storage().get("../../etc/passwd")


def test_audit_log_records_logins_and_is_admin_only(api, H):
    assert api.get("/api/admin/audit-logs", headers=H["reviewer"]).status_code == 403
    logs = api.get("/api/admin/audit-logs", headers=H["admin"], params={"action": "auth.login"}).json()
    items = logs["items"] if isinstance(logs, dict) else logs
    assert items


def test_security_headers(api):
    r = api.get("/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Frame-Options"] == "DENY"
    assert r.json()["database"] == "ok"


def test_production_refuses_dev_secrets(monkeypatch):
    from app import config
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.delenv("FILE_ENCRYPTION_KEY", raising=False)
    s = config.Settings(environment="production", jwt_secret=config.DEV_JWT_SECRET, file_encryption_key=config.DEV_FILE_KEY, tasks_eager=True)
    probs = config.production_problems(s)
    assert len(probs) == 3
    ok = config.Settings(environment="production", jwt_secret="x" * 48, file_encryption_key="A" * 44, tasks_eager=False,
                         cors_origins=["https://portfolio.example"])
    assert config.production_problems(ok) == []
