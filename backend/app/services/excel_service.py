"""Template runs: resolve approved values (with source trace) -> write cells -> recalc -> validate -> outputs."""
from __future__ import annotations

import datetime as dt
import io
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..catalog import METRICS
from ..models import (
    ExcelTemplate,
    ExtractedValue,
    FinancialMetric,
    GeneratedReport,
    Holding,
    Portfolio,
    ReportingPackage,
    TemplateMapping,
    TemplateRun,
    UploadedReport,
)
from ..storage import get_storage, sha256_bytes
from .excel_engine import CellWrite, META_FIELDS, compare_structure, find_check_cells, recalculate, write_cells
from .exceptions import add_exception
from .fx import FxRateMissing, convert


def simple_xlsx(sheets: dict[str, list[list]], title: str | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name[:31])
        for i, r in enumerate(rows):
            ws.append([("" if v is None else v if isinstance(v, (int, float, str, dt.date)) else str(v)) for v in r])
            if i == 0:
                for c in ws[1]:
                    c.font = Font(bold=True, color="FFFFFF")
                    c.fill = PatternFill("solid", fgColor="0B3D5C")
        for col in ws.columns:
            width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
            ws.column_dimensions[col[0].column_letter].width = min(60, max(10, width + 2))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def store_output(db: Session, *, client_id: int, package_id: int | None, kind: str, title: str, filename: str, data: bytes,
                 user_id: int | None, meta: dict | None = None) -> GeneratedReport:
    prior = db.execute(select(GeneratedReport).where(GeneratedReport.client_id == client_id, GeneratedReport.kind == kind,
                                                     GeneratedReport.package_id == package_id)).scalars().all()
    key = get_storage().put(data, f"outputs/{client_id}", filename)
    gr = GeneratedReport(client_id=client_id, package_id=package_id, kind=kind, title=title, filename=filename, storage_key=key,
                         sha256=sha256_bytes(data), version=len(prior) + 1, meta=meta or {}, created_by=user_id)
    db.add(gr)
    db.flush()
    return gr


class ValueResolver:
    """Looks up approved standardized values for a package, with source information."""

    def __init__(self, db: Session, package: ReportingPackage, report_ids: list[int] | None = None):
        self.db, self.pkg = db, package
        self.report_ids = [r for r in db.execute(select(UploadedReport.id).where(UploadedReport.package_id == package.id,
                                                                                    UploadedReport.status == "committed")).scalars()
                           if report_ids is None or r in report_ids]
        self.as_of = package.period.end_date

    def _source(self, fm: FinancialMetric) -> dict:
        src = {"financial_metric_id": fm.id, "report_id": fm.report_id}
        if fm.extracted_value_id:
            ev = self.db.get(ExtractedValue, fm.extracted_value_id)
            rep = self.db.get(UploadedReport, fm.report_id)
            src.update({"extracted_value_id": ev.id, "filename": rep.filename, "page": ev.page, "source_ref": ev.source_ref,
                        "raw_label": ev.raw_label, "raw_value": ev.raw_value, "confidence": ev.confidence,
                        "overridden": ev.override_value is not None})
        return src

    def metric(self, portfolio_id: int, code: str, dimension: str | None = None) -> tuple[Decimal | None, dict]:
        q = select(FinancialMetric).where(FinancialMetric.portfolio_id == portfolio_id, FinancialMetric.metric_code == code,
                                          FinancialMetric.report_id.in_(self.report_ids or [-1]))
        q = q.where(FinancialMetric.dimension == dimension) if dimension else q.where(FinancialMetric.dimension.is_(None))
        rows = list(self.db.execute(q).scalars())
        rows = [r for r in rows if r.as_of_date == self.as_of] or rows
        if rows:
            vals = {Decimal(str(r.value)) for r in rows}
            if len(vals) > 1:
                return None, {"conflict": [str(v) for v in vals], "sources": [self._source(r) for r in rows]}
            return Decimal(str(rows[0].value)), self._source(rows[0])
        # derived values (deterministic sums of approved values, labelled as derived)
        if code == "allocation_value" and dimension:
            hs = self.holdings(portfolio_id)
            if hs:
                tot = sum((Decimal(str(h.market_value)) for h in hs if h.asset_class == dimension and h.market_value is not None), Decimal(0))
                return tot, {"derived": f"Sum of approved holdings classified as {dimension}", "holding_count": len(hs)}
        if code == "investment_income":
            d, s1 = self.metric(portfolio_id, "dividend_income")
            i, s2 = self.metric(portfolio_id, "interest_income")
            if d is not None and i is not None:
                return d + i, {"derived": "dividend_income + interest_income", "components": [s1, s2]}
        if code == "net_flows":
            c, _ = self.metric(portfolio_id, "contributions")
            w, _ = self.metric(portfolio_id, "withdrawals")
            if c is not None and w is not None:
                return c - w, {"derived": "contributions - withdrawals"}
        return None, {"missing": True}

    def holdings(self, portfolio_id: int) -> list[Holding]:
        return self.db.execute(select(Holding).where(Holding.portfolio_id == portfolio_id, Holding.report_id.in_(self.report_ids or [-1]))
                               .order_by(Holding.market_value.desc())).scalars().all()

    def report_currency(self, portfolio_id: int) -> str | None:
        rep = self.db.execute(select(UploadedReport).where(UploadedReport.portfolio_id == portfolio_id,
                                                           UploadedReport.id.in_(self.report_ids or [-1]))).scalars().first()
        return rep.currency if rep else None


def run_template(db: Session, template: ExcelTemplate, pkg: ReportingPackage, user_id: int | None,
                 report_ids: list[int] | None = None, default_portfolio_id: int | None = None) -> TemplateRun:
    """Populate a template. report_ids limits the source reports; default_portfolio_id is used for mappings that name no
    portfolio (a template filled from a single report)."""
    mappings = db.execute(select(TemplateMapping).where(TemplateMapping.template_id == template.id,
                                                        TemplateMapping.status == "approved")).scalars().all()
    if not mappings:
        raise ValueError("Template has no approved mappings")
    resolver = ValueResolver(db, pkg, report_ids)
    if not resolver.report_ids:
        raise ValueError("Package has no committed (approved) reports — review and approve extracted data first")
    run = TemplateRun(template_id=template.id, package_id=pkg.id, as_of_date=resolver.as_of, created_by=user_id, status="running")
    db.add(run)
    db.flush()
    target_ccy = (template.analysis or {}).get("target_currency")
    writes: list[CellWrite] = []
    problems: list[dict] = []
    ports = {p.id: p for p in db.execute(select(Portfolio).where(Portfolio.client_id == template.client_id)).scalars()}

    def add_problem(severity, code, msg, m: TemplateMapping, extra=None):
        problems.append({"severity": severity, "code": code, "message": msg, "mapping_id": m.id, "sheet": m.sheet, "cell": m.cell, **(extra or {})})

    for m in mappings:
        port = ports.get(m.portfolio_id) if m.portfolio_id else ports.get(default_portfolio_id) if default_portfolio_id else None
        if m.metric_code and m.metric_code.startswith("meta:"):
            val = {"meta:report_date": resolver.as_of, "meta:client_name": pkg.client.name,
                   "meta:period_label": pkg.period.label, "meta:period_start": pkg.period.start_date}.get(m.metric_code)
            writes.append(CellWrite(m.sheet, m.cell, val, m.allow_formula_override,
                                    {"mapping_id": m.id, "metric": m.metric_code, "label": META_FIELDS.get(m.metric_code), "source": {"package": pkg.id}}))
            continue
        if m.mapping_type == "holdings_table":
            if not port:
                add_problem("critical", "mapping_missing_portfolio", "Holdings table mapping has no portfolio", m)
                continue
            cfg = m.config or {}
            hs = resolver.holdings(port.id)
            cap = cfg["last_row"] - cfg["first_row"] + 1
            if len(hs) > cap:
                add_problem("critical", "table_capacity", f"Template table holds {cap} rows; portfolio has {len(hs)} holdings. "
                                                          "Extend the template table and re-approve the mapping.", m)
            ccy = resolver.report_currency(port.id)
            for i in range(cap):
                row = cfg["first_row"] + i
                h = hs[i] if i < len(hs) else None
                for col, fld in cfg["columns"].items():
                    if col in cfg.get("formula_columns", []):
                        continue
                    val = None
                    if h is not None:
                        val = {"name": h.name, "isin": h.isin, "ticker": h.ticker, "asset_class": h.asset_class, "sector": h.sector,
                               "geography": h.geography, "currency": h.currency, "quantity": h.quantity, "price": h.price,
                               "market_value": h.market_value, "cost_basis": h.cost_basis, "unrealized_gain": h.unrealized_gain,
                               "realized_gain": h.realized_gain, "income": h.income, "weight": h.weight, "identifier": None,
                               "period_return": h.period_return}.get(fld)
                        if target_ccy and fld in ("market_value", "cost_basis", "unrealized_gain", "price") and val is not None and ccy and ccy != target_ccy:
                            try:
                                val, _ = convert(db, val, ccy, target_ccy, resolver.as_of)
                            except FxRateMissing as exc:
                                add_problem("critical", "fx_missing", str(exc), m)
                                val = None
                    src = {"holding_id": h.id, "extracted_value_id": h.extracted_value_id, "report_id": h.report_id} if h else {"cleared": True}
                    writes.append(CellWrite(m.sheet, f"{col}{row}", val, False,
                                            {"mapping_id": m.id, "metric": f"holding.{fld}", "portfolio": port.name, "source": src}))
            continue
        if m.mapping_type == "period_row":
            cfg = m.config or {}
            col = next((c for c, d in (cfg.get("date_columns") or {}).items() if d == resolver.as_of.isoformat()), None)
            if not col:
                add_problem("critical", "period_column_missing", f"No column for {resolver.as_of} in template header row", m)
                continue
            target = f"{col}{int(''.join(ch for ch in m.cell if ch.isdigit()))}"
        else:
            target = m.cell
        if not port:
            add_problem("critical", "mapping_missing_portfolio", f"Mapping for '{m.label}' has no portfolio assigned", m)
            continue
        val, src = resolver.metric(port.id, m.metric_code, m.dimension)
        if src.get("conflict"):
            add_problem("critical", "conflicting_values", f"Conflicting approved values for {m.metric_code}: {src['conflict']}", m)
            continue
        if val is None:
            on_missing = (m.config or {}).get("on_missing", "clear")
            add_problem("warning", "value_missing",
                        f"No approved value for '{METRICS.get(m.metric_code, {}).get('name', m.metric_code)}' ({port.name}); "
                        f"cell {'cleared' if on_missing == 'clear' else 'left unchanged'} — not estimated", m)
            if on_missing == "clear":
                writes.append(CellWrite(m.sheet, target, None, False, {"mapping_id": m.id, "metric": m.metric_code,
                                                                     "portfolio": port.name, "source": {"missing": True}}))
            continue
        unit = METRICS.get(m.metric_code, {}).get("unit")
        ccy = resolver.report_currency(port.id)
        if target_ccy and unit == "amount" and ccy and ccy != target_ccy:
            try:
                val, fx = convert(db, val, ccy, target_ccy, resolver.as_of)
                src = {**src, "fx": fx}
            except FxRateMissing as exc:
                add_problem("critical", "fx_missing", str(exc), m)
                continue
        writes.append(CellWrite(m.sheet, target, val, m.allow_formula_override,
                                {"mapping_id": m.id, "metric": m.metric_code, "dimension": m.dimension, "portfolio": port.name,
                                 "currency": target_ccy or ccy, "source": src}))
    original = get_storage().get(template.storage_key)
    res = write_cells(original, writes)
    recalced, calc_info = recalculate(res.data)
    overridden = {(a["sheet"], a["cell"]) for a in res.applied if a.get("formula_overridden")}
    structure = compare_structure(original, recalced, overridden)
    checks = find_check_cells(calc_info.get("values", {}), recalced)
    for p in problems:
        add_exception(db, check_code=p["code"], severity=p["severity"], message=f"{p['sheet']}!{p['cell']}: {p['message']}",
                      category="excel", package_id=pkg.id, template_run_id=run.id, details=p)
    for s in res.skipped:
        sev = "info" if "formula cell preserved" in s["reason"] else "warning"
        add_exception(db, check_code="cell_skipped", severity=sev, message=f"{s['sheet']}!{s['cell']} not written: {s['reason']}",
                      category="excel", package_id=pkg.id, template_run_id=run.id, details={k: v for k, v in s.items() if k != "source"})
    for i in structure["issues"]:
        add_exception(db, check_code=i["check"], severity="critical", message=i["message"], category="excel", package_id=pkg.id,
                      template_run_id=run.id)
    for c in checks:
        add_exception(db, check_code="template_check_nonzero", severity="critical",
                      message=f"Template check '{c['label']}' at {c['cell']} = {c['value']:,.2f} (expected 0) — unexplained difference",
                      category="excel", package_id=pkg.id, template_run_id=run.id, actual=c["value"], expected=0)
    for e in calc_info.get("error_values", []):
        add_exception(db, check_code="formula_error", severity="critical", message=f"Formula evaluates to an error: {e}",
                      category="excel", package_id=pkg.id, template_run_id=run.id)
    run.change_log = [{k: (v if not isinstance(v, Decimal) else str(v)) for k, v in a.items()} for a in res.applied]
    run.validation = {"structure": structure, "recalculation": {k: v for k, v in calc_info.items() if k != "values"},
                      "template_checks": checks, "problems": problems, "skipped": res.skipped,
                      "cells_written": len(res.applied), "cells_skipped": len(res.skipped)}
    run.portfolio_ids = sorted({m.portfolio_id for m in mappings if m.portfolio_id})
    serious = (any(p["severity"] in ("critical", "warning") for p in problems) or structure["issues"] or checks
               or calc_info.get("error_values") or any("formula cell preserved" not in s["reason"] for s in res.skipped))
    run.status = "completed_with_exceptions" if serious else "completed"
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    base = template.filename.rsplit(".", 1)[0]
    out = store_output(db, client_id=template.client_id, package_id=pkg.id, kind="excel_workbook",
                       title=f"{template.name} — {pkg.period.label}", filename=f"{base}_{pkg.period.end_date:%Y%m%d}_{stamp}.xlsx",
                       data=recalced, user_id=user_id, meta={"template_id": template.id, "template_version": template.version,
                                                             "template_run_id": run.id})
    run.output_report_id = out.id
    _store_run_reports(db, template, pkg, run, user_id, stamp)
    return run


def _src_text(src: dict | None) -> str:
    if not src:
        return ""
    if src.get("derived"):
        return f"DERIVED: {src['derived']}"
    if src.get("missing"):
        return "MISSING — cell cleared"
    if src.get("cleared"):
        return "Unused table row — cleared"
    parts = [src.get("filename", f"report #{src.get('report_id')}")]
    if src.get("page"):
        parts.append(f"page {src['page']}")
    if src.get("source_ref"):
        parts.append(src["source_ref"])
    if src.get("extracted_value_id"):
        parts.append(f"EV#{src['extracted_value_id']}")
    if src.get("fx"):
        parts.append(f"FX {src['fx'].get('pair')} {src['fx'].get('rate')} ({src['fx'].get('source')})")
    return " | ".join(str(p) for p in parts)


def _store_run_reports(db: Session, template: ExcelTemplate, pkg: ReportingPackage, run: TemplateRun, user_id, stamp: str) -> None:
    from ..models import ReconciliationException

    change = [["Sheet", "Cell", "Metric", "Portfolio", "Old value", "New value", "Formula overridden", "Source"]]
    for a in run.change_log:
        change.append([a["sheet"], a["cell"], a.get("metric"), a.get("portfolio"), a.get("old_value"), a.get("new_value"),
                       "YES" if a.get("formula_overridden") else "", _src_text(a.get("source"))])
    maps = db.execute(select(TemplateMapping).where(TemplateMapping.template_id == template.id)).scalars().all()
    ports = {p.id: p.name for p in db.execute(select(Portfolio).where(Portfolio.client_id == template.client_id)).scalars()}
    mapping = [["Mapping ID", "Type", "Sheet", "Cell", "Label", "Metric", "Dimension", "Portfolio", "Status", "Formula override", "Confidence"]]
    for m in maps:
        mapping.append([m.id, m.mapping_type, m.sheet, m.cell, m.label, m.metric_code, m.dimension, ports.get(m.portfolio_id),
                        m.status, "YES" if m.allow_formula_override else "", m.confidence])
    v = run.validation
    recon = [["Check", "Result", "Detail"],
             ["Formulas checked for integrity", "PASS" if not any(i["check"] == "formula_integrity" for i in v["structure"]["issues"]) else "FAIL",
              v["structure"]["formulas_checked"]],
             ["Structure / charts / styles / named ranges preserved", "PASS" if v["structure"]["passed"] else "FAIL",
              "; ".join(i["message"] for i in v["structure"]["issues"])[:500]],
             ["Formulas evaluated", "PASS" if not v["recalculation"].get("failed") else "PARTIAL",
              f"{v['recalculation'].get('evaluated')} evaluated, {v['recalculation'].get('failed')} not evaluable"],
             ["Template check cells (difference rows = 0)", "PASS" if not v["template_checks"] else "FAIL",
              "; ".join(f"{c['cell']}={c['value']:,.2f}" for c in v["template_checks"])]]
    for c in (pkg.reconciliation or {}).get("checks", []):
        recon.append([f"[{c.get('filename')}] {c.get('name')}", c.get("status", "").upper(), c.get("message")])
    exc = db.execute(select(ReconciliationException).where(ReconciliationException.package_id == pkg.id)).scalars().all()
    exrows = [["ID", "Category", "Severity", "Check", "Message", "Status", "Resolution"]]
    for e in exc:
        exrows.append([e.id, e.category, e.severity, e.check_code, e.message, e.status, e.resolution_note])
    for kind, title, sheets in (("change_log", "Change Log", {"Change Log": change}),
                                ("mapping_report", "Mapping Report", {"Template Mappings": mapping}),
                                ("reconciliation_report", "Reconciliation Report", {"Reconciliation": recon}),
                                ("exception_report", "Exception Report", {"Exceptions": exrows})):
        store_output(db, client_id=template.client_id, package_id=pkg.id, kind=kind, title=f"{title} — {template.name}",
                     filename=f"{kind}_{pkg.period.end_date:%Y%m%d}_{stamp}.xlsx", data=simple_xlsx(sheets), user_id=user_id,
                     meta={"template_run_id": run.id})
