"""Simplified workflow used by the main screens: Clients -> Reports -> Excel / Comparison.

After an upload the report is read, and every figure that was read cleanly is accepted automatically and stored with its
source (file, page, location). Figures that conflict or could not be read reliably are NOT accepted and are listed as
queries; nothing is estimated or altered. Users can correct any figure afterwards (the original is kept).
"""
from __future__ import annotations

import datetime as dt
import logging
from collections import defaultdict

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..db import Base, SessionLocal
from ..models import (
    CashFlow,
    Client,
    ExtractedValue,
    FinancialMetric,
    Holding,
    InvestmentManager,
    Portfolio,
    ReconciliationException,
    ReportingPackage,
    ReportingPeriod,
    Transaction,
    UploadedReport,
)
from ..storage import get_storage
from .commit import materialize_report

log = logging.getLogger(__name__)

STALE_AFTER = dt.timedelta(minutes=10)
NOT_ACCEPTED = {"conflict", "unreadable", "missing_value"}
KEEP_TABLES = {"users", "audit_logs", "securities", "investment_managers", "data_providers", "fx_rates",
               "asset_classifications", "platform_settings"}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


# ------------------------------------------------------------------ processing
def _unique_portfolio_name(db: Session, client_id: int, base: str) -> str:
    names = set(db.execute(select(Portfolio.name).where(Portfolio.client_id == client_id)).scalars())
    name, n = base, 2
    while name in names:
        name, n = f"{base} ({n})", n + 1
    return name


def _ensure_package(db: Session, rep: UploadedReport) -> ReportingPackage:
    from .extraction.engine import get_or_create_period

    if rep.period_id is None:
        d = rep.report_date
        rep.period_id = get_or_create_period(db, rep.client_id, rep.period_start or d, d).id
    per = db.get(ReportingPeriod, rep.period_id)
    pkg = db.execute(select(ReportingPackage).where(ReportingPackage.client_id == rep.client_id,
                                                    ReportingPackage.period_id == per.id)).scalars().first()
    if pkg is None:
        pkg = ReportingPackage(client_id=rep.client_id, period_id=per.id, name=per.label, status="data_extracted")
        db.add(pkg)
        db.flush()
    return pkg


def _resolve(db: Session, rep: UploadedReport, code: str, note: str, user_id: int | None) -> None:
    for e in db.execute(select(ReconciliationException).where(ReconciliationException.report_id == rep.id,
                                                              ReconciliationException.check_code == code,
                                                              ReconciliationException.status == "open")).scalars():
        e.status, e.resolution_note, e.resolved_by, e.resolved_at = "resolved", note, user_id, _now()


def clear_standardized(db: Session, report_id: int) -> None:
    for model in (Holding, FinancialMetric, Transaction, CashFlow):
        db.execute(delete(model).where(model.report_id == report_id))


def process_and_commit(db: Session, report_id: int, user_id: int | None) -> UploadedReport:
    from .extraction.engine import process_report

    clear_standardized(db, report_id)
    db.flush()
    rep = process_report(db, report_id)
    db.flush()
    if rep.status != "extracted":
        return rep
    if rep.report_date is None and rep.period_end is not None:
        rep.report_date = rep.period_end
        _resolve(db, rep, "report_date_missing", "Report date taken as the period end date shown in the document", user_id)
    if rep.report_date is None:
        rep.error = "The report date could not be found in the document, so its figures cannot be used yet."
        return rep
    if rep.portfolio_id is None:
        mgr = db.get(InvestmentManager, rep.manager_id) if rep.manager_id else None
        acct = (rep.detected or {}).get("account_number")
        base = " · ".join(x for x in [mgr.name if mgr else "Account", acct] if x)
        client = db.get(Client, rep.client_id)
        port = Portfolio(client_id=rep.client_id, manager_id=rep.manager_id, name=_unique_portfolio_name(db, rep.client_id, base),
                         account_number=acct, base_currency=rep.currency or client.base_currency)
        db.add(port)
        db.flush()
        rep.portfolio_id = port.id
        _resolve(db, rep, "portfolio_unidentified", f"Account set up automatically: {port.name}", user_id)
    rep.package_id = _ensure_package(db, rep).id
    for ev in db.execute(select(ExtractedValue).where(ExtractedValue.report_id == rep.id)).scalars():
        bad = any(i.get("code") in NOT_ACCEPTED for i in ev.issues or [])
        usable = ev.kind == "holding" or (ev.std_value is not None and (ev.metric_code or ev.kind == "transaction"))
        if usable and not bad and ev.status == "pending":
            ev.status, ev.reviewed_by, ev.reviewed_at = "approved", user_id, _now()
    db.flush()
    materialize_report(db, rep)
    rep.status = "committed"
    rep.error = None
    return rep


def process_in_background(report_id: int, user_id: int | None) -> None:
    db = SessionLocal()
    try:
        process_and_commit(db, report_id, user_id)
        db.commit()
    except Exception as exc:  # recorded on the report so the user sees it
        log.exception("processing report %s failed", report_id)
        db.rollback()
        rep = db.get(UploadedReport, report_id)
        if rep:
            rep.status, rep.error = "failed", f"Processing error: {exc}"
            db.commit()
    finally:
        db.close()


def mark_stale(db: Session, reports: list[UploadedReport]) -> None:
    changed = False
    for r in reports:
        if r.status in ("uploaded", "processing") and r.created_at and _now() - r.created_at > STALE_AFTER and not r.processed_at:
            r.status, r.error = "failed", "Processing was interrupted (for example by a restart). Click Retry."
            changed = True
    if changed:
        db.commit()


def correct_value(db: Session, ev: ExtractedValue, value, reason: str, user_id: int) -> UploadedReport:
    ev.override_value, ev.override_reason = value, reason
    ev.status, ev.reviewed_by, ev.reviewed_at = "approved", user_id, _now()
    rep = db.get(UploadedReport, ev.report_id)
    if rep.status == "committed":
        db.flush()
        materialize_report(db, rep)
    return rep


# ------------------------------------------------------------------ deletion
def cascade_delete(db: Session, table: str, ids: set[int]) -> dict[str, int]:
    """Delete rows and everything that depends on them. Audit records are kept (their client link is cleared)."""
    tables = Base.metadata.sorted_tables
    by_name = {t.name: t for t in tables}
    doomed: dict[str, set] = defaultdict(set)
    doomed[table] |= set(ids)
    changed = True
    while changed:
        changed = False
        for t in tables:
            if t.name in KEEP_TABLES or "id" not in t.c:
                continue
            for col in t.columns:
                for fk in col.foreign_keys:
                    parent = fk.column.table.name
                    if doomed.get(parent):
                        new = set(db.execute(select(t.c.id).where(col.in_(doomed[parent]))).scalars()) - doomed[t.name]
                        if new:
                            doomed[t.name] |= new
                            changed = True
    keys = []
    for name, col in (("uploaded_reports", "storage_key"), ("excel_templates", "storage_key"), ("generated_reports", "storage_key")):
        if doomed.get(name):
            t = by_name[name]
            keys += list(db.execute(select(t.c[col]).where(t.c.id.in_(doomed[name]))).scalars())
    if doomed.get("clients"):
        audit_t = by_name["audit_logs"]
        db.execute(update(audit_t).where(audit_t.c.client_id.in_(doomed["clients"])).values(client_id=None))
    counts = {}
    for t in reversed(tables):
        if t.name in KEEP_TABLES:
            continue
        if "id" in t.c:
            if doomed.get(t.name):
                for col in t.columns:  # break references between rows that are deleted together
                    if col.nullable and any(fk.column.table.name == t.name for fk in col.foreign_keys):
                        db.execute(update(t).where(t.c.id.in_(doomed[t.name])).values({col.name: None}))
                counts[t.name] = db.execute(delete(t).where(t.c.id.in_(doomed[t.name]))).rowcount
        else:
            for col in t.columns:
                for fk in col.foreign_keys:
                    if doomed.get(fk.column.table.name):
                        db.execute(delete(t).where(col.in_(doomed[fk.column.table.name])))
    db.flush()
    db.info.setdefault("delete_storage_keys", []).extend(k for k in keys if k)
    return counts


def delete_stored_files(db: Session) -> None:
    for k in db.info.pop("delete_storage_keys", []):
        try:
            get_storage().delete(k)
        except Exception:  # file already gone
            pass


def delete_users(db: Session, ids: set[int]) -> None:
    """Remove user accounts. Records they made stay; their user link is cleared (the audit log keeps the event)."""
    for t in Base.metadata.sorted_tables:
        for col in t.columns:
            if t.name != "users" and any(fk.column.table.name == "users" for fk in col.foreign_keys):
                if t.name == "user_client_access":
                    db.execute(delete(t).where(col.in_(ids)))
                elif col.nullable:
                    db.execute(update(t).where(col.in_(ids)).values({col.name: None}))
                else:
                    db.execute(delete(t).where(col.in_(ids)))
    users = Base.metadata.tables["users"]
    db.execute(delete(users).where(users.c.id.in_(ids)))
    db.flush()


def purge_synthetic(db: Session) -> dict:
    """Remove the artificial demo client(s) and their data, demo users' access, and empty leftover accounts."""
    out = {}
    ids = set(db.execute(select(Client.id).where(Client.is_synthetic.is_(True))).scalars())
    if ids:
        out["clients"] = len(ids)
        cascade_delete(db, "clients", ids)
    from ..models import User
    demo = set(db.execute(select(User.id).where(User.email.in_(["analyst@synthetic.example", "reviewer@synthetic.example",
                                                                "readonly@synthetic.example"]))).scalars())
    if demo:
        out["demo_users"] = len(demo)
        delete_users(db, demo)
    empty = set(db.execute(select(Portfolio.id).where(~Portfolio.id.in_(select(UploadedReport.portfolio_id).where(
        UploadedReport.portfolio_id.is_not(None))))).scalars())
    if empty:
        out["empty_accounts"] = len(empty)
        cascade_delete(db, "portfolios", empty)
    db.commit()
    delete_stored_files(db)
    return out
