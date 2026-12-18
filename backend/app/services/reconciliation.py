"""Reconciliation engine: validates standardized figures; never alters them to make checks pass."""
from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import CashFlow, ExtractedValue, FinancialMetric, Holding, ReportingPackage, UploadedReport
from .exceptions import add_exception, clear_open_exceptions
from .returns import link, modified_dietz, modified_dietz_midpoint

D = Decimal


def tolerance(reference: Decimal | None) -> Decimal:
    s = get_settings()
    ref = abs(reference) if reference is not None else D(0)
    return max(D(str(s.reconciliation_tolerance_abs)), ref * D(str(s.reconciliation_tolerance_rel)))


def report_metrics(db: Session, report_id: int) -> dict[str, Decimal]:
    rows = db.execute(select(FinancialMetric).where(FinancialMetric.report_id == report_id,
                                                    FinancialMetric.dimension.is_(None),
                                                    FinancialMetric.metric_code.notin_(["monthly_return", "monthly_benchmark_return"]))).scalars()
    return {r.metric_code: D(str(r.value)) for r in rows}


def reconcile_report(db: Session, rep: UploadedReport, package_id: int | None) -> list[dict]:
    checks: list[dict] = []
    m = report_metrics(db, rep.id)
    holdings = db.execute(select(Holding).where(Holding.report_id == rep.id)).scalars().all()
    allocs = db.execute(select(FinancialMetric).where(FinancialMetric.report_id == rep.id,
                                                      FinancialMetric.metric_code.in_(["allocation_value", "allocation_weight"]))).scalars().all()
    profile = (rep.manager.profile if rep.manager else {}) or {}
    ctx = dict(package_id=package_id, report_id=rep.id, portfolio_id=rep.portfolio_id, category="reconciliation")

    def record(code, name, status, severity, message, expected=None, actual=None, details=None):
        checks.append({"report_id": rep.id, "filename": rep.filename, "check": code, "name": name, "status": status,
                       "severity": severity if status == "fail" else None, "message": message,
                       "expected": None if expected is None else str(expected), "actual": None if actual is None else str(actual),
                       "difference": None if expected is None or actual is None else str(D(str(actual)) - D(str(expected)))})
        if status == "fail":
            add_exception(db, check_code=code, severity=severity, message=message, expected=expected, actual=actual,
                          details=details, **ctx)

    closing = m.get("closing_value")
    if closing is None:
        record("closing_value_present", "Closing value present", "fail", "critical",
               "Approved closing portfolio value is missing — valuation cannot be reconciled")
    # 1. holdings vs closing value
    mv = [D(str(h.market_value)) for h in holdings if h.market_value is not None]
    if holdings and closing is not None:
        tot = sum(mv, D(0))
        ok = abs(tot - closing) <= tolerance(closing)
        record("holdings_vs_closing", "Sum of holdings = closing value", "pass" if ok else "fail", "critical",
               "Holdings reconcile to closing value" if ok else
               f"Sum of holdings {tot:,.2f} differs from closing value {closing:,.2f} by {tot - closing:,.2f}", closing, tot)
        missing_mv = [h.name for h in holdings if h.market_value is None]
        if missing_mv:
            record("holdings_missing_values", "All holdings have market values", "fail", "critical",
                   f"{len(missing_mv)} holding(s) lack market values: {', '.join(missing_mv[:5])}")
    elif closing is not None:
        record("holdings_vs_closing", "Sum of holdings = closing value", "skipped", None, "No approved holdings for this report")
    # 2. reported holdings total
    if holdings and "holdings_total" in m:
        tot = sum(mv, D(0))
        ok = abs(tot - m["holdings_total"]) <= tolerance(m["holdings_total"])
        record("holdings_total_row", "Holdings add up to reported total row", "pass" if ok else "fail", "critical",
               "Holdings add up to the document's total row" if ok else
               f"Holdings sum {tot:,.2f} vs document total row {m['holdings_total']:,.2f}", m["holdings_total"], tot)
    # 3. roll-forward
    if all(k in m for k in ("opening_value", "closing_value")):
        income = m.get("investment_income")
        if income is None and ("dividend_income" in m or "interest_income" in m):
            income = m.get("dividend_income", D(0)) + m.get("interest_income", D(0))
        change = m.get("change_in_value")
        fees = m.get("total_fees", m.get("management_fees", D(0)) + m.get("other_fees", D(0)))
        if change is None:
            record("roll_forward", "Opening + flows + income + change − fees = closing", "skipped", None,
                   "Change in market value not reported — roll-forward cannot be verified (not estimated)")
        else:
            contrib, withd = m.get("contributions", D(0)), m.get("withdrawals", D(0))
            if "net_flows" in m and "contributions" not in m and "withdrawals" not in m:
                contrib, withd = m["net_flows"], D(0)
            fee_term = D(0) if profile.get("fees_in_change_in_value") else fees
            expected = m["opening_value"] + contrib - withd + (income or D(0)) + change - fee_term
            ok = abs(expected - m["closing_value"]) <= tolerance(m["closing_value"])
            record("roll_forward", "Opening + flows + income + change − fees = closing", "pass" if ok else "fail", "critical",
                   "Roll-forward reconciles" if ok else
                   f"Roll-forward gives {expected:,.2f} but closing value is {m['closing_value']:,.2f} "
                   f"(difference {m['closing_value'] - expected:,.2f}). Check fee treatment / missing components.",
                   expected, m["closing_value"],
                   {"components": {k: str(v) for k, v in {"opening": m["opening_value"], "contributions": contrib, "withdrawals": withd,
                                                         "income": income, "change_in_value": change, "fees": fee_term}.items()}})
    # 4. income components
    if all(k in m for k in ("investment_income", "dividend_income", "interest_income")):
        s = m["dividend_income"] + m["interest_income"]
        ok = abs(s - m["investment_income"]) <= tolerance(m["investment_income"])
        record("income_components", "Dividends + interest = total income", "pass" if ok else "fail", "warning",
               "Income components reconcile" if ok else
               f"Dividends + interest = {s:,.2f} vs total income {m['investment_income']:,.2f} (other income types may exist)",
               m["investment_income"], s)
    # 5. allocation totals
    av = [D(str(a.value)) for a in allocs if a.metric_code == "allocation_value"]
    aw = [D(str(a.value)) for a in allocs if a.metric_code == "allocation_weight"]
    if av and closing is not None:
        ok = abs(sum(av) - closing) <= tolerance(closing)
        record("allocation_value_total", "Asset allocation values = closing value", "pass" if ok else "fail", "critical",
               "Allocation values reconcile" if ok else f"Allocation values sum to {sum(av):,.2f} vs closing {closing:,.2f}",
               closing, sum(av))
    if aw:
        ok = abs(sum(aw) - 1) <= D("0.005")
        record("allocation_weight_total", "Asset allocation weights = 100%", "pass" if ok else "fail", "warning",
               "Allocation weights sum to 100%" if ok else f"Allocation weights sum to {sum(aw) * 100:.2f}%", D(1), sum(aw))
    if holdings and closing:
        by_class = defaultdict(lambda: D(0))
        for h in holdings:
            if h.market_value is not None:
                by_class[h.asset_class or "Other"] += D(str(h.market_value))
        for a in allocs:
            if a.metric_code == "allocation_value" and a.dimension in by_class:
                ok = abs(by_class[a.dimension] - D(str(a.value))) <= tolerance(D(str(a.value)))
                if not ok:
                    record("allocation_vs_holdings", f"Allocation '{a.dimension}' = holdings in class", "fail", "warning",
                           f"Holdings classified as {a.dimension} total {by_class[a.dimension]:,.2f} vs reported allocation "
                           f"{D(str(a.value)):,.2f} — classification differences between holdings and allocation table",
                           D(str(a.value)), by_class[a.dimension])
    # 6. duplicate holdings
    dup = [k for k, c in Counter(h.isin for h in holdings if h.isin).items() if c > 1]
    if dup:
        record("duplicate_holdings", "No duplicate holdings", "fail", "warning", f"ISIN(s) appear more than once: {', '.join(dup)}")
    # 7. return checks
    rep_ret = m.get("period_return")
    if rep_ret is not None and all(k in m for k in ("opening_value", "closing_value")) and rep.period_start and rep.period_end:
        flows = db.execute(select(CashFlow).where(CashFlow.report_id == rep.id)).scalars().all()
        try:
            if flows:
                calc = modified_dietz(float(m["opening_value"]), float(m["closing_value"]),
                                      [(f.flow_date, float(f.amount)) for f in flows], rep.period_start, rep.period_end)
                basis = "Modified Dietz with dated cash flows"
            else:
                net = float(m.get("contributions", D(0)) - m.get("withdrawals", D(0)))
                calc = modified_dietz_midpoint(float(m["opening_value"]), float(m["closing_value"]), net)
                basis = "Modified Dietz, mid-period flow assumption (flow dates unavailable)"
            diff = float(rep_ret) - calc
            ok = abs(diff) <= 0.0025
            record("return_check", "Reported return consistent with valuation change", "pass" if ok else "fail", "warning",
                   f"Reported {float(rep_ret):.2%} vs calculated {calc:.2%} ({basis})" + (
                       "" if ok else ". Differences can arise from TWR vs Modified Dietz, fee treatment or intra-period flows — review."),
                   D(str(round(calc, 8))), rep_ret)
        except (ZeroDivisionError, ValueError) as exc:
            record("return_check", "Reported return consistent with valuation change", "skipped", None, f"Not computable: {exc}")
    monthly = db.execute(select(FinancialMetric).where(FinancialMetric.report_id == rep.id,
                                                       FinancialMetric.metric_code == "monthly_return")).scalars().all()
    if rep_ret is not None and monthly and rep.period_start and rep.period_end:
        inside = sorted((x for x in monthly if rep.period_start <= x.as_of_date <= rep.period_end), key=lambda x: x.as_of_date)
        if inside:
            chained = link(float(x.value) for x in inside)
            ok = abs(chained - float(rep_ret)) <= 0.0005
            record("monthly_vs_period_return", "Monthly returns chain to period return", "pass" if ok else "fail", "warning",
                   f"Chained monthly returns {chained:.2%} vs reported period return {float(rep_ret):.2%}",
                   rep_ret, D(str(round(chained, 8))))
    return checks


def run_package_reconciliation(db: Session, pkg: ReportingPackage) -> dict:
    clear_open_exceptions(db, category="reconciliation", package_id=pkg.id)
    reports = db.execute(select(UploadedReport).where(UploadedReport.package_id == pkg.id,
                                                      UploadedReport.status.in_(["extracted", "committed"]))).scalars().all()
    checks: list[dict] = []
    for rep in reports:
        pending = db.execute(select(ExtractedValue.id).where(ExtractedValue.report_id == rep.id,
                                                             ExtractedValue.status == "pending")).first()
        if pending:
            checks.append({"report_id": rep.id, "filename": rep.filename, "check": "review_complete", "name": "All values reviewed",
                           "status": "fail", "severity": "critical", "message": "Report has unreviewed extracted values"})
            add_exception(db, check_code="review_incomplete", severity="critical", category="reconciliation",
                          message=f"Report '{rep.filename}' still has unreviewed extracted values", package_id=pkg.id, report_id=rep.id)
            continue
        checks.extend(reconcile_report(db, rep, pkg.id))
    summary = {"run_at": dt.datetime.now(dt.timezone.utc).isoformat(), "checks": checks,
               "passed": sum(c["status"] == "pass" for c in checks), "failed": sum(c["status"] == "fail" for c in checks),
               "skipped": sum(c["status"] == "skipped" for c in checks),
               "critical_failures": sum(c["status"] == "fail" and c.get("severity") == "critical" for c in checks)}
    pkg.reconciliation = summary
    return summary
