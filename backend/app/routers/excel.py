"""Excel template management, mapping approval and template runs."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..api_utils import get_or_404, to_dict
from ..audit import audit
from ..catalog import METRICS
from ..db import get_db
from ..models import ExcelTemplate, Portfolio, ReconciliationException, ReportingPackage, TemplateMapping, TemplateRun, User
from ..security import accessible_client_ids, ensure_client_access, require
from ..services.excel_engine import META_FIELDS, TemplateError, analyze_workbook, split_ref, suggest_mappings
from ..services.excel_service import run_template
from ..services.mapping import MappingResolver
from ..services.workflow import STATES
from ..storage import get_storage, sha256_bytes

router = APIRouter(prefix="/api/templates")


def _portfolios(db: Session, client_id: int) -> list[dict]:
    out = []
    for p in db.execute(select(Portfolio).where(Portfolio.client_id == client_id)).scalars():
        out.append({"id": p.id, "name": p.name, "account_number": p.account_number,
                    "manager_code": p.manager.code if p.manager else None, "manager_name": p.manager.name if p.manager else None})
    return out


def _tpl_out(db: Session, t: ExcelTemplate, detail=False) -> dict:
    d = to_dict(t, exclude={"storage_key"} | (set() if detail else {"analysis"}))
    maps = db.execute(select(TemplateMapping).where(TemplateMapping.template_id == t.id).order_by(TemplateMapping.sheet, TemplateMapping.id)).scalars().all()
    d["mapping_counts"] = {s: sum(m.status == s for m in maps) for s in ("suggested", "approved", "rejected")}
    if detail:
        ports = {p["id"]: p["name"] for p in _portfolios(db, t.client_id)}
        d["mappings"] = [{**to_dict(m), "portfolio_name": ports.get(m.portfolio_id),
                          "metric_name": META_FIELDS.get(m.metric_code) or METRICS.get(m.metric_code or "", {}).get("name")} for m in maps]
        d["runs"] = [to_dict(r, exclude={"change_log"}) for r in db.execute(select(TemplateRun).where(TemplateRun.template_id == t.id)
                                                                             .order_by(TemplateRun.id.desc())).scalars()]
    return d


def _create_suggestions(db: Session, t: ExcelTemplate, data: bytes, user_id: int, previous: ExcelTemplate | None = None) -> int:
    resolver = MappingResolver(db)

    def resolve_label(label: str):
        r = resolver.resolve(label, None, t.client_id)
        return r.metric_code, r.confidence

    prev_approved = {}
    if previous:
        for m in db.execute(select(TemplateMapping).where(TemplateMapping.template_id == previous.id, TemplateMapping.status == "approved")).scalars():
            prev_approved[(m.mapping_type, m.sheet, m.cell)] = m
    n = 0
    sugg = suggest_mappings(data, _portfolios(db, t.client_id), resolve_label)
    seen = set()
    for s in sugg:
        prev = prev_approved.get((s.mapping_type, s.sheet, s.cell))
        if prev:  # reuse approved mapping from the previous version when the cell still exists
            db.add(TemplateMapping(template_id=t.id, mapping_type=prev.mapping_type, sheet=prev.sheet, cell=prev.cell, metric_code=prev.metric_code,
                                   dimension=prev.dimension, portfolio_id=prev.portfolio_id, label=prev.label, config=s.config or prev.config,
                                   allow_formula_override=prev.allow_formula_override, status="approved", confidence=1.0, approved_by=prev.approved_by))
            seen.add((prev.mapping_type, prev.sheet, prev.cell))
        else:
            db.add(TemplateMapping(template_id=t.id, mapping_type=s.mapping_type, sheet=s.sheet, cell=s.cell, metric_code=s.metric_code,
                                   dimension=s.dimension, portfolio_id=s.portfolio_id, label=s.label,
                                   config={**(s.config or {}), **({"note": s.note} if s.note else {})}, status="suggested", confidence=s.confidence))
        n += 1
    for key, prev in prev_approved.items():
        if key not in seen:  # previously approved mapping not re-detected: carry over for analyst confirmation
            db.add(TemplateMapping(template_id=t.id, mapping_type=prev.mapping_type, sheet=prev.sheet, cell=prev.cell, metric_code=prev.metric_code,
                                   dimension=prev.dimension, portfolio_id=prev.portfolio_id, label=prev.label,
                                   config={**prev.config, "note": "Carried over from previous version — confirm the cell still applies"},
                                   allow_formula_override=prev.allow_formula_override, status="suggested", confidence=0.7))
            n += 1
    return n


@router.get("")
def list_templates(client_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(ExcelTemplate).order_by(ExcelTemplate.client_id, ExcelTemplate.name, ExcelTemplate.version.desc())
    allowed = accessible_client_ids(db, user)
    if allowed is not None:
        q = q.where(ExcelTemplate.client_id.in_(list(allowed) or [-1]))
    if client_id:
        q = q.where(ExcelTemplate.client_id == client_id)
    return [_tpl_out(db, t) for t in db.execute(q).scalars()]


@router.post("")
async def upload_template(client_id: int = Form(...), name: str = Form(...), target_currency: str | None = Form(None),
                          file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require("run_excel"))):
    ensure_client_access(db, user, client_id)
    data = await file.read()
    try:
        analysis = analyze_workbook(data, file.filename or "")
    except TemplateError as exc:
        raise HTTPException(400, str(exc))
    previous = db.execute(select(ExcelTemplate).where(ExcelTemplate.client_id == client_id, ExcelTemplate.name == name)
                          .order_by(ExcelTemplate.version.desc())).scalars().first()
    if target_currency:
        analysis["target_currency"] = target_currency.upper()
    t = ExcelTemplate(client_id=client_id, name=name, version=(previous.version + 1) if previous else 1, filename=file.filename or "template.xlsx",
                      storage_key=get_storage().put(data, f"templates/{client_id}", file.filename or "template.xlsx"), sha256=sha256_bytes(data),
                      analysis=analysis, uploaded_by=user.id)
    db.add(t)
    db.flush()
    n = _create_suggestions(db, t, data, user.id, previous)
    audit(db, user.id, "template.uploaded", "excel_template", t.id, client_id=client_id,
          details={"name": name, "version": t.version, "suggestions": n, "sha256": t.sha256})
    db.commit()
    return _tpl_out(db, t, True)


@router.get("/{tid}")
def get_template(tid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    return _tpl_out(db, get_or_404(db, ExcelTemplate, tid, user), True)


@router.get("/{tid}/file")
def download_template(tid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    t = get_or_404(db, ExcelTemplate, tid, user)
    return Response(get_storage().get(t.storage_key), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{t.filename}"'})


class MappingIn(BaseModel):
    mapping_type: str = "cell"
    sheet: str
    cell: str
    metric_code: str | None = None
    dimension: str | None = None
    portfolio_id: int | None = None
    label: str | None = None
    config: dict = {}
    allow_formula_override: bool = False
    status: str = "approved"


def _validate_mapping(db: Session, t: ExcelTemplate, body: MappingIn):
    sheets = [s["name"] for s in t.analysis.get("sheets", [])]
    if body.sheet not in sheets:
        raise HTTPException(400, f"Sheet '{body.sheet}' not in template ({sheets})")
    try:
        split_ref(body.cell)
    except Exception:
        raise HTTPException(400, f"Invalid cell reference {body.cell}")
    if body.mapping_type not in ("cell", "period_row", "holdings_table"):
        raise HTTPException(400, "invalid mapping_type")
    if body.mapping_type != "holdings_table" and body.metric_code not in METRICS and body.metric_code not in META_FIELDS:
        raise HTTPException(400, "Unknown metric code")
    if body.portfolio_id:
        p = get_or_404(db, Portfolio, body.portfolio_id)
        if p.client_id != t.client_id:
            raise HTTPException(400, "Portfolio belongs to another client")
    if body.status not in ("approved", "rejected", "suggested"):
        raise HTTPException(400, "invalid status")


@router.post("/{tid}/mappings")
def add_mapping(tid: int, body: MappingIn, db: Session = Depends(get_db), user: User = Depends(require("edit_mappings"))):
    t = get_or_404(db, ExcelTemplate, tid, user)
    _validate_mapping(db, t, body)
    m = TemplateMapping(template_id=t.id, **body.model_dump(), approved_by=user.id if body.status == "approved" else None, confidence=1.0)
    db.add(m)
    db.flush()
    audit(db, user.id, "template_mapping.created", "template_mapping", m.id, client_id=t.client_id, details=body.model_dump())
    db.commit()
    return to_dict(m)


@router.put("/mappings/{mid}")
def update_mapping(mid: int, body: MappingIn, db: Session = Depends(get_db), user: User = Depends(require("edit_mappings"))):
    m = get_or_404(db, TemplateMapping, mid)
    t = get_or_404(db, ExcelTemplate, m.template_id, user)
    _validate_mapping(db, t, body)
    before = to_dict(m)
    if body.allow_formula_override and not m.allow_formula_override:
        audit(db, user.id, "template_mapping.formula_override_approved", "template_mapping", m.id, client_id=t.client_id,
              details={"sheet": body.sheet, "cell": body.cell})
    for k, v in body.model_dump().items():
        setattr(m, k, v)
    m.approved_by = user.id if body.status == "approved" else None
    audit(db, user.id, "template_mapping.updated", "template_mapping", m.id, client_id=t.client_id, details={"before": before, "after": body.model_dump()})
    db.commit()
    return to_dict(m)


class BulkMapIn(BaseModel):
    mapping_ids: list[int]
    status: str


@router.post("/{tid}/mappings/bulk")
def bulk_mappings(tid: int, body: BulkMapIn, db: Session = Depends(get_db), user: User = Depends(require("edit_mappings"))):
    t = get_or_404(db, ExcelTemplate, tid, user)
    if body.status not in ("approved", "rejected"):
        raise HTTPException(400, "status must be approved or rejected")
    n = 0
    problems = []
    for m in db.execute(select(TemplateMapping).where(TemplateMapping.template_id == t.id, TemplateMapping.id.in_(body.mapping_ids))).scalars():
        if body.status == "approved" and m.mapping_type != "holdings_table" and not m.metric_code:
            problems.append(f"#{m.id} has no metric")
            continue
        if body.status == "approved" and not m.portfolio_id and not (m.metric_code or "").startswith("meta:"):
            problems.append(f"#{m.id} ({m.sheet}!{m.cell}) has no portfolio — assign one first")
            continue
        m.status = body.status
        m.approved_by = user.id if body.status == "approved" else None
        n += 1
    audit(db, user.id, f"template_mapping.bulk_{body.status}", "excel_template", t.id, client_id=t.client_id, details={"count": n})
    db.commit()
    return {"updated": n, "problems": problems}


@router.post("/{tid}/approve")
def approve_template(tid: int, db: Session = Depends(get_db), user: User = Depends(require("run_excel"))):
    t = get_or_404(db, ExcelTemplate, tid, user)
    t.status, t.approved_by = "approved", user.id
    for other in db.execute(select(ExcelTemplate).where(ExcelTemplate.client_id == t.client_id, ExcelTemplate.name == t.name,
                                                        ExcelTemplate.id != t.id, ExcelTemplate.status == "approved")).scalars():
        other.status = "archived"
    audit(db, user.id, "template.approved", "excel_template", t.id, client_id=t.client_id)
    db.commit()
    return _tpl_out(db, t)


class RunIn(BaseModel):
    package_id: int


@router.post("/{tid}/run")
def run(tid: int, body: RunIn, db: Session = Depends(get_db), user: User = Depends(require("run_excel"))):
    t = get_or_404(db, ExcelTemplate, tid, user)
    pkg = get_or_404(db, ReportingPackage, body.package_id, user)
    if pkg.client_id != t.client_id:
        raise HTTPException(400, "Template and package belong to different clients")
    if STATES.index(pkg.status) < STATES.index("mappings_reviewed"):
        raise HTTPException(409, "Approve extracted data (package status 'mappings_reviewed' or later) before populating the template")
    if pkg.status == "published":
        raise HTTPException(409, "Package is published; outputs are frozen")
    try:
        r = run_template(db, t, pkg, user.id)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409, str(exc))
    audit(db, user.id, "template.run", "template_run", r.id, client_id=t.client_id,
          details={"package_id": pkg.id, "cells_written": r.validation.get("cells_written"), "output_report_id": r.output_report_id})
    db.commit()
    return run_detail(r.id, db, user)


@router.get("/runs/{rid}")
def run_detail(rid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    r = get_or_404(db, TemplateRun, rid)
    t = get_or_404(db, ExcelTemplate, r.template_id, user)
    d = to_dict(r)
    d["template_name"] = t.name
    d["exceptions"] = [to_dict(e) for e in db.execute(select(ReconciliationException).where(ReconciliationException.template_run_id == r.id)).scalars()]
    from ..models import GeneratedReport
    d["outputs"] = [to_dict(g) for g in db.execute(select(GeneratedReport).where(GeneratedReport.package_id == r.package_id)).scalars()
                    if (g.meta or {}).get("template_run_id") == r.id]
    return d
