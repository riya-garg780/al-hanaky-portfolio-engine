"""Portfolio comparison, benchmarks, AI insights, presentations, outputs & dashboard."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..api_utils import get_or_404, to_dict
from ..audit import audit
from ..db import get_db
from ..models import (
    AIInsight,
    AnalysisRun,
    Benchmark,
    BenchmarkAssignment,
    BenchmarkDataset,
    BenchmarkObservation,
    CalculatedMetric,
    Client,
    DataProvider,
    FxRate,
    GeneratedReport,
    Portfolio,
    ReconciliationException,
    ReportingPackage,
    UploadedReport,
    User,
)
from ..security import accessible_client_ids, ensure_client_access, require
from ..services import analytics, benchmarks, insights
from ..services.excel_service import store_output
from ..services.exports import analysis_pdf, analysis_workbook, package_zip
from ..services.pptx_engine import DEFAULT_ORDER, SLIDES, build_deck
from ..services.workflow import STATES
from ..storage import get_storage

router = APIRouter(prefix="/api")


def _check_portfolios(db: Session, user: User, ids: list[int]) -> int:
    clients = set()
    for pid in ids:
        p = get_or_404(db, Portfolio, pid, user)
        clients.add(p.client_id)
    if len(clients) != 1:
        raise HTTPException(400, "Portfolios must belong to the same client")
    return clients.pop()


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (dt.date, dt.datetime)):
        return o.isoformat()
    if hasattr(o, "__float__") and not isinstance(o, (int, float, bool)):
        return float(o)
    return o


# ------------------------------------------------------------------ comparison
class CompareIn(BaseModel):
    portfolio_ids: list[int]
    as_of: dt.date | None = None
    base_currency: str | None = None  # defaults to the client's base currency
    methodology: str = "reported"
    package_id: int | None = None
    save: bool = True


@router.post("/analytics/compare")
def compare(body: CompareIn, db: Session = Depends(get_db), user: User = Depends(require("run_analysis"))):
    client_id = _check_portfolios(db, user, body.portfolio_ids)
    as_of = body.as_of
    if body.package_id:
        pkg = get_or_404(db, ReportingPackage, body.package_id, user)
        as_of = as_of or pkg.period.end_date
    try:
        proxies = insights.class_proxy_returns(db, as_of, body.portfolio_ids)
        ccy = (body.base_currency or db.get(Client, client_id).base_currency).upper()
        res = analytics.compare(db, body.portfolio_ids, as_of, ccy, body.methodology, proxies)
    except analytics.AnalyticsError as exc:
        raise HTTPException(409, str(exc))
    res = _jsonable(res)
    if body.save:
        run = AnalysisRun(client_id=client_id, package_id=body.package_id, kind="comparison", params=_jsonable(body.model_dump()),
                          result=res, created_by=user.id)
        db.add(run)
        db.flush()
        for s in res["snapshots"]:
            for k in ("twr_reported", "mwr_period", "modified_dietz", "total_value", "fee_drag", "absolute_return"):
                db.add(CalculatedMetric(analysis_run_id=run.id, portfolio_id=s["portfolio"]["id"], metric_code=k,
                                        value=s["performance"].get(k), methodology=res["methodology_label"]))
            for k in ("volatility", "max_drawdown", "sharpe_ratio"):
                db.add(CalculatedMetric(analysis_run_id=run.id, portfolio_id=s["portfolio"]["id"], metric_code=k, value=s["risk"].get(k),
                                        methodology="monthly returns", inputs={"observations": s["risk"]["observations"]}))
        audit(db, user.id, "analysis.comparison", "analysis_run", run.id, client_id=client_id, details={"portfolios": body.portfolio_ids})
        db.commit()
        res["analysis_run_id"] = run.id
    return res


@router.get("/analytics/runs")
def list_runs(client_id: int | None = None, kind: str | None = None, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(AnalysisRun).order_by(AnalysisRun.id.desc()).limit(100)
    allowed = accessible_client_ids(db, user)
    if allowed is not None:
        q = q.where(AnalysisRun.client_id.in_(list(allowed) or [-1]))
    if client_id:
        q = q.where(AnalysisRun.client_id == client_id)
    if kind:
        q = q.where(AnalysisRun.kind == kind)
    return [to_dict(r, exclude={"result"}) for r in db.execute(q).scalars()]


@router.get("/analytics/runs/{rid}")
def get_run(rid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    return to_dict(get_or_404(db, AnalysisRun, rid, user))


@router.get("/analytics/portfolio/{pid}")
def portfolio_snapshot(pid: int, as_of: dt.date | None = None, base_currency: str | None = None, db: Session = Depends(get_db),
                       user: User = Depends(require("read"))):
    get_or_404(db, Portfolio, pid, user)
    try:
        return _jsonable(analytics.snapshot(db, pid, as_of, base_currency))
    except analytics.AnalyticsError as exc:
        raise HTTPException(409, str(exc))


# ------------------------------------------------------------------ benchmarks
@router.get("/benchmarks")
def list_benchmarks(db: Session = Depends(get_db), user: User = Depends(require("read"))):
    allowed = accessible_client_ids(db, user)
    out = []
    for b in db.execute(select(Benchmark).where(Benchmark.is_active.is_(True)).order_by(Benchmark.is_composite, Benchmark.family, Benchmark.name)).scalars():
        if b.client_id and allowed is not None and b.client_id not in allowed:
            continue
        d = to_dict(b)
        ds = benchmarks.approved_dataset(db, b) if not b.is_composite else None
        d["approved_dataset"] = to_dict(ds) if ds else None
        out.append(d)
    return out


class CompositeIn(BaseModel):
    code: str
    name: str
    components: list[dict]
    rebalance: str = "monthly"
    currency: str = "USD"
    client_id: int | None = None
    description: str | None = None


@router.post("/benchmarks/composite")
def create_composite(body: CompositeIn, db: Session = Depends(get_db), user: User = Depends(require("approve_benchmark"))):
    if body.client_id:
        ensure_client_access(db, user, body.client_id)
    if body.rebalance not in ("monthly", "quarterly", "semiannual", "annual", "none"):
        raise HTTPException(400, "invalid rebalance frequency")
    tw = sum(float(c.get("weight", 0)) for c in body.components)
    if abs(tw - 1) > 1e-6:
        raise HTTPException(400, f"Weights must sum to 100% (got {tw:.2%})")
    classes = []
    for c in body.components:
        cb = db.execute(select(Benchmark).where(Benchmark.code == c.get("benchmark_code"), Benchmark.is_composite.is_(False))).scalars().first()
        if not cb:
            raise HTTPException(400, f"Unknown component benchmark {c.get('benchmark_code')}")
        classes.append(cb.asset_class)
        c["asset_class"] = c.get("asset_class") or cb.asset_class
    if db.execute(select(Benchmark).where(Benchmark.code == body.code)).scalars().first():
        raise HTTPException(409, "Benchmark code exists")
    b = Benchmark(code=body.code, name=body.name, family="Composite", asset_class="Multi-Asset" if len(set(classes)) > 1 else classes[0],
                  region="Composite", currency=body.currency, return_type="total_return", provider="Calculated from approved components",
                  description=body.description, is_composite=True, components=body.components, rebalance=body.rebalance,
                  client_id=body.client_id, license_required=False)
    db.add(b)
    db.flush()
    audit(db, user.id, "benchmark.composite_created", "benchmark", b.id, client_id=body.client_id, details=body.model_dump())
    db.commit()
    return to_dict(b)


@router.get("/benchmarks/datasets")
def list_datasets(db: Session = Depends(get_db), user: User = Depends(require("read"))):
    out = []
    for d in db.execute(select(BenchmarkDataset).order_by(BenchmarkDataset.id.desc())).scalars():
        x = to_dict(d)
        x["benchmark_code"], x["benchmark_name"] = d.benchmark.code, d.benchmark.name
        out.append(x)
    return out


@router.post("/benchmarks/import")
async def import_benchmarks(provider: str = Form(...), source_description: str = Form(...), file: UploadFile = File(...),
                            db: Session = Depends(get_db), user: User = Depends(require("import_benchmarks"))):
    data = await file.read()
    try:
        ds = benchmarks.import_csv(db, data, provider, source_description, user.id, file.filename or "")
    except benchmarks.BenchmarkError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    audit(db, user.id, "benchmark.data_imported", "benchmark_dataset", ",".join(str(d.id) for d in ds),
          details={"provider": provider, "file": file.filename, "datasets": len(ds)})
    db.commit()
    return [to_dict(d) for d in ds]


class DatasetDecision(BaseModel):
    status: str
    comment: str | None = None


@router.post("/benchmarks/datasets/{did}/decision")
def decide_dataset(did: int, body: DatasetDecision, db: Session = Depends(get_db), user: User = Depends(require("approve_benchmark_data"))):
    d = get_or_404(db, BenchmarkDataset, did)
    if body.status not in ("approved", "rejected"):
        raise HTTPException(400, "status must be approved or rejected")
    if body.status == "approved" and d.validation.get("errors"):
        raise HTTPException(409, "Dataset failed validation and cannot be approved")
    if body.status == "approved" and d.imported_by == user.id and user.role != "admin":
        raise HTTPException(409, "Four-eyes control: dataset must be approved by someone other than the importer")
    d.status, d.approved_by = body.status, user.id
    audit(db, user.id, f"benchmark.dataset_{body.status}", "benchmark_dataset", d.id, details={"comment": body.comment})
    db.commit()
    return to_dict(d)


@router.get("/benchmarks/{bid}/observations")
def observations(bid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    b = get_or_404(db, Benchmark, bid)
    try:
        series, sources = benchmarks.monthly_returns(db, b)
    except benchmarks.BenchmarkError as exc:
        return {"benchmark": to_dict(b), "series": [], "sources": [], "error": str(exc)}
    return {"benchmark": to_dict(b), "series": [{"date": d.isoformat(), "return": v} for d, v in sorted(series.items())], "sources": sources}


class FetchIn(BaseModel):
    provider_id: int
    benchmark_code: str
    start: dt.date
    end: dt.date


@router.post("/benchmarks/fetch")
def fetch(body: FetchIn, db: Session = Depends(get_db), user: User = Depends(require("import_benchmarks"))):
    p = get_or_404(db, DataProvider, body.provider_id)
    b = db.execute(select(Benchmark).where(Benchmark.code == body.benchmark_code)).scalars().first()
    if not b:
        raise HTTPException(404, "benchmark not found")
    try:
        ds = benchmarks.fetch_from_provider(db, p, b, body.start, body.end, user.id)
    except benchmarks.ProviderNotConfigured as exc:
        p.last_status = f"not configured: {exc}"
        db.commit()
        raise HTTPException(424, str(exc))
    except Exception as exc:
        p.last_status = f"error: {exc}"
        db.commit()
        raise HTTPException(502, f"Provider request failed: {exc}")
    p.last_status = f"ok {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} ({ds.row_count} rows)"
    audit(db, user.id, "benchmark.fetched", "benchmark_dataset", ds.id, details=body.model_dump(mode="json"))
    db.commit()
    return to_dict(ds)


@router.post("/fx/import")
async def fx_import(source: str = Form(...), file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(require("import_benchmarks"))):
    n = benchmarks.import_fx_csv(db, await file.read(), source)
    audit(db, user.id, "fx.imported", "fx_rate", None, details={"rows": n, "source": source})
    db.commit()
    return {"imported": n}


@router.get("/fx")
def fx_list(db: Session = Depends(get_db), user: User = Depends(require("read"))):
    return [to_dict(r) for r in db.execute(select(FxRate).order_by(FxRate.rate_date.desc()).limit(500)).scalars()]


class RecommendIn(BaseModel):
    portfolio_id: int
    as_of: dt.date | None = None
    save: bool = True


@router.post("/benchmarks/recommend")
def recommend(body: RecommendIn, db: Session = Depends(get_db), user: User = Depends(require("run_analysis"))):
    p = get_or_404(db, Portfolio, body.portfolio_id, user)
    try:
        snap = analytics.snapshot(db, p.id, body.as_of)
    except analytics.AnalyticsError as exc:
        raise HTTPException(409, str(exc))
    ps, pe = snap["performance"]["period_start"], snap["performance"]["period_end"]
    rec = benchmarks.recommend(db, snap, dt.date.fromisoformat(ps) if ps else None, dt.date.fromisoformat(pe) if pe else None)
    rec = _jsonable(rec)
    if body.save:
        for r in rec["recommendations"]:
            if r["type"] == "single":
                b = db.execute(select(Benchmark).where(Benchmark.code == r["benchmark_code"])).scalars().first()
                db.add(BenchmarkAssignment(portfolio_id=p.id, benchmark_id=b.id, status="recommended", score=r["score"],
                                           justification=r["justification"]))
        audit(db, user.id, "benchmark.recommended", "portfolio", p.id, client_id=p.client_id)
        db.commit()
    return rec


class AssignIn(BaseModel):
    portfolio_id: int
    benchmark_code: str | None = None
    composite: CompositeIn | None = None
    status: str = "approved"  # approved | overridden
    rationale: str
    justification: dict = {}


@router.post("/benchmarks/assignments")
def assign(body: AssignIn, db: Session = Depends(get_db), user: User = Depends(require("approve_benchmark"))):
    p = get_or_404(db, Portfolio, body.portfolio_id, user)
    if body.status not in ("approved", "overridden"):
        raise HTTPException(400, "status must be approved or overridden")
    if len(body.rationale.strip()) < 10:
        raise HTTPException(400, "Provide an analyst rationale (10+ characters)")
    if body.composite:
        body.composite.client_id = p.client_id
        created = create_composite(body.composite, db, user)
        b = db.get(Benchmark, created["id"])
    else:
        b = db.execute(select(Benchmark).where(Benchmark.code == body.benchmark_code)).scalars().first()
        if not b:
            raise HTTPException(404, "benchmark not found")
    for old in db.execute(select(BenchmarkAssignment).where(BenchmarkAssignment.portfolio_id == p.id,
                                                            BenchmarkAssignment.status.in_(["approved", "overridden"]))).scalars():
        old.status = "superseded"
    a = BenchmarkAssignment(portfolio_id=p.id, benchmark_id=b.id, status=body.status, justification=body.justification,
                            analyst_rationale=body.rationale, decided_by=user.id, decided_at=dt.datetime.now(dt.timezone.utc))
    db.add(a)
    db.flush()
    audit(db, user.id, f"benchmark.{body.status}", "benchmark_assignment", a.id, client_id=p.client_id,
          details={"benchmark": b.code, "rationale": body.rationale})
    db.commit()
    return {**to_dict(a), "benchmark": to_dict(b)}


@router.get("/benchmarks/assignments")
def list_assignments(portfolio_id: int | None = None, client_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(BenchmarkAssignment, Portfolio).join(Portfolio).order_by(BenchmarkAssignment.id.desc())
    if portfolio_id:
        q = q.where(BenchmarkAssignment.portfolio_id == portfolio_id)
    if client_id:
        q = q.where(Portfolio.client_id == client_id)
    allowed = accessible_client_ids(db, user)
    out = []
    for a, p in db.execute(q).all():
        if allowed is not None and p.client_id not in allowed:
            continue
        out.append({**to_dict(a), "benchmark": to_dict(a.benchmark), "portfolio_name": p.name})
    return out


class AnalyzeIn(BaseModel):
    portfolio_id: int
    benchmark_code: str | None = None
    as_of: dt.date | None = None
    save: bool = True


@router.post("/benchmarks/analyze")
def analyze(body: AnalyzeIn, db: Session = Depends(get_db), user: User = Depends(require("run_analysis"))):
    p = get_or_404(db, Portfolio, body.portfolio_id, user)
    if body.benchmark_code:
        b = db.execute(select(Benchmark).where(Benchmark.code == body.benchmark_code)).scalars().first()
    else:
        a = db.execute(select(BenchmarkAssignment).where(BenchmarkAssignment.portfolio_id == p.id,
                                                         BenchmarkAssignment.status.in_(["approved", "overridden"]))
                       .order_by(BenchmarkAssignment.id.desc())).scalars().first()
        b = a.benchmark if a else None
    if not b:
        raise HTTPException(404, "No benchmark specified or approved for this portfolio")
    try:
        snap = analytics.snapshot(db, p.id, body.as_of)
        ps, pe = snap["performance"]["period_start"], snap["performance"]["period_end"]
        res = benchmarks.analyze(db, snap, b, dt.date.fromisoformat(ps) if ps else None, dt.date.fromisoformat(pe) if pe else None)
    except (analytics.AnalyticsError, benchmarks.BenchmarkError) as exc:
        raise HTTPException(409, str(exc))
    res = _jsonable(res)
    if body.save:
        run = AnalysisRun(client_id=p.client_id, kind="benchmark", params=_jsonable(body.model_dump()), result=res, created_by=user.id)
        db.add(run)
        db.flush()
        for k, v in (res.get("statistics") or {}).items():
            db.add(CalculatedMetric(analysis_run_id=run.id, portfolio_id=p.id, benchmark_id=b.id, metric_code=k, value=v,
                                    methodology="monthly series", inputs={"observations": res["series"]["observations"]}))
        audit(db, user.id, "analysis.benchmark", "analysis_run", run.id, client_id=p.client_id, details={"benchmark": b.code})
        db.commit()
        res["analysis_run_id"] = run.id
    return res


# ------------------------------------------------------------------ AI insights
class AskIn(BaseModel):
    client_id: int
    question: str
    portfolio_ids: list[int]
    package_id: int | None = None
    as_of: dt.date | None = None
    base_currency: str | None = None  # defaults to the client's base currency
    methodology: str = "reported"


@router.post("/insights/ask")
def ask(body: AskIn, db: Session = Depends(get_db), user: User = Depends(require("run_analysis"))):
    ensure_client_access(db, user, body.client_id)
    if not body.portfolio_ids:
        raise HTTPException(400, "Select at least one portfolio")
    if _check_portfolios(db, user, body.portfolio_ids) != body.client_id:
        raise HTTPException(400, "Portfolios must belong to the selected client")
    as_of = body.as_of
    if body.package_id:
        as_of = as_of or get_or_404(db, ReportingPackage, body.package_id, user).period.end_date
    try:
        ccy = (body.base_currency or db.get(Client, body.client_id).base_currency).upper()
        ctx = insights.build_context(db, body.client_id, body.portfolio_ids, as_of, ccy, body.methodology)
        resp, provider = insights.answer(db, body.question, ctx)
    except analytics.AnalyticsError as exc:
        raise HTTPException(409, str(exc))
    resp = _jsonable(resp)
    ins = AIInsight(client_id=body.client_id, package_id=body.package_id, question=body.question, intent=resp["intent"], response=resp,
                    provider=provider, created_by=user.id)
    db.add(ins)
    db.flush()
    audit(db, user.id, "insight.generated", "ai_insight", ins.id, client_id=body.client_id,
          details={"question": body.question, "provider": provider, "portfolios": body.portfolio_ids})
    db.commit()
    return to_dict(ins)


@router.get("/insights")
def list_insights(client_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    q = select(AIInsight).order_by(AIInsight.id.desc()).limit(200)
    allowed = accessible_client_ids(db, user)
    if allowed is not None:
        q = q.where(AIInsight.client_id.in_(list(allowed) or [-1]))
    if client_id:
        q = q.where(AIInsight.client_id == client_id)
    return [to_dict(i) for i in db.execute(q).scalars()]


class InsightReview(BaseModel):
    status: str
    comment: str | None = None


@router.post("/insights/{iid}/review")
def review_insight(iid: int, body: InsightReview, db: Session = Depends(get_db), user: User = Depends(require("approve_insight"))):
    i = get_or_404(db, AIInsight, iid, user)
    if body.status not in ("approved", "rejected"):
        raise HTTPException(400, "status must be approved or rejected")
    if i.created_by == user.id and user.role != "admin":
        raise HTTPException(409, "Four-eyes control: insights must be reviewed by someone other than the author")
    i.status, i.reviewed_by, i.review_comment = body.status, user.id, body.comment
    audit(db, user.id, f"insight.{body.status}", "ai_insight", i.id, client_id=i.client_id, details={"comment": body.comment})
    db.commit()
    return to_dict(i)


# ------------------------------------------------------------------ presentations & exports
@router.get("/presentations/sections")
def sections(user: User = Depends(require("read"))):
    return [{"key": k, "title": v} for k, v in SLIDES.items()]


@router.post("/presentations/generate")
async def generate(package_id: int = Form(...), portfolio_ids: str = Form(...), base_currency: str | None = Form(None),
                   methodology: str = Form("reported"), include_benchmark: bool = Form(True), sections: str = Form(",".join(DEFAULT_ORDER)),
                   insight_id: int | None = Form(None), formats: str = Form("pptx,pdf,xlsx"), template: UploadFile | None = File(None),
                   db: Session = Depends(get_db), user: User = Depends(require("generate_outputs"))):
    pkg = get_or_404(db, ReportingPackage, package_id, user)
    ids = [int(x) for x in portfolio_ids.split(",") if x.strip()]
    if _check_portfolios(db, user, ids) != pkg.client_id:
        raise HTTPException(400, "Portfolios must belong to the package client")
    if STATES.index(pkg.status) < STATES.index("reconciliation_completed"):
        raise HTTPException(409, "Presentations use approved figures only: complete reconciliation for this package first")
    if pkg.status == "published":
        raise HTTPException(409, "Package is published; outputs are frozen")
    insight = None
    if insight_id:
        ins = get_or_404(db, AIInsight, insight_id, user)
        if ins.status != "approved":
            raise HTTPException(409, "Only reviewer-approved insights can be included in a presentation")
        insight = ins.response
    as_of = pkg.period.end_date
    base_currency = base_currency or pkg.client.base_currency
    try:
        proxies = insights.class_proxy_returns(db, as_of, ids)
        comp = _jsonable(analytics.compare(db, ids, as_of, base_currency.upper(), methodology, proxies)) if len(ids) >= 2 else None
    except analytics.AnalyticsError as exc:
        raise HTTPException(409, str(exc))
    if comp is None:
        raise HTTPException(400, "Select two or three portfolios")
    bres = []
    for s in comp["snapshots"]:
        a = db.execute(select(BenchmarkAssignment).where(BenchmarkAssignment.portfolio_id == s["portfolio"]["id"],
                                                         BenchmarkAssignment.status.in_(["approved", "overridden"]))
                       .order_by(BenchmarkAssignment.id.desc())).scalars().first()
        if not a or not include_benchmark:
            bres.append(None)
            continue
        try:
            snap = analytics.snapshot(db, s["portfolio"]["id"], as_of)
            bres.append(_jsonable(benchmarks.analyze(db, snap, a.benchmark, pkg.period.start_date, pkg.period.end_date)))
        except benchmarks.BenchmarkError:
            bres.append(None)
    client = pkg.client
    tpl_bytes = await template.read() if template is not None else None
    status = f"DRAFT — {pkg.status.replace('_', ' ')}"
    sec_list = [s.strip() for s in sections.split(",") if s.strip()]
    run = AnalysisRun(client_id=client.id, package_id=pkg.id, kind="comparison", params={"portfolio_ids": ids, "methodology": methodology,
                                                                                         "base_currency": base_currency, "purpose": "presentation"},
                      result=comp, created_by=user.id)
    db.add(run)
    db.flush()
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = []
    fmts = {f.strip() for f in formats.split(",")}
    meta = {"analysis_run_id": run.id, "portfolio_ids": ids, "insight_id": insight_id, "sections": sec_list, "include_benchmark": include_benchmark}
    if "pptx" in fmts:
        try:
            data = build_deck(comparison=comp, benchmark_results=bres, insight=insight, client_name=client.name, brand_color=client.brand_color,
                              period_label=pkg.period.label, sections=sec_list, include_benchmark=include_benchmark, template=tpl_bytes, status=status)
        except Exception as exc:
            db.rollback()
            raise HTTPException(400, f"Presentation template could not be used: {exc}")
        out.append(store_output(db, client_id=client.id, package_id=pkg.id, kind="presentation_pptx", title=f"Portfolio Review — {pkg.period.label}",
                                filename=f"{client.code}_Portfolio_Review_{pkg.period.end_date:%Y%m%d}_{stamp}.pptx", data=data, user_id=user.id, meta=meta))
    if "pdf" in fmts:
        out.append(store_output(db, client_id=client.id, package_id=pkg.id, kind="presentation_pdf", title=f"Portfolio Review (PDF) — {pkg.period.label}",
                                filename=f"{client.code}_Portfolio_Review_{pkg.period.end_date:%Y%m%d}_{stamp}.pdf",
                                data=analysis_pdf(comp, bres, insight, client.name, pkg.period.label, status), user_id=user.id, meta=meta))
    if "xlsx" in fmts:
        out.append(store_output(db, client_id=client.id, package_id=pkg.id, kind="analysis_workbook", title=f"Analysis Workbook — {pkg.period.label}",
                                filename=f"{client.code}_Analysis_{pkg.period.end_date:%Y%m%d}_{stamp}.xlsx", data=analysis_workbook(comp, bres),
                                user_id=user.id, meta=meta))
    audit(db, user.id, "presentation.generated", "reporting_package", pkg.id, client_id=client.id, details={**meta, "outputs": [o.id for o in out]})
    db.commit()
    return [to_dict(o) for o in out]


@router.get("/outputs")
def list_outputs(client_id: int | None = None, package_id: int | None = None, kind: str | None = None, db: Session = Depends(get_db),
                 user: User = Depends(require("read"))):
    q = select(GeneratedReport).order_by(GeneratedReport.created_at.desc()).limit(500)
    allowed = accessible_client_ids(db, user)
    if allowed is not None:
        q = q.where(GeneratedReport.client_id.in_(list(allowed) or [-1]))
    if client_id:
        q = q.where(GeneratedReport.client_id == client_id)
    if package_id:
        q = q.where(GeneratedReport.package_id == package_id)
    if kind:
        q = q.where(GeneratedReport.kind == kind)
    return [to_dict(g, exclude={"storage_key"}) for g in db.execute(q).scalars()]


MEDIA = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation", "pdf": "application/pdf", "zip": "application/zip"}


@router.get("/outputs/{oid}/download")
def download_output(oid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    g = get_or_404(db, GeneratedReport, oid, user)
    if user.role == "readonly" and g.status != "published":
        raise HTTPException(403, "Read-only users can download published outputs only")
    audit(db, user.id, "output.downloaded", "generated_report", g.id, client_id=g.client_id)
    db.commit()
    return Response(get_storage().get(g.storage_key), media_type=MEDIA.get(g.filename.rsplit(".", 1)[-1], "application/octet-stream"),
                    headers={"Content-Disposition": f'attachment; filename="{g.filename}"'})


@router.post("/packages/{pid}/bundle")
def bundle(pid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    pkg = get_or_404(db, ReportingPackage, pid, user)
    if user.role == "readonly" and pkg.status != "published":
        raise HTTPException(403, "Read-only users can download published packages only")
    data = package_zip(db, pkg, only_published=pkg.status == "published")
    g = store_output(db, client_id=pkg.client_id, package_id=pkg.id, kind="package_zip", title=f"Reporting package — {pkg.name}",
                     filename=f"{pkg.client.code}_{pkg.period.end_date:%Y%m%d}_reporting_package.zip", data=data, user_id=user.id,
                     meta={"package_status": pkg.status})
    if pkg.status == "published":
        g.status = "published"
    audit(db, user.id, "package.bundled", "generated_report", g.id, client_id=pkg.client_id)
    db.commit()
    return to_dict(g, exclude={"storage_key"})


# ------------------------------------------------------------------ dashboard
@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), user: User = Depends(require("read"))):
    allowed = accessible_client_ids(db, user)

    def scope(q, col):
        return q.where(col.in_(list(allowed) or [-1])) if allowed is not None else q

    clients = db.execute(scope(select(func.count()).select_from(Client).where(Client.is_active.is_(True)), Client.id)).scalar()
    portfolios = db.execute(scope(select(func.count()).select_from(Portfolio).where(Portfolio.is_active.is_(True)), Portfolio.client_id)).scalar()
    recent = db.execute(scope(select(UploadedReport).order_by(UploadedReport.created_at.desc()).limit(8), UploadedReport.client_id)).scalars().all()
    awaiting = db.execute(scope(select(ReportingPackage).where(ReportingPackage.status.in_(["data_extracted", "mappings_reviewed",
                                                                                            "reconciliation_completed", "analyst_approved"])),
                                ReportingPackage.client_id)).scalars().all()
    by_status = dict(db.execute(scope(select(UploadedReport.status, func.count()).group_by(UploadedReport.status), UploadedReport.client_id)).all())
    pkg_status = dict(db.execute(scope(select(ReportingPackage.status, func.count()).group_by(ReportingPackage.status), ReportingPackage.client_id)).all())
    exc_q = select(ReconciliationException.severity, func.count()).outerjoin(UploadedReport, ReconciliationException.report_id == UploadedReport.id) \
        .outerjoin(ReportingPackage, ReconciliationException.package_id == ReportingPackage.id) \
        .where(ReconciliationException.status == "open")
    if allowed is not None:
        exc_q = exc_q.where((UploadedReport.client_id.in_(list(allowed) or [-1])) | (ReportingPackage.client_id.in_(list(allowed) or [-1])))
    exceptions = dict(db.execute(exc_q.group_by(ReconciliationException.severity)).all())
    outputs = db.execute(scope(select(GeneratedReport).order_by(GeneratedReport.created_at.desc()).limit(8), GeneratedReport.client_id)).scalars().all()
    names = {c.id: c.name for c in db.execute(select(Client)).scalars()}
    return {"total_clients": clients, "total_portfolios": portfolios,
            "recent_uploads": [{**to_dict(r, exclude={"storage_key", "detected"}), "client_name": names.get(r.client_id)} for r in recent],
            "awaiting_review": [{"id": p.id, "name": p.name, "client_name": names.get(p.client_id), "status": p.status} for p in awaiting],
            "processing_status": by_status, "package_status": pkg_status, "open_exceptions": exceptions,
            "recent_outputs": [{**to_dict(g, exclude={"storage_key", "meta"}), "client_name": names.get(g.client_id)} for g in outputs]}


# ------------------------------------------------------------------ client dashboard
@router.get("/clients/{cid}/dashboard")
def client_dashboard(cid: int, db: Session = Depends(get_db), user: User = Depends(require("read"))):
    """One client's position: portfolios with their latest approved figures, totals in the client's base currency,
    workflow, issues and outputs. Figures come only from committed (reviewed) reports; read-only users see only
    figures whose report belongs to a published package. Nothing is estimated: missing data is reported as missing."""
    ensure_client_access(db, user, cid)
    client = get_or_404(db, Client, cid, user)
    base = client.base_currency
    pkgs = db.execute(select(ReportingPackage).where(ReportingPackage.client_id == cid)
                      .order_by(ReportingPackage.created_at.desc())).scalars().all()
    pkg_by_id = {p.id: p for p in pkgs}
    rows, notes = [], []
    total, total_complete, alloc_values = 0.0, True, {}
    for port in db.execute(select(Portfolio).where(Portfolio.client_id == cid, Portfolio.is_active.is_(True))
                           .order_by(Portfolio.name)).scalars():
        row = {"id": port.id, "name": port.name, "account": port.account_number, "currency": port.base_currency,
               "manager": port.manager.name if port.manager else None, "status": "no_data", "message": None}
        a = db.execute(select(BenchmarkAssignment).where(BenchmarkAssignment.portfolio_id == port.id,
                                                         BenchmarkAssignment.status.in_(["approved", "overridden"]))
                       .order_by(BenchmarkAssignment.id.desc())).scalars().first()
        row["benchmark"] = a.benchmark.name if a else None
        snap = None
        try:
            snap = analytics.snapshot(db, port.id, None, base)
        except analytics.AnalyticsError as exc:
            msg = str(exc)
            if "FX" in msg or "rate" in msg.lower():
                try:  # show the portfolio in its own currency; it just cannot be added to the client total
                    snap = analytics.snapshot(db, port.id, None, None)
                    row["message"] = f"Shown in {snap['performance']['currency_local']}: no approved {snap['performance']['currency_local']}->{base} FX rate, so it is excluded from the total"
                    total_complete = False
                except analytics.AnalyticsError as exc2:
                    row["message"] = str(exc2)
            else:
                row["message"] = "No reviewed data yet — upload and approve a report for this portfolio"
        if snap:
            rep = db.get(UploadedReport, snap["source"]["report_id"])
            pkg = pkg_by_id.get(rep.package_id) if rep and rep.package_id else None
            if user.role == "readonly" and (not pkg or pkg.status != "published"):
                row["message"] = "Figures not yet published"
                rows.append(row)
                continue
            perf = snap["performance"]
            row.update({"status": "ok", "value": perf["total_value"], "value_currency": perf["currency_base"],
                        "value_local": perf["total_value_local"], "local_currency": perf["currency_local"],
                        "period_start": perf["period_start"], "period_end": perf["period_end"],
                        "return_reported": perf["twr_reported"], "return_basis": perf.get("return_methodology_reported"),
                        "income": perf["investment_income"], "fees": perf["fees"], "allocation": snap["allocation"],
                        "monthly_returns": snap["monthly_returns"], "top_holdings": snap["top_holdings"][:5],
                        "source_file": snap["source"]["filename"], "is_synthetic": snap["source"]["is_synthetic"],
                        "package": {"id": pkg.id, "name": pkg.name, "status": pkg.status} if pkg else None,
                        "limitations": snap["limitations"]})
            if perf["currency_base"] == base and perf["total_value"] is not None:
                total += perf["total_value"]
                for k, w in (snap["allocation"] or {}).items():
                    alloc_values[k] = alloc_values.get(k, 0.0) + (w or 0) * perf["total_value"]
            elif perf["total_value"] is None:
                total_complete = False
        else:
            total_complete = False
        rows.append(row)
    with_data = [r for r in rows if r["status"] == "ok"]
    periods = sorted({r["period_end"] for r in with_data if r.get("period_end")})
    if len(periods) > 1:
        notes.append(f"Portfolios are reported to different dates ({', '.join(periods)}); the total adds the latest value of each.")
    if not total_complete and with_data:
        notes.append("The total excludes portfolios without reviewed data or without an approved FX rate.")
    combined_alloc = {k: v / total for k, v in alloc_values.items()} if total else {}
    exc_rows = dict(db.execute(select(ReconciliationException.severity, func.count())
                               .outerjoin(UploadedReport, ReconciliationException.report_id == UploadedReport.id)
                               .outerjoin(ReportingPackage, ReconciliationException.package_id == ReportingPackage.id)
                               .where(ReconciliationException.status == "open",
                                      (UploadedReport.client_id == cid) | (ReportingPackage.client_id == cid))
                               .group_by(ReconciliationException.severity)).all())
    outs_q = select(GeneratedReport).where(GeneratedReport.client_id == cid).order_by(GeneratedReport.created_at.desc()).limit(10)
    outputs = [to_dict(g, exclude={"storage_key", "meta"}) for g in db.execute(outs_q).scalars()
               if user.role != "readonly" or g.status == "published"]
    uploads = [to_dict(r, exclude={"storage_key", "detected"}) for r in db.execute(
        select(UploadedReport).where(UploadedReport.client_id == cid).order_by(UploadedReport.created_at.desc()).limit(8)).scalars()] \
        if user.role != "readonly" else []
    ins = [{"id": i.id, "question": i.question, "status": i.status, "created_at": i.created_at.isoformat() if i.created_at else None}
           for i in db.execute(select(AIInsight).where(AIInsight.client_id == cid).order_by(AIInsight.id.desc()).limit(5)).scalars()
           if user.role != "readonly" or i.status == "approved"]
    return _jsonable({
        "client": to_dict(client, exclude={"brand_logo_key"}), "base_currency": base,
        "totals": {"value": total if with_data else None, "complete": total_complete, "portfolios": len(rows),
                   "portfolios_with_data": len(with_data), "allocation": combined_alloc},
        "portfolios": rows, "notes": notes,
        "packages": [{"id": p.id, "name": p.name, "status": p.status,
                      "period": f"{p.period.start_date} → {p.period.end_date}" if p.period else None} for p in pkgs[:10]],
        "open_exceptions": exc_rows, "recent_outputs": outputs, "recent_uploads": uploads, "insights": ins,
    })
