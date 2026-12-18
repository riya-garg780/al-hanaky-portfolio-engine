"""Automated reporting schedules and data-retention enforcement."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import AuditLog, ReportingPackage, ReportingSchedule, UploadedReport
from ..storage import get_storage
from .extraction.engine import get_or_create_period
from .llm import setting
from .normalize import month_end


def period_bounds(freq: str, ref: dt.date) -> tuple[dt.date, dt.date]:
    """The most recent complete period ending before `ref`."""
    if freq == "monthly":
        end = dt.date(ref.year, ref.month, 1) - dt.timedelta(days=1)
        return dt.date(end.year, end.month, 1), end
    if freq == "quarterly":
        q_start_month = 3 * ((ref.month - 1) // 3) + 1
        end = dt.date(ref.year, q_start_month, 1) - dt.timedelta(days=1)
        return dt.date(end.year, end.month - 2, 1), end
    end = dt.date(ref.year - 1, 12, 31)
    return dt.date(end.year, 1, 1), end


def next_run_after(freq: str, period_end: dt.date, offset: int) -> dt.date:
    months = {"monthly": 1, "quarterly": 3, "annual": 12}[freq]
    m = period_end.month + months
    y = period_end.year + (m - 1) // 12
    nxt_end = month_end(dt.date(y, (m - 1) % 12 + 1, 1))
    return nxt_end + dt.timedelta(days=offset)


def run_due_schedules(db: Session, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    created = []
    for s in db.execute(select(ReportingSchedule).where(ReportingSchedule.is_active.is_(True),
                                                        ReportingSchedule.next_run_date <= today)).scalars():
        start, end = period_bounds(s.frequency, s.next_run_date)
        period = get_or_create_period(db, s.client_id, start, end)
        name = f"{s.name} — {period.label}"
        exists = db.execute(select(ReportingPackage).where(ReportingPackage.client_id == s.client_id, ReportingPackage.period_id == period.id,
                                                           ReportingPackage.name == name)).scalars().first()
        if not exists:
            pkg = ReportingPackage(client_id=s.client_id, period_id=period.id, name=name, status="draft",
                                   notes=f"Created automatically by schedule #{s.id}; awaiting report uploads")
            db.add(pkg)
            db.flush()
            created.append(pkg.id)
            db.add(AuditLog(action="schedule.package_created", entity="reporting_package", entity_id=str(pkg.id), client_id=s.client_id,
                            details={"schedule_id": s.id}))
        s.last_run_at = dt.datetime.now(dt.timezone.utc)
        s.next_run_date = next_run_after(s.frequency, end, s.day_offset)
    db.commit()
    return {"packages_created": created}


def purge_expired(db: Session, today: dt.date | None = None) -> dict:
    """Delete stored source documents older than the retention period (records and audit trail are kept)."""
    days = setting(db, "retention.days") or get_settings().retention_days
    now = dt.datetime.combine(today, dt.time.min, dt.timezone.utc) if today else dt.datetime.now(dt.timezone.utc)
    cutoff = now - dt.timedelta(days=int(days))
    purged = 0
    for r in db.execute(select(UploadedReport).where(UploadedReport.created_at < cutoff, UploadedReport.storage_key != "")).scalars():
        get_storage().delete(r.storage_key)
        r.storage_key = ""
        r.status = r.status if r.status != "uploaded" else "purged"
        purged += 1
        db.add(AuditLog(action="retention.document_purged", entity="uploaded_report", entity_id=str(r.id), client_id=r.client_id,
                        details={"retention_days": days}))
    db.commit()
    return {"documents_purged": purged, "retention_days": days}
