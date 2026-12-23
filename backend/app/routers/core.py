"""Clients, portfolios, packages, report upload, extraction review, exceptions and mapping rules."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..api_utils import client_ip, get_or_404, to_dict
from ..audit import audit
from ..catalog import METRICS
from ..config import get_settings
from ..db import get_db
from ..models import (
    Approval,
    Client,
    ExtractedValue,
    GeneratedReport,
    InvestmentManager,
    MappingHistory,
    MappingRule,
    Portfolio,
    ReconciliationException,
    ReportingPackage,
    ReportingPeriod,
    UploadedReport,
    User,
    UserClientAccess,
)
from ..security import accessible_client_ids, ensure_client_access, get_current_user, has_permission, require
from ..services import mapping as mapping_svc
from ..services.commit import standardized_amount
from ..services.extraction.engine import get_or_create_period
from ..services.extraction.readers import SUPPORTED_EXTENSIONS, UnsupportedDocument, detect_file_type
from ..services.llm import setting
from ..services.reconciliation import run_package_reconciliation
from ..services.workflow import STATES, WorkflowError, advance, gate, open_critical, reject
from ..storage import get_storage, sha256_bytes
from ..tasks import enqueue

router = APIRouter(prefix="/api")


# ------------------------------------------------------------------ reference
@router.get("/catalog/metrics")
def metric_catalog(user: User = Depends(get_current_user)):
    return [{"code": k, **v} for k, v in METRICS.items()]


@router.get("/managers")
def managers(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [to_dict(m) for m in db.execute(select(InvestmentManager).order_by(InvestmentManager.name)).scalars()]


class ManagerIn(BaseModel):
    name: str
    code: str
    detection_keywords: list[str] = []
    profile: dict = {}


@router.post("/managers")
def create_manager(body: ManagerIn, db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    m = InvestmentManager(**body.model_dump())
    db.add(m)
    db.flush()
    audit(db, user.id, "manager.created", "investment_manager", m.id, details=body.model_dump())
    db.commit()
    return to_dict(m)


@router.put("/managers/{mid}")
def update_manager(mid: int, body: ManagerIn, db: Session = Depends(get_db), user: User = Depends(require("manage_platform"))):
    m = get_or_404(db, InvestmentManager, mid)
    before = to_dict(m)
    for k, v in body.model_dump().items():
        setattr(m, k, v)
    audit(db, user.id, "manager.updated", "investment_manager", m.id, details={"before": before, "after": body.model_dump()})
    db.commit()
    return to_dict(m)


# ------------------------------------------------------------------ clients
class ClientIn(BaseModel):
    name: str
    code: str | None = None  # generated from the name when not given
    client_type: str = "family_office"
    base_currency: str = "USD"
    aum: Decimal | None = None
    investment_objective: str | None = None
    risk_profile: str | None = None
    brand_color: str = "#0B3D5C"
    aliases: list[str] = []
    is_active: bool = True


def _client_code(db: Session, name: str) -> str:
    import re
    words = re.findall(r"[A-Za-z0-9]+", name.upper())
    base = "-".join(words)[:20].strip("-") or "CLIENT"
    code, n = base, 2
    while db.execute(select(Client.id).where(Client.code == code)).first():
        code, n = f"{base[:17]}-{n}", n + 1
    return code


def _client_out(db: Session, c: Client) -> dict:
    d = to_dict(c)
    d["portfolio_count"] = db.execute(select(func.count()).select_from(Portfolio).where(Portfolio.client_id == c.id)).scalar()
    return d


@router.get("/clients")
def list_clients(db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(Client).order_by(Client.name)
    allowed = accessible_client_ids(db, user)
    if allowed is not None:
        q = q.where(Client.id.in_(list(allowed) or [-1]))
    return [_client_out(db, c) for c in db.execute(q).scalars()]


@router.post("/clients")
def create_client(body: ClientIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require("upload"))):
    body.name = body.name.strip()
    if not body.name:
        raise HTTPException(400, "Client name is required")
    if db.execute(select(Client).where(Client.name == body.name)).scalars().first():
        raise HTTPException(409, "A client with this name already exists")
    if body.code and db.execute(select(Client).where(Client.code == body.code)).scalars().first():
        raise HTTPException(409, "Client code already exists")
    body.code = body.code or _client_code(db, body.name)
    c = Client(**body.model_dump())
    db.add(c)
    db.flush()
    if user.role != "admin":
        db.add(UserClientAccess(user_id=user.id, client_id=c.id))  # creator gets access
    audit(db, user.id, "client.created", "client", c.id, client_id=c.id, details=body.model_dump(), ip=client_ip(request))
    db.commit()
    return _client_out(db, c)


@router.get("/clients/{cid}")
def get_client(cid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    c = get_or_404(db, Client, cid, user, "id")
    d = _client_out(db, c)
    d["portfolios"] = [to_dict(p) for p in c.portfolios]
    return d


@router.put("/clients/{cid}")
def update_client(cid: int, body: ClientIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require("manage_clients"))):
    c = get_or_404(db, Client, cid)
    before = to_dict(c)
    changes = body.model_dump(exclude_unset=True)  # fields the form no longer shows (code, aliases) keep their values
    if not changes.get("code"):
        changes.pop("code", None)
    for k, v in changes.items():
        setattr(c, k, v)
    audit(db, user.id, "client.updated", "client", c.id, client_id=c.id, details={"before": before, "after": changes},
          ip=client_ip(request))
    db.commit()
    return _client_out(db, c)


@router.post("/clients/{cid}/logo")
async def upload_logo(cid: int, file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require("manage_clients"))):
    c = get_or_404(db, Client, cid)
    data = await file.read()
    if detect_file_type(file.filename or "logo.png", data) != "image":
        raise HTTPException(400, "Logo must be an image")
    c.brand_logo_key = get_storage().put(data, f"clients/{cid}", file.filename or "logo.png")
    audit(db, user.id, "client.logo_uploaded", "client", cid, client_id=cid)
    db.commit()
    return _client_out(db, c)


# ------------------------------------------------------------------ portfolios
class PortfolioIn(BaseModel):
    client_id: int
    name: str
    manager_id: int | None = None
    account_number: str | None = None
    base_currency: str = "USD"
    strategy: str | None = None
    investment_objective: str | None = None
    risk_profile: str | None = None
    inception_date: dt.date | None = None
    is_active: bool = True


def _port_out(db: Session, p: Portfolio) -> dict:
    d = to_dict(p)
    d["manager_name"] = p.manager.name if p.manager else None
    d["client_name"] = p.client.name
    last = db.execute(select(UploadedReport).where(UploadedReport.portfolio_id == p.id, UploadedReport.status == "committed")
                      .order_by(UploadedReport.report_date.desc())).scalars().first()
    d["latest_committed_report"] = {"id": last.id, "report_date": last.report_date.isoformat() if last.report_date else None,
                                    "filename": last.filename} if last else None
    return d


@router.get("/portfolios")
def list_portfolios(client_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(Portfolio).order_by(Portfolio.name)
    allowed = accessible_client_ids(db, user)
    if allowed is not None:
        q = q.where(Portfolio.client_id.in_(list(allowed) or [-1]))
    if client_id:
        q = q.where(Portfolio.client_id == client_id)
    return [_port_out(db, p) for p in db.execute(q).scalars()]


@router.post("/portfolios")
def create_portfolio(body: PortfolioIn, db: Session = Depends(get_db), user: User = Depends(require("upload"))):
    ensure_client_access(db, user, body.client_id)
    get_or_404(db, Client, body.client_id)
    if db.execute(select(Portfolio).where(Portfolio.client_id == body.client_id, Portfolio.name == body.name)).scalars().first():
        raise HTTPException(409, "Portfolio name already exists for this client")
    p = Portfolio(**body.model_dump())
    db.add(p)
    db.flush()
    audit(db, user.id, "portfolio.created", "portfolio", p.id, client_id=p.client_id, details=body.model_dump())
    db.commit()
    return _port_out(db, p)


@router.put("/portfolios/{pid}")
def update_portfolio(pid: int, body: PortfolioIn, db: Session = Depends(get_db), user: User = Depends(require("upload"))):
    p = get_or_404(db, Portfolio, pid, user)
    if body.client_id != p.client_id:
        raise HTTPException(400, "A portfolio cannot be moved to another client")
    before = to_dict(p)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    audit(db, user.id, "portfolio.updated", "portfolio", p.id, client_id=p.client_id, details={"before": before})
    db.commit()
    return _port_out(db, p)


# ------------------------------------------------------------------ packages (reporting cycles)
class PackageIn(BaseModel):
    client_id: int
    name: str
    period_start: dt.date
    period_end: dt.date
    notes: str | None = None


def _pkg_out(db: Session, p: ReportingPackage, detail: bool = False, user: User | None = None) -> dict:
    d = to_dict(p, exclude={"reconciliation"} if not detail else set())
    d["client_name"] = p.client.name
    d["period"] = to_dict(p.period)
    reps = db.execute(select(UploadedReport).where(UploadedReport.package_id == p.id)).scalars().all()
    d["report_count"] = len(reps)
    d["open_exceptions"] = db.execute(select(ReconciliationException.severity, func.count()).where(
        ReconciliationException.status == "open",
        (ReconciliationException.package_id == p.id) | ReconciliationException.report_id.in_([r.id for r in reps] or [-1]))
        .group_by(ReconciliationException.severity)).all()
    d["open_exceptions"] = {k: v for k, v in d["open_exceptions"]}
    d["states"] = STATES
    if detail:
        d["reports"] = [_report_out(db, r) for r in reps]
        d["approvals"] = [to_dict(a) for a in db.execute(select(Approval).where(Approval.package_id == p.id).order_by(Approval.at)).scalars()]
        users = {u.id: u.full_name for u in db.execute(select(User)).scalars()}
        for a in d["approvals"]:
            a["user_name"] = users.get(a["user_id"])
        idx = STATES.index(p.status)
        d["next_state"] = STATES[idx + 1] if idx + 1 < len(STATES) else None
        d["blocking_reasons"] = gate(db, p, d["next_state"], user) if d["next_state"] and d["next_state"] != "reconciliation_completed" and user else []
        d["outputs"] = [to_dict(g) for g in db.execute(select(GeneratedReport).where(GeneratedReport.package_id == p.id)
                                                       .order_by(GeneratedReport.created_at.desc())).scalars()]
    return d


@router.get("/packages")
def list_packages(client_id: int | None = None, status: str | None = None, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(ReportingPackage).order_by(ReportingPackage.created_at.desc())
    allowed = accessible_client_ids(db, user)
    if allowed is not None:
        q = q.where(ReportingPackage.client_id.in_(list(allowed) or [-1]))
    if client_id:
        q = q.where(ReportingPackage.client_id == client_id)
    if status:
        q = q.where(ReportingPackage.status == status)
    return [_pkg_out(db, p) for p in db.execute(q).scalars()]


@router.post("/packages")
def create_package(body: PackageIn, db: Session = Depends(get_db), user: User = Depends(require("upload"))):
    ensure_client_access(db, user, body.client_id)
    if body.period_end <= body.period_start:
        raise HTTPException(400, "Period end must be after period start")
    period = get_or_create_period(db, body.client_id, body.period_start, body.period_end)
    if db.execute(select(ReportingPackage).where(ReportingPackage.client_id == body.client_id, ReportingPackage.period_id == period.id,
                                                 ReportingPackage.name == body.name)).scalars().first():
        raise HTTPException(409, "A package with this name already exists for the period")
    p = ReportingPackage(client_id=body.client_id, period_id=period.id, name=body.name, notes=body.notes, created_by=user.id)
    db.add(p)
    db.flush()
    audit(db, user.id, "package.created", "reporting_package", p.id, client_id=p.client_id)
    db.commit()
    return _pkg_out(db, p, True, user)


@router.get("/packages/{pid}")
def get_package(pid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    return _pkg_out(db, get_or_404(db, ReportingPackage, pid, user), True, user)


class TransitionIn(BaseModel):
    comment: str | None = None
    to_status: str = "draft"


@router.post("/packages/{pid}/advance")
def advance_package(pid: int, body: TransitionIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    p = get_or_404(db, ReportingPackage, pid, user)
    frm = p.status
    try:
        advance(db, p, user, body.comment)
    except WorkflowError as exc:
        db.commit()  # keep reconciliation results / exceptions produced while evaluating the gate
        raise HTTPException(409, str(exc))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409, str(exc))
    audit(db, user.id, "package.advanced", "reporting_package", p.id, client_id=p.client_id,
          details={"from": frm, "to": p.status, "comment": body.comment}, ip=client_ip(request))
    db.commit()
    return _pkg_out(db, p, True, user)


@router.post("/packages/{pid}/reject")
def reject_package(pid: int, body: TransitionIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require("reject"))):
    p = get_or_404(db, ReportingPackage, pid, user)
    frm = p.status
    try:
        reject(db, p, user, body.comment or "", body.to_status)
    except WorkflowError as exc:
        raise HTTPException(409, str(exc))
    audit(db, user.id, "package.rejected", "reporting_package", p.id, client_id=p.client_id,
          details={"from": frm, "to": p.status, "comment": body.comment}, ip=client_ip(request))
    db.commit()
    return _pkg_out(db, p, True, user)


@router.post("/packages/{pid}/reconcile")
def reconcile_package(pid: int, db: Session = Depends(get_db), user: User = Depends(require("review_data"))):
    p = get_or_404(db, ReportingPackage, pid, user)
    if STATES.index(p.status) < STATES.index("mappings_reviewed"):
        raise HTTPException(409, "Approve extracted data (advance to 'mappings_reviewed') before reconciliation")
    res = run_package_reconciliation(db, p)
    audit(db, user.id, "package.reconciled", "reporting_package", p.id, client_id=p.client_id,
          details={k: v for k, v in res.items() if k != "checks"})
    db.commit()
    return res


@router.get("/packages/{pid}/reconciliation")
def get_reconciliation(pid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    p = get_or_404(db, ReportingPackage, pid, user)
    return p.reconciliation or {}


# ------------------------------------------------------------------ report upload
def _report_out(db: Session, r: UploadedReport) -> dict:
    d = to_dict(r, exclude={"storage_key"})
    d["manager_name"] = r.manager.name if r.manager else None
    d["portfolio_name"] = r.portfolio.name if r.portfolio else None
    counts = dict(db.execute(select(ExtractedValue.status, func.count()).where(ExtractedValue.report_id == r.id)
                             .group_by(ExtractedValue.status)).all())
    d["value_counts"] = counts
    d["open_exceptions"] = db.execute(select(func.count()).select_from(ReconciliationException).where(
        ReconciliationException.report_id == r.id, ReconciliationException.status == "open")).scalar()
    return d


@router.post("/reports/upload")
async def upload_reports(request: Request, client_id: int = Form(...), package_id: int | None = Form(None),
                         portfolio_id: int | None = Form(None), files: list[UploadFile] = File(...),
                         db: Session = Depends(get_db), user: User = Depends(require("upload"))):
    ensure_client_access(db, user, client_id)
    if package_id:
        pkg = get_or_404(db, ReportingPackage, package_id, user)
        if pkg.client_id != client_id:
            raise HTTPException(400, "Package belongs to another client")
        if pkg.status not in ("draft", "data_extracted"):
            raise HTTPException(409, "Package is past data extraction; reject it back to draft to add reports")
    if portfolio_id:
        port = get_or_404(db, Portfolio, portfolio_id, user)
        if port.client_id != client_id:
            raise HTTPException(400, "Portfolio belongs to another client")
    max_mb = setting(db, "upload.max_mb") or get_settings().max_upload_mb
    results = []
    for f in files:
        data = await f.read()
        name = f.filename or "upload"
        if len(data) > max_mb * 1024 * 1024:
            results.append({"filename": name, "status": "rejected", "error": f"File exceeds {max_mb} MB"})
            continue
        if not data:
            results.append({"filename": name, "status": "rejected", "error": "Empty file"})
            continue
        try:
            ftype = detect_file_type(name, data)
        except UnsupportedDocument as exc:
            results.append({"filename": name, "status": "rejected", "error": f"{exc}. Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"})
            continue
        digest = sha256_bytes(data)
        dup = db.execute(select(UploadedReport).where(UploadedReport.client_id == client_id, UploadedReport.sha256 == digest,
                                                      UploadedReport.status != "duplicate")).scalars().first()
        rep = UploadedReport(client_id=client_id, package_id=package_id, portfolio_id=portfolio_id, filename=name,
                             content_type=f.content_type, file_type=ftype, sha256=digest, size_bytes=len(data), uploaded_by=user.id,
                             storage_key=get_storage().put(data, f"reports/{client_id}", name))
        if dup:
            rep.status, rep.duplicate_of_id = "duplicate", dup.id
            rep.error = f"Identical file already uploaded as report #{dup.id} ({dup.filename})"
        db.add(rep)
        db.flush()
        if pkg_id := package_id:
            p = db.get(ReportingPackage, pkg_id)
            if p.period_id and not rep.period_id:
                rep.period_id = p.period_id
        audit(db, user.id, "report.uploaded", "uploaded_report", rep.id, client_id=client_id,
              details={"filename": name, "sha256": digest, "duplicate_of": rep.duplicate_of_id}, ip=client_ip(request))
        db.commit()
        if rep.status == "duplicate":
            from ..services.exceptions import add_exception
            add_exception(db, check_code="duplicate_report", severity="warning", category="extraction", message=rep.error,
                          report_id=rep.id, package_id=package_id)
            db.commit()
        else:
            enqueue(db, "process_report", {"report_id": rep.id}, user.id, client_id)
            db.expire_all()
        results.append(_report_out(db, db.get(UploadedReport, rep.id)))
    return results


@router.get("/reports")
def list_reports(client_id: int | None = None, package_id: int | None = None, status: str | None = None, limit: int = 200,
                 db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(UploadedReport).order_by(UploadedReport.created_at.desc()).limit(min(limit, 1000))
    allowed = accessible_client_ids(db, user)
    if allowed is not None:
        q = q.where(UploadedReport.client_id.in_(list(allowed) or [-1]))
    if client_id:
        q = q.where(UploadedReport.client_id == client_id)
    if package_id:
        q = q.where(UploadedReport.package_id == package_id)
    if status:
        q = q.where(UploadedReport.status == status)
    return [_report_out(db, r) for r in db.execute(q).scalars()]


@router.get("/reports/{rid}")
def get_report(rid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    r = get_or_404(db, UploadedReport, rid, user)
    d = _report_out(db, r)
    d["exceptions"] = [to_dict(e) for e in db.execute(select(ReconciliationException).where(ReconciliationException.report_id == rid)
                                                      .order_by(ReconciliationException.id)).scalars()]
    return d


@router.get("/reports/{rid}/file")
def download_report(rid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    r = get_or_404(db, UploadedReport, rid, user)
    if not r.storage_key:
        raise HTTPException(410, "Source document purged under the retention policy")
    audit(db, user.id, "report.downloaded", "uploaded_report", rid, client_id=r.client_id)
    db.commit()
    return Response(get_storage().get(r.storage_key), media_type=r.content_type or "application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{r.filename}"'})


class AssignIn(BaseModel):
    portfolio_id: int | None = None
    manager_id: int | None = None
    package_id: int | None = None


@router.post("/reports/{rid}/assign")
def assign_report(rid: int, body: AssignIn, db: Session = Depends(get_db), user: User = Depends(require("extract"))):
    r = get_or_404(db, UploadedReport, rid, user)
    if r.status == "committed":
        raise HTTPException(409, "Report data is committed; reject the package back to draft first")
    if body.portfolio_id:
        p = get_or_404(db, Portfolio, body.portfolio_id, user)
        if p.client_id != r.client_id:
            raise HTTPException(400, "Portfolio belongs to another client")
        r.portfolio_id = p.id
    if body.manager_id:
        r.manager_id = body.manager_id
    if body.package_id:
        pkg = get_or_404(db, ReportingPackage, body.package_id, user)
        if pkg.client_id != r.client_id:
            raise HTTPException(400, "Package belongs to another client")
        r.package_id = pkg.id
    audit(db, user.id, "report.assigned", "uploaded_report", rid, client_id=r.client_id, details=body.model_dump())
    db.commit()
    return _report_out(db, r)


@router.post("/reports/{rid}/reprocess")
def reprocess(rid: int, db: Session = Depends(get_db), user: User = Depends(require("extract"))):
    r = get_or_404(db, UploadedReport, rid, user)
    if r.status in ("committed",):
        raise HTTPException(409, "Report data is committed; reject the package back to draft before reprocessing")
    if r.status == "duplicate":
        raise HTTPException(409, "Duplicate uploads are not processed")
    if not r.storage_key:
        raise HTTPException(410, "Source document purged")
    audit(db, user.id, "report.reprocessed", "uploaded_report", rid, client_id=r.client_id)
    db.commit()
    jid = enqueue(db, "process_report", {"report_id": r.id}, user.id, r.client_id)
    db.expire_all()
    return {"job_id": jid, "report": _report_out(db, db.get(UploadedReport, rid))}


@router.post("/reports/{rid}/supersede")
def supersede(rid: int, db: Session = Depends(get_db), user: User = Depends(require("extract"))):
    r = get_or_404(db, UploadedReport, rid, user)
    if r.status == "committed":
        raise HTTPException(409, "Committed report — reject the package first")
    r.status = "superseded"
    audit(db, user.id, "report.superseded", "uploaded_report", rid, client_id=r.client_id)
    db.commit()
    return _report_out(db, r)


# ------------------------------------------------------------------ extraction review
@router.get("/reports/{rid}/values")
def report_values(rid: int, kind: str | None = None, status: str | None = None, db: Session = Depends(get_db),
                  user: User = Depends(require("read"))):
    r = get_or_404(db, UploadedReport, rid, user)
    q = select(ExtractedValue).where(ExtractedValue.report_id == rid).order_by(ExtractedValue.kind, ExtractedValue.id)
    if kind:
        q = q.where(ExtractedValue.kind == kind)
    if status:
        q = q.where(ExtractedValue.status == status)
    out = []
    for ev in db.execute(q).scalars():
        d = to_dict(ev)
        d["metric_name"] = METRICS.get(ev.metric_code, {}).get("name") if ev.metric_code else None
        base = ev.override_value if ev.override_value is not None else ev.std_value
        sv = standardized_amount(ev.metric_code, base) if ev.kind == "metric" else base
        d["standardized_value"] = float(sv) if sv is not None else None
        out.append(d)
    return out


class ReviewIn(BaseModel):
    status: str | None = None  # approved | rejected | pending
    metric_code: str | None = None
    override_value: str | None = None
    override_reason: str | None = None
    save_mapping_scope: str | None = None  # global | manager | client -> also create a reusable approved mapping rule


@router.patch("/values/{vid}")
def review_value(vid: int, body: ReviewIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require("review_data"))):
    ev = get_or_404(db, ExtractedValue, vid)
    rep = ev.report
    ensure_client_access(db, user, rep.client_id)
    if rep.status == "committed":
        raise HTTPException(409, "Report is committed; reject the package back to draft to change reviewed values")
    before = {"status": ev.status, "metric_code": ev.metric_code, "override_value": str(ev.override_value) if ev.override_value is not None else None}
    if body.metric_code is not None:
        if not has_permission(user, "edit_mappings"):
            raise HTTPException(403, "Role cannot change mappings")
        if body.metric_code and body.metric_code not in METRICS:
            raise HTTPException(400, "Unknown metric code")
        ev.metric_code = body.metric_code or None
        ev.issues = [i for i in (ev.issues or []) if i.get("code") not in ("unmapped", "mapping_suggested")]
        ev.mapping_confidence = 1.0 if body.metric_code else None
        if body.save_mapping_scope and body.metric_code and ev.kind == "metric":
            rule = mapping_svc.upsert_rule(db, user.id, source_label=ev.raw_label, metric_code=body.metric_code, scope=body.save_mapping_scope,
                                           manager_id=rep.manager_id, client_id=rep.client_id,
                                           comment=f"Approved during review of report #{rep.id}")
            ev.mapping_rule_id = rule.id
            db.flush()
            mapping_svc.reapply_rules(db, client_id=rep.client_id)
    if body.override_value is not None:
        if body.override_value == "":
            ev.override_value, ev.override_reason = None, None
        else:
            if not body.override_reason or len(body.override_reason.strip()) < 5:
                raise HTTPException(400, "An override requires a written reason")
            try:
                ev.override_value = Decimal(body.override_value.replace(",", ""))
            except InvalidOperation:
                raise HTTPException(400, "Override value must be numeric")
            ev.override_reason = body.override_reason
    if body.status:
        if body.status not in ("approved", "rejected", "pending"):
            raise HTTPException(400, "invalid status")
        if body.status == "approved":
            if ev.kind in ("metric", "allocation", "return_series") and not ev.metric_code:
                raise HTTPException(400, "Assign a standard metric before approving")
            if ev.std_value is None and ev.override_value is None and ev.kind != "holding":
                raise HTTPException(400, "Value is unreadable — enter an override with a reason, or reject it")
        ev.status = body.status
        ev.reviewed_by, ev.reviewed_at = user.id, dt.datetime.now(dt.timezone.utc)
    audit(db, user.id, "value.reviewed", "extracted_value", ev.id, client_id=rep.client_id,
          details={"before": before, "change": body.model_dump(exclude_none=True)}, ip=client_ip(request))
    db.commit()
    return to_dict(ev)


class BulkIn(BaseModel):
    report_id: int
    min_confidence: float = 0.9
    kinds: list[str] = ["metric", "holding", "allocation", "return_series", "transaction"]
    action: str = "approve"


@router.post("/values/bulk")
def bulk_review(body: BulkIn, db: Session = Depends(get_db), user: User = Depends(require("review_data"))):
    """Approve pending values that have an approved mapping, confidence >= threshold and no warning-level issues."""
    rep = get_or_404(db, UploadedReport, body.report_id, user)
    if rep.status == "committed":
        raise HTTPException(409, "Report is committed")
    n, skipped = 0, 0
    for ev in db.execute(select(ExtractedValue).where(ExtractedValue.report_id == rep.id, ExtractedValue.status == "pending",
                                                      ExtractedValue.kind.in_(body.kinds))).scalars():
        blocking = [i for i in (ev.issues or []) if i.get("severity") in ("warning", "critical") or i.get("code") == "mapping_suggested"]
        has_value = ev.std_value is not None or ev.override_value is not None
        mapped = ev.kind == "holding" or ev.kind == "transaction" or (ev.metric_code and (ev.mapping_confidence or 0) >= 1.0)
        if body.action == "approve" and (blocking or not has_value or not mapped or ev.confidence < body.min_confidence):
            skipped += 1
            continue
        ev.status = "approved" if body.action == "approve" else "rejected"
        ev.reviewed_by, ev.reviewed_at = user.id, dt.datetime.now(dt.timezone.utc)
        n += 1
    audit(db, user.id, f"value.bulk_{body.action}", "uploaded_report", rep.id, client_id=rep.client_id,
          details={"count": n, "skipped": skipped, "min_confidence": body.min_confidence})
    db.commit()
    return {"updated": n, "skipped_for_manual_review": skipped}


# ------------------------------------------------------------------ exceptions
@router.get("/exceptions")
def list_exceptions(client_id: int | None = None, package_id: int | None = None, report_id: int | None = None, status: str | None = "open",
                    severity: str | None = None, category: str | None = None, limit: int = 500,
                    db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(ReconciliationException, UploadedReport, ReportingPackage).outerjoin(
        UploadedReport, ReconciliationException.report_id == UploadedReport.id).outerjoin(
        ReportingPackage, ReconciliationException.package_id == ReportingPackage.id).order_by(ReconciliationException.id.desc()).limit(min(limit, 2000))
    if status:
        q = q.where(ReconciliationException.status == status)
    if severity:
        q = q.where(ReconciliationException.severity == severity)
    if category:
        q = q.where(ReconciliationException.category == category)
    if package_id:
        rids = list(db.execute(select(UploadedReport.id).where(UploadedReport.package_id == package_id)).scalars())
        q = q.where((ReconciliationException.package_id == package_id) | ReconciliationException.report_id.in_(rids or [-1]))
    if report_id:
        q = q.where(ReconciliationException.report_id == report_id)
    allowed = accessible_client_ids(db, user)
    out = []
    for e, r, p in db.execute(q).all():
        cid = (r.client_id if r else None) or (p.client_id if p else None)
        if allowed is not None and cid not in allowed:
            continue
        if client_id and cid != client_id:
            continue
        d = to_dict(e)
        d["client_id"], d["report_filename"] = cid, r.filename if r else None
        out.append(d)
    return out


class ResolveIn(BaseModel):
    status: str  # resolved | accepted | open
    note: str


@router.post("/exceptions/{eid}/resolve")
def resolve_exception(eid: int, body: ResolveIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require("resolve_exceptions"))):
    e = get_or_404(db, ReconciliationException, eid)
    cid = None
    if e.report_id:
        cid = db.get(UploadedReport, e.report_id).client_id
    elif e.package_id:
        cid = db.get(ReportingPackage, e.package_id).client_id
    ensure_client_access(db, user, cid)
    if body.status not in ("resolved", "accepted", "open"):
        raise HTTPException(400, "status must be resolved, accepted or open")
    if body.status != "open" and len(body.note.strip()) < 10:
        raise HTTPException(400, "Provide a justification of at least 10 characters (figures are never altered to clear exceptions)")
    if e.severity == "critical" and body.status == "accepted" and user.role not in ("reviewer", "admin"):
        raise HTTPException(403, "Only reviewers or administrators can accept a critical exception without correcting the data")
    e.status, e.resolution_note = body.status, body.note
    e.resolved_by, e.resolved_at = (user.id, dt.datetime.now(dt.timezone.utc)) if body.status != "open" else (None, None)
    audit(db, user.id, f"exception.{body.status}", "reconciliation_exception", e.id, client_id=cid,
          details={"check": e.check_code, "severity": e.severity, "note": body.note}, ip=client_ip(request))
    db.commit()
    return to_dict(e)


# ------------------------------------------------------------------ mapping rules
@router.get("/mappings")
def list_mappings(scope: str | None = None, status: str | None = None, metric_code: str | None = None, q: str | None = None,
                  db: Session = Depends(get_db), user: User = Depends(require("read"))):
    s = select(MappingRule).where(MappingRule.is_active.is_(True)).order_by(MappingRule.metric_code, MappingRule.normalized_label)
    if scope:
        s = s.where(MappingRule.scope == scope)
    if status:
        s = s.where(MappingRule.status == status)
    if metric_code:
        s = s.where(MappingRule.metric_code == metric_code)
    if q:
        s = s.where(MappingRule.normalized_label.like(f"%{q.lower()}%"))
    allowed = accessible_client_ids(db, user)
    out = []
    for r in db.execute(s).scalars():
        if r.scope == "client" and allowed is not None and r.client_id not in allowed:
            continue
        out.append(to_dict(r))
    return out


class RuleIn(BaseModel):
    source_label: str
    metric_code: str
    scope: str = "global"
    manager_id: int | None = None
    client_id: int | None = None
    status: str = "approved"
    methodology_note: str | None = None
    comment: str | None = None


@router.post("/mappings")
def create_rule(body: RuleIn, db: Session = Depends(get_db), user: User = Depends(require("edit_mappings"))):
    if body.scope == "client":
        ensure_client_access(db, user, body.client_id)
    try:
        r = mapping_svc.upsert_rule(db, user.id, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    changed = mapping_svc.reapply_rules(db, client_id=body.client_id if body.scope == "client" else None)
    audit(db, user.id, "mapping.saved", "mapping_rule", r.id, client_id=body.client_id, details=body.model_dump())
    db.commit()
    return {**to_dict(r), "pending_values_remapped": changed}


@router.delete("/mappings/{rid}")
def deactivate_rule(rid: int, comment: str | None = None, db: Session = Depends(get_db), user: User = Depends(require("edit_mappings"))):
    r = get_or_404(db, MappingRule, rid)
    if r.scope == "client":
        ensure_client_access(db, user, r.client_id)
    mapping_svc.deactivate_rule(db, user.id, r, comment)
    audit(db, user.id, "mapping.deactivated", "mapping_rule", r.id, client_id=r.client_id)
    db.commit()
    return {"ok": True}


@router.get("/mappings/{rid}/history")
def rule_history(rid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    get_or_404(db, MappingRule, rid)
    return [to_dict(h) for h in db.execute(select(MappingHistory).where(MappingHistory.rule_id == rid).order_by(MappingHistory.version)).scalars()]


@router.get("/mappings/unmapped")
def unmapped(client_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(ExtractedValue.raw_label, UploadedReport.manager_id, UploadedReport.client_id, func.count()).join(UploadedReport).where(
        ExtractedValue.kind == "metric", ExtractedValue.metric_code.is_(None), ExtractedValue.status == "pending").group_by(
        ExtractedValue.raw_label, UploadedReport.manager_id, UploadedReport.client_id)
    allowed = accessible_client_ids(db, user)
    resolver = mapping_svc.MappingResolver(db)
    out = []
    for label, mid, cid, n in db.execute(q).all():
        if (allowed is not None and cid not in allowed) or (client_id and cid != client_id):
            continue
        res = resolver.resolve(label, mid, cid)
        out.append({"raw_label": label, "manager_id": mid, "client_id": cid, "occurrences": n,
                    "best_guess": res.metric_code, "best_guess_confidence": res.confidence})
    return out


class AISuggestIn(BaseModel):
    labels: list[str]


@router.post("/mappings/ai-suggest")
def ai_suggest(body: AISuggestIn, db: Session = Depends(get_db), user: User = Depends(require("edit_mappings"))):
    """AI-assisted mapping suggestions (labels only are sent). Suggestions are never auto-approved."""
    from ..services.llm import LLMUnavailable, structured_call

    schema = {"type": "object", "properties": {"suggestions": {"type": "array", "items": {"type": "object", "properties": {
        "label": {"type": "string"}, "metric_code": {"type": "string", "enum": list(METRICS) + ["none"]},
        "reason": {"type": "string"}}, "required": ["label", "metric_code", "reason"], "additionalProperties": False}}},
        "required": ["suggestions"], "additionalProperties": False}
    catalog = "\n".join(f"{k}: {v['name']}" for k, v in METRICS.items())
    try:
        out = structured_call(db, "You map bank statement line-item labels to a standard financial metric catalog. "
                                  "Answer 'none' when no metric clearly matches. Do not assume similarly named metrics share a methodology.",
                              f"Catalog:\n{catalog}\n\nLabels:\n" + "\n".join(body.labels[:100]), schema, purpose="mapping")
    except Exception as exc:
        raise HTTPException(503, f"AI suggestions unavailable: {exc}")
    audit(db, user.id, "mapping.ai_suggested", "mapping_rule", None, details={"labels": body.labels[:100]})
    db.commit()
    return [{**s, "status": "suggested — requires approval"} for s in out["suggestions"]]
