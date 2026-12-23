"""Self sign-up and removal of the old demo accounts. SYNTHETIC data only."""
from __future__ import annotations

import uuid

from sqlalchemy import select


def _put(api, H, **kv):
    r = api.put("/api/admin/settings", headers=H["admin"], json={"settings": kv})
    assert r.status_code == 200, r.text


def test_register_and_work_with_all_clients(api, H):
    _put(api, H, **{"signup.enabled": True, "signup.email_domains": ""})
    assert api.get("/api/auth/signup-info").json() == {"enabled": True, "email_domains": []}
    email = f"new-{uuid.uuid4().hex[:6]}@synthetic.example"
    assert api.post("/api/auth/register", json={"full_name": "New Person", "email": email, "password": "short"}).status_code == 400
    r = api.post("/api/auth/register", json={"full_name": "New Person", "email": email, "password": "Synthetic-Pass-2026"})
    assert r.status_code == 200, r.text
    tok = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert r.json()["user"]["role"] == "analyst" and r.json()["user"]["all_clients"] is True
    assert api.post("/api/auth/register", json={"full_name": "x", "email": email.upper(), "password": "Synthetic-Pass-2026"}).status_code == 409
    # an existing client created by someone else is visible and usable
    c = api.post("/api/clients", headers=H["admin"], json={"name": f"Signup Visible {uuid.uuid4().hex[:4]} (SYNTHETIC)", "base_currency": "USD"}).json()
    assert api.get(f"/api/simple/clients/{c['id']}/reports", headers=tok).status_code == 200
    assert c["id"] in [x["id"] for x in api.get("/api/simple/summary", headers=tok).json()["clients"]]
    # but cannot administer
    assert api.get("/api/admin/users", headers=tok).status_code == 403
    assert api.delete(f"/api/simple/clients/{c['id']}", headers=tok).status_code == 403
    assert api.post("/api/auth/login", json={"email": email, "password": "Synthetic-Pass-2026"}).status_code == 200


def test_domain_restriction_and_switch_off(api, H):
    _put(api, H, **{"signup.email_domains": "allowed.example, @second.example"})
    body = {"full_name": "X", "password": "Synthetic-Pass-2026"}
    assert api.post("/api/auth/register", json={**body, "email": f"a{uuid.uuid4().hex[:5]}@other.example"}).status_code == 403
    assert api.post("/api/auth/register", json={**body, "email": f"a{uuid.uuid4().hex[:5]}@second.example"}).status_code == 200
    _put(api, H, **{"signup.enabled": False, "signup.email_domains": ""})
    assert api.get("/api/auth/signup-info").json()["enabled"] is False
    assert api.post("/api/auth/register", json={**body, "email": f"a{uuid.uuid4().hex[:5]}@allowed.example"}).status_code == 403
    _put(api, H, **{"signup.enabled": True})


def test_delete_users_keeps_audit_trail(db):
    """purge_synthetic removes the old demo accounts with delete_users; checked here on a throwaway account."""
    from app.models import AuditLog, User
    from app.security import hash_password
    from app.services.simple import delete_users

    u = User(email=f"gone-{uuid.uuid4().hex[:6]}@synthetic.example", full_name="Gone", role="readonly", password_hash=hash_password("x1234567890"))
    db.add(u)
    db.flush()
    db.add(AuditLog(user_id=u.id, action="auth.login", entity="user", entity_id=str(u.id)))
    db.commit()
    uid = u.id
    delete_users(db, {uid})
    db.commit()
    db.expire_all()
    assert db.get(User, uid) is None
    log = db.execute(select(AuditLog).where(AuditLog.action == "auth.login", AuditLog.entity_id == str(uid))).scalars().first()
    assert log is not None and log.user_id is None
