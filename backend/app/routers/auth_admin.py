"""Authentication, users, permissions, platform settings, audit trail, jobs, schedules, monitoring."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..api_utils import client_ip, get_or_404, to_dict
from ..audit import audit
from ..db import get_db
from ..models import (
    AuditLog,
    Client,
    DataProvider,
    PlatformSetting,
    ProcessingJob,
    ReportingSchedule,
    User,
    UserClientAccess,
)
from ..security import (
    PERMISSIONS,
    ROLES,
    accessible_client_ids,
    create_token,
    get_current_user,
    hash_password,
    require,
    validate_password_strength,
    verify_password,
)
from ..services.llm import DEFAULT_SETTINGS, provider_status
from ..services.scheduling import next_run_after, period_bounds
from ..tasks import enqueue

router = APIRouter(prefix="/api")
LOCKOUT_AFTER = 5


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.execute(select(User).where(func.lower(User.email) == body.email.lower().strip())).scalars().first()
    if not user or not user.is_active:
        audit(db, None, "auth.login_failed", "user", None, details={"email": body.email}, ip=client_ip(request))
        db.commit()
        raise HTTPException(401, "Invalid credentials")
    if user.failed_logins >= LOCKOUT_AFTER:
        raise HTTPException(423, "Account locked after repeated failed logins — contact an administrator")
    if not verify_password(body.password, user.password_hash):
        user.failed_logins += 1
        audit(db, user.id, "auth.login_failed", "user", user.id, ip=client_ip(request))
        db.commit()
        raise HTTPException(401, "Invalid credentials")
    user.failed_logins = 0
    user.last_login_at = dt.datetime.now(dt.timezone.utc)
    audit(db, user.id, "auth.login", "user", user.id, ip=client_ip(request))
    db.commit()
    return {"access_token": create_token(user), "token_type": "bearer", "user": _user_out(db, user)}


class RegisterIn(BaseModel):
    full_name: str
    email: EmailStr
    password: str


def _setting(db: Session, key: str, default):
    row = db.get(PlatformSetting, key)
    return default if row is None or row.value is None else row.value


@router.get("/auth/signup-info")
def signup_info(db: Session = Depends(get_db)):
    domains = [d.strip().lstrip("@").lower() for d in str(_setting(db, "signup.email_domains", "")).split(",") if d.strip()]
    return {"enabled": bool(_setting(db, "signup.enabled", True)), "email_domains": domains}


@router.post("/auth/register")
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    """Anyone can create their own account (unless switched off); it can work with every client but not administer."""
    info = signup_info(db)
    if not info["enabled"]:
        raise HTTPException(403, "Creating accounts is switched off — ask an administrator for an account")
    email = body.email.lower().strip()
    if info["email_domains"] and email.rsplit("@", 1)[-1] not in info["email_domains"]:
        raise HTTPException(403, "Use your work email address (" + ", ".join("@" + d for d in info["email_domains"]) + ")")
    if not body.full_name.strip():
        raise HTTPException(400, "Enter your name")
    if db.execute(select(User).where(func.lower(User.email) == email)).scalars().first():
        raise HTTPException(409, "An account with this email already exists — sign in instead")
    validate_password_strength(body.password)
    u = User(email=email, full_name=body.full_name.strip()[:255], role="analyst", all_clients=True,
             password_hash=hash_password(body.password), is_active=True, last_login_at=dt.datetime.now(dt.timezone.utc))
    db.add(u)
    db.flush()
    audit(db, u.id, "user.registered", "user", u.id, ip=client_ip(request))
    db.commit()
    db.refresh(u)
    return {"access_token": create_token(u), "token_type": "bearer", "user": _user_out(db, u)}


def _user_out(db: Session, u: User) -> dict:
    d = to_dict(u)
    d["client_ids"] = [a.client_id for a in u.client_access]
    d["permissions"] = sorted(a for a, roles in PERMISSIONS.items() if u.role in roles)
    return d


@router.get("/auth/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _user_out(db, user)


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/auth/change-password")
def change_password(body: PasswordIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    validate_password_strength(body.new_password)
    user.password_hash = hash_password(body.new_password)
    audit(db, user.id, "auth.password_changed", "user", user.id)
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ users
class UserIn(BaseModel):
    email: EmailStr
    full_name: str
    role: str
    password: str | None = None
    client_ids: list[int] = []
    is_active: bool = True
    all_clients: bool = False


@router.get("/admin/users")
def list_users(db: Session = Depends(get_db), user: User = Depends(require("manage_users"))):
    return [_user_out(db, u) for u in db.execute(select(User).order_by(User.id)).scalars()]


@router.post("/admin/users")
def create_user(body: UserIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require("manage_users"))):
    if body.role not in ROLES:
        raise HTTPException(400, f"role must be one of {ROLES}")
    if db.execute(select(User).where(func.lower(User.email) == body.email.lower())).scalars().first():
        raise HTTPException(409, "Email already exists")
    if not body.password:
        raise HTTPException(400, "Password required")
    validate_password_strength(body.password)
    u = User(email=body.email.lower(), full_name=body.full_name, role=body.role, password_hash=hash_password(body.password), is_active=body.is_active,
             all_clients=body.all_clients)
    db.add(u)
    db.flush()
    for cid in body.client_ids:
        db.add(UserClientAccess(user_id=u.id, client_id=cid))
    audit(db, user.id, "user.created", "user", u.id, details={"role": body.role, "client_ids": body.client_ids}, ip=client_ip(request))
    db.commit()
    db.refresh(u)
    return _user_out(db, u)


@router.put("/admin/users/{uid}")
def update_user(uid: int, body: UserIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require("manage_users"))):
    u = get_or_404(db, User, uid)
    if body.role not in ROLES:
        raise HTTPException(400, "invalid role")
    if u.id == user.id and (body.role != "admin" or not body.is_active):
        raise HTTPException(400, "You cannot remove your own administrator access")
    before = {"role": u.role, "active": u.is_active, "clients": [a.client_id for a in u.client_access]}
    u.full_name, u.role, u.is_active, u.all_clients = body.full_name, body.role, body.is_active, body.all_clients
    if body.password:
        validate_password_strength(body.password)
        u.password_hash = hash_password(body.password)
        u.failed_logins = 0
    u.client_access.clear()
    db.flush()
    for cid in body.client_ids:
        db.add(UserClientAccess(user_id=u.id, client_id=cid))
    audit(db, user.id, "user.updated", "user", u.id, details={"before": before, "after": {"role": body.role, "active": body.is_active,
                                                                                         "clients": body.client_ids}}, ip=client_ip(request))
    db.commit()
    db.refresh(u)
    return _user_out(db, u)


@router.get("/admin/permissions")
def permissions(user: User = Depends(get_current_user)):
    return {"roles": ROLES, "matrix": {a: sorted(r) for a, r in PERMISSIONS.items()}}


# ------------------------------------------------------------------ settings
@router.get("/admin/settings")
def get_settings_api(db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    vals = dict(DEFAULT_SETTINGS)
    vals.update({"retention.days": None, "upload.max_mb": None, "signup.enabled": True, "signup.email_domains": ""})
    for s in db.execute(select(PlatformSetting)).scalars():
        vals[s.key] = s.value
    return {"settings": vals, "ai_status": provider_status(db)}


class SettingsIn(BaseModel):
    settings: dict


ALLOWED_SETTINGS = {"ai.enabled": bool, "ai.provider": str, "ai.allow_client_data": bool, "ai.allow_mapping_suggestions": bool,
                    "ai.effort": str, "retention.days": int, "upload.max_mb": int,
                    "signup.enabled": bool, "signup.email_domains": str}


@router.put("/admin/settings")
def put_settings(body: SettingsIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    for k, v in body.settings.items():
        if k not in ALLOWED_SETTINGS:
            raise HTTPException(400, f"Unknown setting {k}")
        if v is not None and not isinstance(v, ALLOWED_SETTINGS[k]):
            raise HTTPException(400, f"Setting {k} must be {ALLOWED_SETTINGS[k].__name__}")
        if k == "ai.provider" and v not in ("none", "anthropic"):
            raise HTTPException(400, "ai.provider must be 'none' or 'anthropic'")
        if k == "ai.effort" and v not in ("low", "medium", "high", "xhigh", "max"):
            raise HTTPException(400, "invalid effort")
        row = db.get(PlatformSetting, k)
        old = row.value if row else None
        if row:
            row.value, row.updated_by, row.updated_at = v, user.id, dt.datetime.now(dt.timezone.utc)
        else:
            db.add(PlatformSetting(key=k, value=v, updated_by=user.id))
        audit(db, user.id, "settings.updated", "platform_setting", k, details={"old": old, "new": v}, ip=client_ip(request))
    db.commit()
    return get_settings_api(db, user)


# ------------------------------------------------------------------ audit & jobs & monitoring
@router.get("/admin/audit-logs")
def audit_logs(entity: str | None = None, action: str | None = None, client_id: int | None = None, limit: int = 200,
               db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    q = select(AuditLog).order_by(AuditLog.at.desc()).limit(min(limit, 2000))
    if entity:
        q = q.where(AuditLog.entity == entity)
    if action:
        q = q.where(AuditLog.action.like(f"{action}%"))
    if client_id:
        q = q.where(AuditLog.client_id == client_id)
    users = {u.id: u.email for u in db.execute(select(User)).scalars()}
    return [{**to_dict(a), "user_email": users.get(a.user_id)} for a in db.execute(q).scalars()]


@router.get("/admin/jobs")
def jobs(status: str | None = None, limit: int = 100, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(ProcessingJob).order_by(ProcessingJob.id.desc()).limit(min(limit, 1000))
    allowed = accessible_client_ids(db, user)
    if allowed is not None:
        q = q.where(ProcessingJob.client_id.in_(list(allowed) or [-1]))
    if status:
        q = q.where(ProcessingJob.status == status)
    return [to_dict(j) for j in db.execute(q).scalars()]


@router.get("/admin/monitoring")
def monitoring(db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    from ..config import get_settings
    from ..models import ReconciliationException, UploadedReport

    jobs_by_status = dict(db.execute(select(ProcessingJob.status, func.count()).group_by(ProcessingJob.status)).all())
    last24 = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=24)
    failed24 = db.execute(select(func.count()).select_from(ProcessingJob).where(ProcessingJob.status == "failed",
                                                                                ProcessingJob.created_at >= last24)).scalar()
    durations = [(j.finished_at - j.started_at).total_seconds() for j in db.execute(
        select(ProcessingJob).where(ProcessingJob.finished_at.is_not(None), ProcessingJob.started_at.is_not(None))
        .order_by(ProcessingJob.id.desc()).limit(200)).scalars()]
    redis_ok = None
    try:
        import redis
        redis_ok = bool(redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=1).ping())
    except Exception:
        redis_ok = False
    return {"jobs_by_status": jobs_by_status, "failed_last_24h": failed24,
            "avg_job_seconds": round(sum(durations) / len(durations), 2) if durations else None,
            "reports_by_status": dict(db.execute(select(UploadedReport.status, func.count()).group_by(UploadedReport.status)).all()),
            "open_exceptions_by_severity": dict(db.execute(select(ReconciliationException.severity, func.count())
                                                           .where(ReconciliationException.status == "open")
                                                           .group_by(ReconciliationException.severity)).all()),
            "task_mode": "inline (TASKS_EAGER)" if get_settings().tasks_eager else "celery", "redis_reachable": redis_ok,
            "ai": provider_status(db)}


@router.post("/admin/retention/run")
def run_retention(db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    jid = enqueue(db, "retention", {}, user.id)
    audit(db, user.id, "retention.run", "processing_job", jid)
    db.commit()
    return to_dict(db.get(ProcessingJob, jid))


# ------------------------------------------------------------------ schedules
class ScheduleIn(BaseModel):
    client_id: int
    name: str
    frequency: str
    day_offset: int = 10
    template_id: int | None = None
    is_active: bool = True


@router.get("/admin/schedules")
def list_schedules(db: Session = Depends(get_db), user: User = Depends(require("read"))):
    allowed = accessible_client_ids(db, user)
    q = select(ReportingSchedule).order_by(ReportingSchedule.id)
    if allowed is not None:
        q = q.where(ReportingSchedule.client_id.in_(list(allowed) or [-1]))
    return [to_dict(s) for s in db.execute(q).scalars()]


@router.post("/admin/schedules")
def create_schedule(body: ScheduleIn, db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    if body.frequency not in ("monthly", "quarterly", "annual"):
        raise HTTPException(400, "frequency must be monthly, quarterly or annual")
    get_or_404(db, Client, body.client_id)
    _, end = period_bounds(body.frequency, dt.date.today())
    nxt = end + dt.timedelta(days=body.day_offset)
    if nxt < dt.date.today():
        nxt = next_run_after(body.frequency, end, body.day_offset)
    s = ReportingSchedule(**body.model_dump(), next_run_date=nxt)
    db.add(s)
    db.flush()
    audit(db, user.id, "schedule.created", "reporting_schedule", s.id, client_id=body.client_id)
    db.commit()
    return to_dict(s)


@router.put("/admin/schedules/{sid}")
def update_schedule(sid: int, body: ScheduleIn, db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    s = get_or_404(db, ReportingSchedule, sid)
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    audit(db, user.id, "schedule.updated", "reporting_schedule", s.id, client_id=s.client_id)
    db.commit()
    return to_dict(s)


@router.post("/admin/schedules/run-due")
def run_due(db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    jid = enqueue(db, "run_schedules", {}, user.id)
    return to_dict(db.get(ProcessingJob, jid))


# ------------------------------------------------------------------ data providers
class ProviderIn(BaseModel):
    name: str
    kind: str
    config: dict = {}
    secret_env_var: str | None = None
    enabled: bool = False
    license_note: str | None = None


@router.get("/admin/providers")
def list_providers(db: Session = Depends(get_db), user: User = Depends(require("read"))):
    import os
    out = []
    for p in db.execute(select(DataProvider).order_by(DataProvider.id)).scalars():
        d = to_dict(p)
        d["credentials_present"] = bool(p.secret_env_var and os.getenv(p.secret_env_var))
        out.append(d)
    return out


@router.post("/admin/providers")
def create_provider(body: ProviderIn, db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    if body.kind not in ("csv_import", "rest_api", "bloomberg", "msci", "sp", "tadawul"):
        raise HTTPException(400, "invalid provider kind")
    if any(k.lower() in ("api_key", "token", "password", "secret") for k in body.config):
        raise HTTPException(400, "Secrets must not be stored in provider config — reference an environment variable via secret_env_var")
    p = DataProvider(**body.model_dump())
    db.add(p)
    db.flush()
    audit(db, user.id, "provider.created", "data_provider", p.id, details={"name": p.name, "kind": p.kind})
    db.commit()
    return to_dict(p)


@router.put("/admin/providers/{pid}")
def update_provider(pid: int, body: ProviderIn, db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    p = get_or_404(db, DataProvider, pid)
    if any(k.lower() in ("api_key", "token", "password", "secret") for k in body.config):
        raise HTTPException(400, "Secrets must not be stored in provider config")
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    audit(db, user.id, "provider.updated", "data_provider", p.id, details={"enabled": p.enabled})
    db.commit()
    return to_dict(p)
