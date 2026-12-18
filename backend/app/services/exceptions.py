from __future__ import annotations

from decimal import Decimal

from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..models import ReconciliationException


def add_exception(db: Session, *, check_code: str, severity: str, message: str, category: str = "reconciliation",
                  package_id: int | None = None, report_id: int | None = None, portfolio_id: int | None = None,
                  template_run_id: int | None = None, expected=None, actual=None, details: dict | None = None) -> ReconciliationException:
    def d(x):
        return None if x is None else Decimal(str(x))
    exp, act = d(expected), d(actual)
    exc = ReconciliationException(check_code=check_code, severity=severity, message=message, category=category,
                                  package_id=package_id, report_id=report_id, portfolio_id=portfolio_id,
                                  template_run_id=template_run_id, expected=exp, actual=act,
                                  difference=(act - exp) if exp is not None and act is not None else None,
                                  details=details or {})
    db.add(exc)
    return exc


def clear_open_exceptions(db: Session, *, category: str, report_id: int | None = None, package_id: int | None = None,
                          template_run_id: int | None = None) -> None:
    """Remove *open* exceptions before a re-run. Resolved/accepted ones are kept as history."""
    q = delete(ReconciliationException).where(ReconciliationException.category == category,
                                              ReconciliationException.status == "open")
    if report_id is not None:
        q = q.where(ReconciliationException.report_id == report_id)
    if package_id is not None:
        q = q.where(ReconciliationException.package_id == package_id)
    if template_run_id is not None:
        q = q.where(ReconciliationException.template_run_id == template_run_id)
    db.execute(q)
