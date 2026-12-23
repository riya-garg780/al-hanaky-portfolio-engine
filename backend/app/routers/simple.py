"""API for the main screens: Dashboard, Clients, Reports, Excel, Comparison & Benchmarks."""
from __future__ import annotations

import csv
import datetime as dt
import io
from decimal import Decimal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..api_utils import client_ip, get_or_404, to_dict
from ..audit import audit
from ..catalog import METRICS
from ..config import get_settings
from ..db import get_db
from ..models import (
    Benchmark,
    BenchmarkDataset,
    BenchmarkObservation,
    Client,
    ExcelTemplate,
    ExtractedValue,
    FinancialMetric,
    GeneratedReport,
    Holding,
    ReconciliationException,
    TemplateMapping,
    TemplateRun,
    UploadedReport,
    User,
)
from ..security import accessible_client_ids, ensure_client_access, require
from ..services import analytics, benchmarks, simple
from ..services.excel_engine import META_FIELDS, TemplateError, analyze_workbook
from ..services.excel_service import _src_text, run_template, store_output
from ..services.exports import analysis_pdf, analysis_workbook
from ..services.extraction.readers import SUPPORTED_EXTENSIONS, UnsupportedDocument, detect_file_type
from ..storage import get_storage, sha256_bytes

router = APIRouter(prefix="/api/simple", tags=["main screens"])

KEY_METRICS = ["opening_value", "closing_value", "contributions", "withdrawals", "investment_income", "total_fees", "period_return"]
OPEN_QUERY = ("critical", "warning")


def _scope(db: Session, user: User):
    return accessible_client_ids(db, user)


def _queries(db: Session, report_ids: list[int]) -> dict[int, int]:
    if not report_ids:
        return {}
    return dict(db.execute(select(ReconciliationException.report_id, func.count()).where(
        ReconciliationException.report_id.in_(report_ids), ReconciliationException.status == "open",
        ReconciliationException.severity.in_(OPEN_QUERY)).group_by(ReconciliationException.report_id)).all())


def _key_figures(db: Session, report_ids: list[int]) -> dict[int, dict]:
    out: dict[int, dict] = {rid: {} for rid in report_ids}
    if report_ids:
        for fm in db.execute(select(FinancialMetric).where(FinancialMetric.report_id.in_(report_ids), FinancialMetric.dimension.is_(None),
                                                           FinancialMetric.metric_code.in_(KEY_METRICS))).scalars():
            out[fm.report_id][fm.metric_code] = float(fm.value)
    return out


def _report_row(r: UploadedReport, figs: dict, queries: int) -> dict:
    return {"id": r.id, "client_id": r.client_id, "filename": r.filename, "status": r.status, "error": r.error,
            "uploaded_at": r.created_at.isoformat() if r.created_at else None, "bank": r.manager.name if r.manager else None,
            "account": (r.detected or {}).get("account_number"), "period_start": r.period_start.isoformat() if r.period_start else None,
            "period_end": (r.period_end or r.report_date).isoformat() if (r.period_end or r.report_date) else None,
            "currency": r.currency, "file_type": r.file_type, "pages": r.page_count, "figures": figs, "queries": queries,
            "usable": r.status == "committed", "is_synthetic": r.is_synthetic}


def _rows(db: Session, reps: list[UploadedReport]) -> list[dict]:
    simple.mark_stale(db, reps)
    ids = [r.id for r in reps]
    figs, q = _key_figures(db, ids), _queries(db, ids)
    return [_report_row(r, figs.get(r.id, {}), q.get(r.id, 0)) for r in reps]


# ------------------------------------------------------------------ dashboard
@router.get("/summary")
def summary(db: Session = Depends(get_db), user: User = Depends(require("read"))):
    allowed = _scope(db, user)

    def sc(q, col):
        return q.where(col.in_(list(allowed) or [-1])) if allowed is not None else q

    clients = db.execute(sc(select(Client).where(Client.is_active.is_(True)).order_by(Client.name), Client.id)).scalars().all()
    cids = [c.id for c in clients]
    rep_counts = dict(db.execute(select(UploadedReport.client_id, func.count()).where(UploadedReport.client_id.in_(cids or [-1]),
                                                                                    UploadedReport.status != "duplicate")
                                 .group_by(UploadedReport.client_id)).all())
    last = dict(db.execute(select(UploadedReport.client_id, func.max(UploadedReport.created_at)).where(UploadedReport.client_id.in_(cids or [-1]))
                           .group_by(UploadedReport.client_id)).all())
    q_by_client = dict(db.execute(select(UploadedReport.client_id, func.count()).join(
        ReconciliationException, ReconciliationException.report_id == UploadedReport.id).where(
        UploadedReport.client_id.in_(cids or [-1]), ReconciliationException.status == "open",
        ReconciliationException.severity.in_(OPEN_QUERY)).group_by(UploadedReport.client_id)).all())
    by_status = dict(db.execute(select(UploadedReport.status, func.count()).where(UploadedReport.client_id.in_(cids or [-1]))
                                .group_by(UploadedReport.status)).all())
    outs = dict(db.execute(select(GeneratedReport.kind, func.count()).where(GeneratedReport.client_id.in_(cids or [-1]))
                           .group_by(GeneratedReport.kind)).all())
    recent = db.execute(select(UploadedReport).where(UploadedReport.client_id.in_(cids or [-1]), UploadedReport.status != "duplicate")
                        .order_by(UploadedReport.created_at.desc()).limit(10)).scalars().all()
    names = {c.id: c.name for c in clients}
    return {
        "counts": {"clients": len(clients), "reports": sum(rep_counts.values()),
                   "reports_ready": by_status.get("committed", 0), "reports_failed": by_status.get("failed", 0),
                   "reports_processing": by_status.get("uploaded", 0) + by_status.get("processing", 0),
                   "queries": sum(q_by_client.values()), "excel_files": outs.get("excel_workbook", 0),
                   "comparisons": outs.get("comparison", 0)},
        "clients": [{"id": c.id, "name": c.name, "client_type": c.client_type, "aum": float(c.aum) if c.aum is not None else None,
                     "currency": c.base_currency, "reports": rep_counts.get(c.id, 0), "queries": q_by_client.get(c.id, 0),
                     "last_upload": last[c.id].isoformat() if last.get(c.id) else None} for c in clients],
        "recent_reports": [{**row, "client_name": names.get(row["client_id"])} for row in _rows(db, recent)],
    }


@router.delete("/clients/{cid}")
def delete_client(cid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require("manage_clients"))):
    c = get_or_404(db, Client, cid, user, "id")
    name = c.name
    counts = simple.cascade_delete(db, "clients", {cid})
    audit(db, user.id, "client.deleted", "client", cid, details={"name": name, "rows_deleted": counts}, ip=client_ip(request))
    db.commit()
    simple.delete_stored_files(db)
    return {"deleted": name}


# ------------------------------------------------------------------ reports
@router.get("/clients/{cid}/reports")
def client_reports(cid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    ensure_client_access(db, user, cid)
    reps = db.execute(select(UploadedReport).where(UploadedReport.client_id == cid, UploadedReport.status != "duplicate")
                      .order_by(UploadedReport.created_at.desc())).scalars().all()
    return _rows(db, reps)


@router.post("/clients/{cid}/reports")
async def upload_reports(cid: int, request: Request, background: BackgroundTasks, files: list[UploadFile] = File(...),
                         db: Session = Depends(get_db), user: User = Depends(require("upload"))):
    ensure_client_access(db, user, cid)
    get_or_404(db, Client, cid, user, "id")
    max_mb = get_settings().max_upload_mb
    out = []
    for f in files:
        data = await f.read()
        name = f.filename or "upload"
        if not data:
            out.append({"filename": name, "status": "rejected", "error": "The file is empty"})
            continue
        if len(data) > max_mb * 1024 * 1024:
            out.append({"filename": name, "status": "rejected", "error": f"The file is larger than {max_mb} MB"})
            continue
        try:
            ftype = detect_file_type(name, data)
        except UnsupportedDocument:
            out.append({"filename": name, "status": "rejected",
                        "error": "This file type is not supported. Use PDF, Excel (xlsx/xls), CSV or an image (PNG/JPG/TIFF)."})
            continue
        digest = sha256_bytes(data)
        dup = db.execute(select(UploadedReport).where(UploadedReport.client_id == cid, UploadedReport.sha256 == digest,
                                                      UploadedReport.status != "duplicate")).scalars().first()
        if dup:
            out.append({"filename": name, "status": "rejected", "error": f"This exact file was already uploaded for this client ({dup.filename})",
                        "existing_id": dup.id})
            continue
        rep = UploadedReport(client_id=cid, filename=name, content_type=f.content_type, file_type=ftype, sha256=digest, size_bytes=len(data),
                             uploaded_by=user.id, storage_key=get_storage().put(data, f"reports/{cid}", name))
        db.add(rep)
        db.flush()
        audit(db, user.id, "report.uploaded", "uploaded_report", rep.id, client_id=cid, details={"filename": name, "sha256": digest},
              ip=client_ip(request))
        db.commit()
        background.add_task(simple.process_in_background, rep.id, user.id)
        out.append({"id": rep.id, "filename": name, "status": "uploaded"})
    return out


@router.get("/reports/{rid}")
def report_detail(rid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    r = get_or_404(db, UploadedReport, rid, user)
    row = _rows(db, [r])[0]
    vals = db.execute(select(ExtractedValue).where(ExtractedValue.report_id == rid).order_by(ExtractedValue.page, ExtractedValue.id)).scalars().all()
    row["values"] = [{"id": v.id, "kind": v.kind, "label": v.raw_label, "raw": v.raw_value,
                      "field": METRICS.get(v.metric_code or "", {}).get("name") or (v.metric_code or None),
                      "dimension": v.dimension, "value": float(v.std_value) if v.std_value is not None else None,
                      "corrected": float(v.override_value) if v.override_value is not None else None, "reason": v.override_reason,
                      "unit": v.unit, "page": v.page, "where": v.source_ref, "accepted": v.status == "approved",
                      "issues": [i.get("message") for i in v.issues or [] if i.get("severity") in OPEN_QUERY]}
                     for v in vals if v.kind != "holding"]
    hold = db.execute(select(Holding).where(Holding.report_id == rid).order_by(Holding.market_value.desc())).scalars().all()
    tot = sum(float(h.market_value) for h in hold if h.market_value is not None)
    row["holdings"] = [{"name": h.name, "isin": h.isin, "asset_class": h.asset_class, "currency": h.currency,
                        "market_value": float(h.market_value) if h.market_value is not None else None,
                        "weight": float(h.weight) if h.weight is not None else (float(h.market_value) / tot if h.market_value is not None and tot else None)}
                       for h in hold]
    row["query_list"] = [{"id": e.id, "severity": e.severity, "message": e.message} for e in db.execute(
        select(ReconciliationException).where(ReconciliationException.report_id == rid, ReconciliationException.status == "open")
        .order_by(ReconciliationException.severity)).scalars() if e.severity in OPEN_QUERY]
    return row


@router.post("/reports/{rid}/retry")
def retry_report(rid: int, background: BackgroundTasks, db: Session = Depends(get_db), user: User = Depends(require("upload"))):
    r = get_or_404(db, UploadedReport, rid, user)
    r.status, r.error, r.processed_at = "uploaded", None, None
    r.created_at = dt.datetime.now(dt.timezone.utc)
    db.commit()
    background.add_task(simple.process_in_background, r.id, user.id)
    return {"id": r.id, "status": "uploaded"}


@router.delete("/reports/{rid}")
def delete_report(rid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require("upload"))):
    r = get_or_404(db, UploadedReport, rid, user)
    cid, name = r.client_id, r.filename
    simple.cascade_delete(db, "uploaded_reports", {rid})
    audit(db, user.id, "report.deleted", "uploaded_report", rid, client_id=cid, details={"filename": name}, ip=client_ip(request))
    db.commit()
    simple.delete_stored_files(db)
    return {"deleted": name}


class Correction(BaseModel):
    value: Decimal
    reason: str


@router.put("/values/{vid}")
def correct_value(vid: int, body: Correction, db: Session = Depends(get_db), user: User = Depends(require("upload"))):
    ev = get_or_404(db, ExtractedValue, vid)
    rep = get_or_404(db, UploadedReport, ev.report_id, user)
    if not body.reason.strip():
        raise HTTPException(400, "Give a reason for the correction")
    before = str(ev.override_value if ev.override_value is not None else ev.std_value)
    simple.correct_value(db, ev, body.value, body.reason.strip(), user.id)
    audit(db, user.id, "value.corrected", "extracted_value", ev.id, client_id=rep.client_id,
          details={"before": before, "after": str(body.value), "reason": body.reason, "original_kept": str(ev.std_value)})
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ excel
def _fields(db: Session, t: ExcelTemplate) -> list[dict]:
    maps = db.execute(select(TemplateMapping).where(TemplateMapping.template_id == t.id)).scalars().all()
    return [{"sheet": m.sheet, "cell": m.cell, "label": m.label, "type": m.mapping_type,
             "field": META_FIELDS.get(m.metric_code) or METRICS.get(m.metric_code or "", {}).get("name") or m.metric_code}
            for m in maps if m.metric_code or m.mapping_type == "holdings_table"]


def _refresh_mappings(db: Session, t: ExcelTemplate, user: User) -> None:
    """Detect the cells to fill from the template's labels, matched against the client's current accounts."""
    from .excel import _create_suggestions

    db.execute(delete(TemplateMapping).where(TemplateMapping.template_id == t.id))
    db.flush()
    _create_suggestions(db, t, get_storage().get(t.storage_key), user.id)
    db.flush()
    for m in db.execute(select(TemplateMapping).where(TemplateMapping.template_id == t.id)).scalars():
        if m.metric_code or m.mapping_type == "holdings_table":
            m.status, m.approved_by = "approved", user.id
        else:
            m.status = "rejected"
    t.status = "approved"
    db.flush()


@router.get("/clients/{cid}/excel")
def list_excel(cid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    ensure_client_access(db, user, cid)
    tpls = db.execute(select(ExcelTemplate).where(ExcelTemplate.client_id == cid, ExcelTemplate.status != "archived")
                      .order_by(ExcelTemplate.created_at.desc())).scalars().all()
    out = []
    for t in tpls:
        runs = db.execute(select(TemplateRun).where(TemplateRun.template_id == t.id).order_by(TemplateRun.id.desc()).limit(10)).scalars().all()
        outs = {g.id: g for g in db.execute(select(GeneratedReport).where(GeneratedReport.id.in_([r.output_report_id for r in runs if r.output_report_id] or [-1]))).scalars()}
        out.append({"id": t.id, "name": t.name, "filename": t.filename, "uploaded_at": t.created_at.isoformat(), "fields": _fields(db, t),
                    "fills": [{"id": r.id, "at": r.created_at.isoformat(), "status": r.status, "cells": (r.validation or {}).get("cells_written"),
                               "reports": (r.validation or {}).get("source_reports"),
                               "output": {"id": outs[r.output_report_id].id, "filename": outs[r.output_report_id].filename} if r.output_report_id in outs else None}
                              for r in runs]})
    return out


@router.post("/clients/{cid}/excel")
async def upload_excel(cid: int, file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require("run_excel"))):
    ensure_client_access(db, user, cid)
    data = await file.read()
    try:
        analysis = analyze_workbook(data, file.filename or "")
    except TemplateError as exc:
        raise HTTPException(400, str(exc))
    name = (file.filename or "Template").rsplit(".", 1)[0]
    prev = db.execute(select(ExcelTemplate).where(ExcelTemplate.client_id == cid, ExcelTemplate.name == name)
                      .order_by(ExcelTemplate.version.desc())).scalars().first()
    t = ExcelTemplate(client_id=cid, name=name, version=(prev.version + 1) if prev else 1, filename=file.filename or "template.xlsx",
                      storage_key=get_storage().put(data, f"templates/{cid}", file.filename or "template.xlsx"), sha256=sha256_bytes(data),
                      analysis=analysis, uploaded_by=user.id)
    db.add(t)
    db.flush()
    if prev:
        prev.status = "archived"
    _refresh_mappings(db, t, user)
    audit(db, user.id, "template.uploaded", "excel_template", t.id, client_id=cid, details={"name": name, "version": t.version})
    db.commit()
    return {"id": t.id, "name": t.name, "fields": _fields(db, t)}


@router.delete("/excel/{tid}")
def delete_excel(tid: int, db: Session = Depends(get_db), user: User = Depends(require("run_excel"))):
    t = get_or_404(db, ExcelTemplate, tid, user)
    t.status = "archived"
    audit(db, user.id, "template.removed", "excel_template", t.id, client_id=t.client_id)
    db.commit()
    return {"ok": True}


class FillIn(BaseModel):
    report_ids: list[int]


def _usable_reports(db: Session, cid: int, ids: list[int], user: User) -> list[UploadedReport]:
    reps = []
    for rid in ids:
        r = get_or_404(db, UploadedReport, rid, user)
        if r.client_id != cid:
            raise HTTPException(400, "Report belongs to another client")
        if r.status != "committed":
            raise HTTPException(409, f"'{r.filename}' has no usable figures yet ({r.error or r.status})")
        reps.append(r)
    return reps


@router.post("/excel/{tid}/fill")
def fill_excel(tid: int, body: FillIn, db: Session = Depends(get_db), user: User = Depends(require("run_excel"))):
    t = get_or_404(db, ExcelTemplate, tid, user)
    if not body.report_ids:
        raise HTTPException(400, "Select at least one report")
    reps = _usable_reports(db, t.client_id, body.report_ids, user)
    pkgs = {r.package_id for r in reps}
    if len(pkgs) != 1:
        raise HTTPException(409, "The selected reports cover different periods. Choose reports for the same period to fill one workbook.")
    from ..models import ReportingPackage
    pkg = db.get(ReportingPackage, pkgs.pop())
    _refresh_mappings(db, t, user)
    ports = {r.portfolio_id for r in reps}
    try:
        run = run_template(db, t, pkg, user.id, report_ids=[r.id for r in reps], default_portfolio_id=ports.pop() if len(ports) == 1 else None)
    except ValueError as exc:
        db.rollback()
        msg = str(exc)
        if "no approved mappings" in msg:
            msg = ("No cells to fill were recognised in this Excel file. Put labels such as 'Closing value', 'Opening value', "
                   "'Total fees' or 'Return' next to the cells to fill (or bank names as column headers).")
        raise HTTPException(409, msg)
    run.validation = {**(run.validation or {}), "source_reports": [r.filename for r in reps]}
    out = db.get(GeneratedReport, run.output_report_id)
    audit(db, user.id, "template.filled", "template_run", run.id, client_id=t.client_id,
          details={"reports": [r.id for r in reps], "cells_written": run.validation.get("cells_written")})
    db.commit()
    filled = [{"sheet": a["sheet"], "cell": a["cell"], "field": a.get("metric"), "account": a.get("portfolio"),
               "value": a.get("new_value"), "source": _src_text(a.get("source"))}
              for a in run.change_log if not (a.get("source") or {}).get("cleared") and a.get("new_value") not in (None, "")]
    issues = [p["message"] if "sheet" not in p else f"{p['sheet']}!{p['cell']}: {p['message']}" for p in (run.validation or {}).get("problems", [])]
    issues += [f"{s['sheet']}!{s['cell']}: {s['reason']}" for s in (run.validation or {}).get("skipped", []) if "formula cell preserved" not in s["reason"]]
    issues += [i["message"] for i in (run.validation or {}).get("structure", {}).get("issues", [])]
    return {"run_id": run.id, "status": run.status, "output": {"id": out.id, "filename": out.filename}, "filled": filled, "issues": issues}


# ------------------------------------------------------------------ comparison & benchmarks
class CompareIn(BaseModel):
    report_ids: list[int]
    benchmark_id: int | None = None
    currency: str | None = None
    format: str | None = None  # xlsx | pdf (export only)


def _labels(reps: list[UploadedReport]) -> list[str]:
    labs = []
    for r in reps:
        end = r.period_end or r.report_date
        lab = f"{r.manager.name if r.manager else 'Report'} · {end:%b %Y}" if end else r.filename
        labs.append(lab)
    for i, lab in enumerate(labs):
        if labs.count(lab) > 1:
            labs[i] = f"{lab} ({reps[i].filename})"
    return labs


def _bench_status(db: Session, b: Benchmark) -> dict:
    ds = benchmarks.approved_dataset(db, b)
    rng = None
    if ds:
        lo, hi = db.execute(select(func.min(BenchmarkObservation.obs_date), func.max(BenchmarkObservation.obs_date))
                            .where(BenchmarkObservation.dataset_id == ds.id)).one()
        rng = [lo.isoformat() if lo else None, hi.isoformat() if hi else None]
    return {"id": b.id, "code": b.code, "name": b.name, "currency": b.currency, "asset_class": b.asset_class,
            "has_data": bool(ds), "data_range": rng, "source": ds.source_description if ds else None, "custom": b.client_id is not None}


def _missing_fx(db: Session, reps: list[UploadedReport], ccy: str) -> list[dict]:
    from ..services.fx import FxRateMissing, get_rate

    need = []
    for r in reps:
        d = r.report_date or r.period_end
        if r.currency and r.currency != ccy and d:
            try:
                get_rate(db, r.currency, ccy, d)
            except FxRateMissing:
                item = {"from_currency": r.currency, "to_currency": ccy, "date": d.isoformat()}
                if item not in need:
                    need.append(item)
    return need


def _run_compare(db: Session, cid: int, body: CompareIn, user: User) -> tuple[dict, list, list[UploadedReport]]:
    if not 2 <= len(body.report_ids) <= 3:
        raise HTTPException(400, "Select two or three reports")
    reps = _usable_reports(db, cid, body.report_ids, user)
    client = db.get(Client, cid)
    ccy = (body.currency or client.base_currency).upper()
    need = _missing_fx(db, reps, ccy)
    if need:
        raise HTTPException(409, "Exchange rate needed: " + "; ".join(f"1 {n['from_currency']} = ? {n['to_currency']} on {n['date']}" for n in need)
                            + ". Enter it on the screen (with its source) or compare in another currency.")
    try:
        comp = analytics.compare(db, [], None, ccy, report_ids=[r.id for r in reps], labels=_labels(reps))
    except analytics.AnalyticsError as exc:
        raise HTTPException(409, str(exc))
    bres: list = [None] * len(reps)
    if body.benchmark_id:
        bm = get_or_404(db, Benchmark, body.benchmark_id)
        for i, (snap, r) in enumerate(zip(comp["snapshots"], reps)):
            try:
                bres[i] = benchmarks.analyze(db, snap, bm, r.period_start, r.period_end or r.report_date)
            except Exception as exc:  # shown to the user, never filled in
                bres[i] = {"benchmark": {"name": bm.name}, "error": str(exc), "statistics": {}, "data_sources": [], "period": None}
    return comp, bres, reps


def _view(comp: dict, bres: list, reps: list[UploadedReport]) -> dict:
    t = comp["table"]
    pick = {"total_value", "absolute_return", "return_primary", "investment_income", "income_yield", "fees", "fee_drag",
            "capital_appreciation", "annualized_return", "volatility", "max_drawdown", "top1", "top10", "holding_count"}
    rows = [{k: r[k] for k in ("metric", "label", "format", "values", "explanation")}
            for sec in ("performance", "risk", "concentration") for r in t[sec] if r["metric"] in pick and any(v is not None for v in r["values"])]
    alloc = [{k: r[k] for k in ("metric", "label", "format", "values")} for r in t["allocation"]]
    bench = []
    for name, b in zip(comp["portfolios"], bres):
        if not b:
            continue
        per = b.get("period") or {}
        msgs = [c["message"] for c in b.get("consistency_checks", []) if c["status"] in ("warning", "error")]
        if b.get("error"):
            msgs.append(b["error"])
        bench.append({"report": name, "benchmark": b["benchmark"]["name"], "report_return": per.get("portfolio_return"),
                      "benchmark_return": per.get("benchmark_return"), "difference": per.get("excess_return"),
                      "period": f"{per.get('start')} to {per.get('end')}" if per else None,
                      "missing_months": per.get("missing_benchmark_months") or [], "notes": msgs})
    return {"columns": comp["portfolios"], "currency": comp["base_currency"], "rows": rows, "allocation": alloc, "benchmark": bench,
            "warnings": comp["warnings"], "notes": comp["limitations"],
            "top_holdings": [[{"name": h["name"], "weight": h["weight"]} for h in s["top_holdings"][:5]] for s in comp["snapshots"]],
            "sources": [r.filename for r in reps], "basis": comp["methodology_label"]}


@router.post("/clients/{cid}/compare")
def compare(cid: int, body: CompareIn, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    ensure_client_access(db, user, cid)
    if 2 <= len(body.report_ids) <= 3:
        reps = _usable_reports(db, cid, body.report_ids, user)
        ccy = (body.currency or db.get(Client, cid).base_currency).upper()
        need = _missing_fx(db, reps, ccy)
        if need:
            return {"needs_fx": need, "currency": ccy}
    comp, bres, reps = _run_compare(db, cid, body, user)
    return _view(comp, bres, reps)


class FxIn(BaseModel):
    from_currency: str
    to_currency: str
    date: dt.date
    rate: Decimal
    source: str


@router.post("/fx")
def add_fx(body: FxIn, db: Session = Depends(get_db), user: User = Depends(require("import_benchmarks"))):
    """An exchange rate entered by the user, with its source (e.g. 'SAMA reference rate 30 Sep 2026')."""
    from ..models import FxRate
    if body.rate <= 0:
        raise HTTPException(400, "The rate must be greater than zero")
    if not body.source.strip():
        raise HTTPException(400, "Say where the rate comes from")
    f, t = body.from_currency.upper()[:3], body.to_currency.upper()[:3]
    r = FxRate(rate_date=body.date, base_currency=f, quote_currency=t, rate=body.rate, source=f"{body.source.strip()} (entered by {user.email})"[:100])
    db.add(r)
    db.flush()
    audit(db, user.id, "fx.entered", "fx_rate", r.id, details={"pair": f"{f}/{t}", "date": body.date.isoformat(), "rate": str(body.rate),
                                                                "source": body.source})
    db.commit()
    return {"id": r.id, "pair": f"{f}/{t}", "rate": float(r.rate), "date": body.date.isoformat()}


@router.post("/clients/{cid}/compare/export")
def export_compare(cid: int, body: CompareIn, db: Session = Depends(get_db), user: User = Depends(require("run_analysis"))):
    ensure_client_access(db, user, cid)
    comp, bres, reps = _run_compare(db, cid, body, user)
    client = db.get(Client, cid)
    fmt = (body.format or "xlsx").lower()
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    period = ", ".join(sorted({f"{(r.period_end or r.report_date):%d %b %Y}" for r in reps}))
    if fmt == "pdf":
        data = analysis_pdf(comp, bres, None, client.name, period, "Prepared from the uploaded reports")
    elif fmt == "xlsx":
        data = analysis_workbook(comp, bres)
    else:
        raise HTTPException(400, "format must be xlsx or pdf")
    g = store_output(db, client_id=cid, package_id=None, kind="comparison", title=f"Comparison — {' vs '.join(comp['portfolios'])}",
                     filename=f"{client.code}_Comparison_{stamp}.{fmt}", data=data, user_id=user.id,
                     meta={"report_ids": [r.id for r in reps], "benchmark_id": body.benchmark_id})
    audit(db, user.id, "comparison.exported", "generated_report", g.id, client_id=cid, details={"format": fmt, "reports": body.report_ids})
    db.commit()
    return {"id": g.id, "filename": g.filename}


@router.get("/benchmarks")
def list_benchmarks(client_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(Benchmark).where(Benchmark.is_active.is_(True), Benchmark.is_composite.is_(False))
    bms = [b for b in db.execute(q.order_by(Benchmark.name)).scalars() if b.client_id is None or b.client_id == client_id]
    return [_bench_status(db, b) for b in bms]


class BenchmarkIn(BaseModel):
    name: str
    currency: str = "USD"
    client_id: int | None = None


@router.post("/benchmarks")
def create_benchmark(body: BenchmarkIn, db: Session = Depends(get_db), user: User = Depends(require("import_benchmarks"))):
    if not body.name.strip():
        raise HTTPException(400, "Name is required")
    if body.client_id:
        ensure_client_access(db, user, body.client_id)
    import re
    code = ("CUSTOM_" + "_".join(re.findall(r"[A-Za-z0-9]+", body.name.upper())))[:40]
    if db.execute(select(Benchmark).where((Benchmark.code == code) | (Benchmark.name == body.name.strip()))).scalars().first():
        raise HTTPException(409, "A benchmark with this name already exists")
    b = Benchmark(code=code, name=body.name.strip(), family="Custom", asset_class="Multi-asset", region="—", currency=body.currency.upper(),
                  client_id=body.client_id, license_required=False)
    db.add(b)
    audit(db, user.id, "benchmark.created", "benchmark", code, client_id=body.client_id, details={"name": b.name})
    db.commit()
    return _bench_status(db, b)


@router.post("/benchmarks/{bid}/data")
async def upload_benchmark_data(bid: int, source: str = Form(""), file: UploadFile = File(...), db: Session = Depends(get_db),
                                user: User = Depends(require("import_benchmarks"))):
    """CSV with a date column and a 'return' (monthly, e.g. 0.012 or 1.2%) or 'level' column. The file's source is recorded."""
    b = get_or_404(db, Benchmark, bid)
    if not source.strip():
        raise HTTPException(400, "Say where the data comes from (e.g. 'Bloomberg export 2026-12-01')")
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    lines = [l for l in raw.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    rd = csv.reader(lines)
    rows = list(rd)
    if not rows:
        raise HTTPException(400, "The file is empty")
    head = [h.strip().lower() for h in rows[0]]
    if "date" not in head or not ({"return", "level"} & set(head)):
        raise HTTPException(400, "The CSV needs a 'date' column and a 'return' or 'level' column")
    body_rows = [r for r in rows[1:] if any(c.strip() for c in r)]
    if "benchmark_code" in head:  # a multi-benchmark export: keep this benchmark's rows
        k = head.index("benchmark_code")
        codes = {r[k].strip().upper() for r in body_rows if len(r) > k}
        if b.code in codes:
            body_rows = [r for r in body_rows if len(r) > k and r[k].strip().upper() == b.code]
        elif len(codes) > 1:
            raise HTTPException(400, f"The file contains several benchmarks ({', '.join(sorted(codes))}) but not {b.code}; "
                                     "upload one benchmark per file")
        head = head[:k] + head[k + 1:]
        body_rows = [r[:k] + r[k + 1:] for r in body_rows]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["benchmark_code"] + head)
    for r in body_rows:
        w.writerow([b.code] + r)
    try:
        dss = benchmarks.import_csv(db, buf.getvalue().encode(), "Manual upload", source.strip(), user.id, file.filename or "")
    except benchmarks.BenchmarkError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    ds = dss[0]
    if ds.status == "rejected":
        db.commit()
        raise HTTPException(400, "The data failed checks: " + "; ".join(ds.validation.get("errors", [])))
    for old in db.execute(select(BenchmarkDataset).where(BenchmarkDataset.benchmark_id == b.id, BenchmarkDataset.status == "approved")).scalars():
        old.status = "superseded"
    ds.status, ds.approved_by = "approved", user.id
    audit(db, user.id, "benchmark.data_uploaded", "benchmark_dataset", ds.id, details={"benchmark": b.code, "source": source, "rows": ds.row_count})
    db.commit()
    return {**_bench_status(db, b), "rows": ds.row_count, "warnings": ds.validation.get("warnings", [])}
