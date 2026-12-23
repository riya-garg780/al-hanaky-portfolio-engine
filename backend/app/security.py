"""Authentication (bcrypt + JWT), role-based permissions and client-level data isolation."""
from __future__ import annotations

import datetime as dt
from typing import Iterable

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import User, UserClientAccess

ROLES = ("admin", "analyst", "reviewer", "readonly")

# Permission matrix. Each action lists the roles allowed to perform it.
PERMISSIONS: dict[str, set[str]] = {
    "read": {"admin", "analyst", "reviewer", "readonly"},
    "upload": {"admin", "analyst"},
    "extract": {"admin", "analyst"},
    "review_data": {"admin", "analyst", "reviewer"},
    "edit_mappings": {"admin", "analyst"},
    "run_excel": {"admin", "analyst"},
    "run_analysis": {"admin", "analyst", "reviewer"},
    "approve_benchmark": {"admin", "analyst", "reviewer"},
    "generate_outputs": {"admin", "analyst"},
    "analyst_approve": {"admin", "analyst"},
    "publish": {"admin", "reviewer"},
    "reject": {"admin", "reviewer"},
    "resolve_exceptions": {"admin", "analyst", "reviewer"},
    "approve_insight": {"admin", "reviewer"},
    "manage_clients": {"admin"},
    "manage_users": {"admin"},
    "manage_platform": {"admin"},
    "import_benchmarks": {"admin", "analyst"},
    "approve_benchmark_data": {"admin", "reviewer"},
}

MIN_PASSWORD_LENGTH = 10
bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def validate_password_strength(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH or password.isalpha() or password.isdigit():
        raise HTTPException(400, f"Password must be at least {MIN_PASSWORD_LENGTH} characters and mix letters and digits")


def create_token(user: User) -> str:
    s = get_settings()
    now = dt.datetime.now(dt.timezone.utc)
    payload = {"sub": str(user.id), "role": user.role, "iat": now, "exp": now + dt.timedelta(minutes=s.jwt_expiry_minutes)}
    return jwt.encode(payload, s.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from exc


def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    token = creds.credentials if creds else None
    # query-string tokens are accepted only for browser file downloads (links cannot carry headers)
    if not token and request.method == "GET" and request.url.path.endswith(("/download", "/file")):
        token = request.query_params.get("token")
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    payload = decode_token(token)
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User inactive or not found")
    return user


def has_permission(user: User, action: str) -> bool:
    return user.role in PERMISSIONS.get(action, set())


def require(action: str):
    def dep(user: User = Depends(get_current_user)) -> User:
        if not has_permission(user, action):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Role '{user.role}' may not perform '{action}'")
        return user

    return dep


def accessible_client_ids(db: Session, user: User) -> set[int] | None:
    """None means unrestricted (administrators)."""
    if user.role == "admin" or user.all_clients:
        return None
    rows = db.execute(select(UserClientAccess.client_id).where(UserClientAccess.user_id == user.id)).scalars()
    return set(rows)


def ensure_client_access(db: Session, user: User, client_id: int | None) -> None:
    if client_id is None:
        return
    allowed = accessible_client_ids(db, user)
    if allowed is not None and client_id not in allowed:
        # 404 rather than 403 so the existence of other clients' data is not disclosed.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


def filter_clients(query, column, allowed: Iterable[int] | None):
    if allowed is None:
        return query
    return query.where(column.in_(list(allowed) or [-1]))
