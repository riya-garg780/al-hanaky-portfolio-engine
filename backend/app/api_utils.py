from __future__ import annotations

import datetime as dt
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import inspect
from sqlalchemy.orm import Session

from .models import User
from .security import ensure_client_access


def to_dict(obj, exclude: set[str] = frozenset()) -> dict:
    out = {}
    for c in inspect(obj).mapper.column_attrs:
        if c.key in exclude or c.key == "password_hash":
            continue
        v = getattr(obj, c.key)
        if isinstance(v, Decimal):
            v = float(v)
        elif isinstance(v, (dt.date, dt.datetime)):
            v = v.isoformat()
        out[c.key] = v
    return out


def get_or_404(db: Session, model, oid: int, user: User | None = None, client_attr: str = "client_id"):
    obj = db.get(model, oid)
    if obj is None:
        raise HTTPException(404, f"{model.__name__} not found")
    if user is not None and hasattr(obj, client_attr):
        ensure_client_access(db, user, getattr(obj, client_attr))
    return obj


def client_ip(request) -> str | None:
    return request.client.host if request and request.client else None
