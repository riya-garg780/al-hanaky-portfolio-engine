from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .models import AuditLog


def _jsonable(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


def audit(db: Session, user_id: int | None, action: str, entity: str | None = None, entity_id: Any = None,
          client_id: int | None = None, details: dict | None = None, ip: str | None = None) -> None:
    """Append an audit record. Caller commits (so the audit entry is atomic with the change)."""
    db.add(AuditLog(user_id=user_id, action=action, entity=entity, entity_id=None if entity_id is None else str(entity_id),
                    client_id=client_id, details=_jsonable(details or {}), ip_address=ip))
