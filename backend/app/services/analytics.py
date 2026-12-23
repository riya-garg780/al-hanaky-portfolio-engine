"""Portfolio analytics & comparison. All figures come from approved (committed) data; calculations are
deterministic. Every output carries its basis/methodology and data limitations."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    CashFlow,
    FinancialMetric,
    Holding,
    InvestmentManager,
    Portfolio,
    UploadedReport,
)
from . import risk
from .attribution import decompose_difference
from .fx import FxRateMissing, get_rate
from .returns import annualize_periodic, link, modified_dietz, modified_dietz_midpoint, money_weighted_return

F = float


class AnalyticsError(Exception):
    pass


def _f(x) -> float | None:
    return None if x is None else float(x)


def committed_reports(db: Session, portfolio_id: int, as_of: dt.date | None = None) -> list[UploadedReport]:
    q = select(UploadedReport).where(UploadedReport.portfolio_id == portfolio_id, UploadedReport.status == "committed")
    if as_of:
        q = q.where(UploadedReport.report_date <= as_of)
    return db.execute(q.order_by(UploadedReport.report_date.desc(), UploadedReport.id.desc())).scalars().all()


def monthly_series(db: Session, portfolio_id: int, code: str = "monthly_return", up_to: dt.date | None = None) -> list[tuple[dt.date, float, int]]:
    """Monthly returns from committed reports; when months overlap the most recent report wins."""
    reps = committed_reports(db, portfolio_id, up_to)
    seen: dict[dt.date, tuple[float, int]] = {}
    for r in reps:  # newest first
        for fm in db.execute(select(FinancialMetric).where(FinancialMetric.report_id == r.id, FinancialMetric.metric_code == code)).scalars():
            if fm.as_of_date not in seen and (up_to is None or fm.as_of_date <= up_to):
                seen[fm.as_of_date] = (float(fm.value), r.id)
    return sorted((d, v, rid) for d, (v, rid) in seen.items())


def snapshot(db: Session, portfolio_id: int, as_of: dt.date | None, base_ccy: str | None = None, rf_series: dict | None = None,
             report_id: int | None = None) -> dict:
    """Figures for one portfolio from its latest committed report on/before as_of, or from a specific committed report."""
    port = db.get(Portfolio, portfolio_id)
    if not port:
        raise AnalyticsError("Portfolio not found")
    if report_id is not None:
        rep = db.get(UploadedReport, report_id)
        if rep is None or rep.portfolio_id != portfolio_id or rep.status != "committed":
            raise AnalyticsError(f"Report #{report_id} has no usable figures yet")
    else:
        reps = committed_reports(db, portfolio_id, as_of)
        if not reps:
            raise AnalyticsError(f"No approved (committed) report for portfolio '{port.name}'" + (f" on or before {as_of}" if as_of else ""))
        rep = reps[0]
    mgr = db.get(InvestmentManager, port.manager_id) if port.manager_id else None
    local = rep.currency or port.base_currency
    base = base_ccy or local
    limitations: list[str] = []
    fx_info = None
    fx_return = None
    if local != base:
        try:
            rate_end, fx_info = get_rate(db, local, base, rep.report_date)
        except FxRateMissing as exc:
            raise AnalyticsError(f"{port.name}: {exc}. Import an approved FX rate to compare in {base}.") from exc
        try:
            if rep.period_start:
                rate_start, _ = get_rate(db, local, base, rep.period_start - dt.timedelta(days=1))
                fx_return = float(rate_end / rate_start - 1)
        except FxRateMissing:
            limitations.append(f"FX rate {local}->{base} at period start unavailable: currency effect not measured")
    else:
        rate_end = Decimal(1)
    m = {fm.metric_code: Decimal(str(fm.value)) for fm in db.execute(
        select(FinancialMetric).where(FinancialMetric.report_id == rep.id, FinancialMetric.dimension.is_(None))).scalars()
        if fm.metric_code not in ("monthly_return", "monthly_benchmark_return")}

    def conv(x):
        return None if x is None else float(Decimal(str(x)) * rate_end)

    holdings = db.execute(select(Holding).where(Holding.report_id == rep.id)).scalars().all()
    closing = m.get("closing_value")
    total = conv(closing) if closing is not None else (conv(sum(Decimal(str(h.market_value or 0)) for h in holdings)) if holdings else None)
    if closing is None:
        limitations.append("Closing value not reported; total derived from holdings")
    opening = m.get("opening_value")
    contrib, withd = m.get("contributions", Decimal(0)), m.get("withdrawals", Decimal(0))
    net_flow = contrib - withd
    income = m.get("investment_income")
    if income is None and ("dividend_income" in m or "interest_income" in m):
        income = m.get("dividend_income", Decimal(0)) + m.get("interest_income", Decimal(0))
    fees = m.get("total_fees", (m.get("management_fees", Decimal(0)) + m.get("other_fees", Decimal(0))) if ("management_fees" in m or "other_fees" in m) else None)
    cap_app = m.get("change_in_value")
    if cap_app is None and "realized_gain" in m:
        limitations.append("Capital appreciation not reported as a single figure")
    perf: dict = {"currency_local": local, "currency_base": base, "fx_rate_to_base": float(rate_end), "fx": fx_info,
                  "period_start": rep.period_start.isoformat() if rep.period_start else None,
                  "period_end": rep.report_date.isoformat() if rep.report_date else None,
                  "total_value": total, "total_value_local": _f(closing), "opening_value": conv(opening),
                  "net_flows": conv(net_flow), "investment_income": conv(income), "capital_appreciation": conv(cap_app),
                  "fees": conv(fees), "dividend_income": conv(m.get("dividend_income")), "interest_income": conv(m.get("interest_income")),
                  "realized_gain": conv(m.get("realized_gain"))}
    perf["absolute_return"] = conv(closing - opening - net_flow) if closing is not None and opening is not None else None
    perf["twr_reported"] = _f(m.get("period_return"))
    perf["gross_return_reported"] = _f(m.get("gross_return"))
    perf["return_methodology_reported"] = (mgr.profile or {}).get("return_methodology") if mgr else None
    # Modified Dietz & MWR
    flows = db.execute(select(CashFlow).where(CashFlow.report_id == rep.id)).scalars().all()
    if opening is not None and closing is not None and rep.period_start and rep.report_date:
        try:
            if flows:
                perf["modified_dietz"] = modified_dietz(F(opening), F(closing), [(f.flow_date, F(f.amount)) for f in flows],
                                                        rep.period_start - dt.timedelta(days=1), rep.report_date)
                perf["flow_dating"] = "dated transactions"
                mwr = money_weighted_return(F(opening), F(closing), [(f.flow_date, F(f.amount)) for f in flows],
                                            rep.period_start - dt.timedelta(days=1), rep.report_date)
            else:
                perf["modified_dietz"] = modified_dietz_midpoint(F(opening), F(closing), F(net_flow))
                perf["flow_dating"] = "mid-period assumption (flow dates not available)"
                mid = rep.period_start + (rep.report_date - rep.period_start) / 2
                fl = [(mid, F(net_flow))] if net_flow else []
                mwr = money_weighted_return(F(opening), F(closing), fl, rep.period_start - dt.timedelta(days=1), rep.report_date) if fl else \
                    {"period": F(closing) / F(opening) - 1, "annualized": None}
            perf["mwr_period"] = mwr["period"]
            perf["mwr_annualized"] = mwr["annualized"]
        except (ValueError, ZeroDivisionError) as exc:
            limitations.append(f"Money-weighted return not computable: {exc}")
    series = monthly_series(db, portfolio_id, up_to=rep.report_date)
    bench_series = monthly_series(db, portfolio_id, "monthly_benchmark_return", up_to=rep.report_date)
    rets = [v for _, v, _ in series]
    if series and rep.period_start:
        inside = [v for d, v, _ in series if rep.period_start <= d <= rep.report_date]
        perf["twr_from_monthly"] = link(inside) if inside else None
    perf["cumulative_return"] = link(rets) if rets else None
    perf["cumulative_from"] = series[0][0].isoformat() if series else None
    perf["annualized_return"] = annualize_periodic(rets[-12:], 12) if len(rets) >= 12 else None
    if fx_return is not None:
        perf["fx_return"] = fx_return
        if perf.get("twr_reported") is not None:
            perf["twr_base_ccy"] = (1 + perf["twr_reported"]) * (1 + fx_return) - 1
    avg_cap = (F(opening) + F(net_flow) / 2) if opening is not None else None
    perf["fee_drag"] = (F(fees) / avg_cap) if fees is not None and avg_cap else None
    perf["income_yield"] = (F(income) / avg_cap) if income is not None and avg_cap else None
    if perf.get("twr_reported") is None:
        limitations.append("Manager did not report a period return; calculated returns are used")
    # allocation & exposures (from holdings; fallback to reported allocation)
    def weights(attr):
        agg = defaultdict(float)
        tot = sum(F(h.market_value) for h in holdings if h.market_value is not None)
        for h in holdings:
            if h.market_value is not None and tot:
                agg[getattr(h, attr) or "Unclassified"] += F(h.market_value) / tot
        return dict(sorted(agg.items(), key=lambda kv: -kv[1]))
    if holdings:
        allocation = weights("asset_class")
        alloc_basis = "approved holdings"
    else:
        av = {fm.dimension: F(fm.value) for fm in db.execute(select(FinancialMetric).where(
            FinancialMetric.report_id == rep.id, FinancialMetric.metric_code == "allocation_value")).scalars()}
        tot = sum(av.values())
        allocation = {k: v / tot for k, v in av.items()} if tot else {}
        alloc_basis = "reported allocation table"
        limitations.append("No holdings available: exposures limited to reported asset allocation")
    hl = [{"name": h.name, "isin": h.isin, "ticker": h.ticker, "asset_class": h.asset_class, "sector": h.sector,
           "geography": h.geography, "currency": h.currency, "market_value": conv(h.market_value),
           "weight": (F(h.market_value) / sum(F(x.market_value) for x in holdings if x.market_value is not None)) if h.market_value is not None else None,
           "unrealized_gain": conv(h.unrealized_gain), "period_return": _f(h.period_return), "holding_id": h.id}
          for h in holdings]
    hl.sort(key=lambda x: -(x["market_value"] or 0))
    conc = risk.concentration([h["weight"] for h in hl if h["weight"] is not None])
    have_contrib = any(h["period_return"] is not None for h in hl)
    if have_contrib:
        for h in hl:
            h["contribution"] = (h["weight"] or 0) * (h["period_return"] or 0) if h["period_return"] is not None else None
        ranked = sorted([h for h in hl if h.get("contribution") is not None], key=lambda h: -h["contribution"])
        contrib_basis = "weight x security period return (reported)"
    else:
        ranked = sorted([h for h in hl if h["unrealized_gain"] is not None], key=lambda h: -h["unrealized_gain"])
        contrib_basis = "unrealized gain since cost (security period returns not reported — not a period contribution)"
    # risk
    rf = [rf_series.get(d) for d, _, _ in series] if rf_series else None
    rf_used = rf if rf and all(x is not None for x in rf) else 0.0
    aligned = {d: v for d, v, _ in bench_series}
    pb = [(v, aligned[d]) for d, v, _ in series if d in aligned]
    risk_block = {
        "observations": len(rets), "reliability": risk.reliability(len(rets)),
        "series_range": [series[0][0].isoformat(), series[-1][0].isoformat()] if series else None,
        "volatility": risk.volatility(rets), "max_drawdown": risk.max_drawdown(rets),
        "sharpe_ratio": risk.sharpe_ratio(rets, rf_used), "risk_free_basis": "cash benchmark series" if rf_used != 0.0 else
        "0% (no approved cash benchmark series for the full window — assumption)",
        "beta_vs_reported_benchmark": risk.beta([a for a, _ in pb], [b for _, b in pb]) if pb else None,
        "tracking_error_vs_reported_benchmark": risk.tracking_error([a for a, _ in pb], [b for _, b in pb]) if pb else None,
        "information_ratio_vs_reported_benchmark": risk.information_ratio([a for a, _ in pb], [b for _, b in pb]) if pb else None,
    }
    if len(rets) < risk.RELIABLE_OBS:
        limitations.append(f"Only {len(rets)} monthly observations: risk statistics have {risk.reliability(len(rets))} reliability")
    return {
        "portfolio": {"id": port.id, "name": port.name, "manager": mgr.name if mgr else None, "account": port.account_number,
                      "strategy": port.strategy, "base_currency": port.base_currency},
        "source": {"report_id": rep.id, "filename": rep.filename, "report_date": rep.report_date.isoformat() if rep.report_date else None,
                   "is_synthetic": rep.is_synthetic},
        "performance": perf, "allocation": allocation, "allocation_basis": alloc_basis,
        "exposure": {"geography": weights("geography") if holdings else {}, "sector": weights("sector") if holdings else {},
                     "currency": weights("currency") if holdings else {}},
        "concentration": {**conc, "largest_position": hl[0]["name"] if hl else None, "holding_count": len(hl)},
        "holdings": hl, "top_holdings": hl[:10], "bottom_holdings": hl[-5:][::-1] if len(hl) > 5 else [],
        "contributors": ranked[:5], "detractors": ranked[::-1][:5] if ranked else [], "contribution_basis": contrib_basis,
        "risk": risk_block, "monthly_returns": [{"date": d.isoformat(), "return": v} for d, v, _ in series],
        "reported_benchmark_monthly": [{"date": d.isoformat(), "return": v} for d, v, _ in bench_series],
        "limitations": limitations,
    }


RETURN_BASIS = {"reported": ("twr_reported", "Manager-reported period return (TWR as reported)"),
                "calculated_mwr": ("mwr_period", "Money-weighted return (IRR) for the period, calculated"),
                "modified_dietz": ("modified_dietz", "Modified Dietz return, calculated")}


def _fmt_pct(x):
    return "n/a" if x is None else f"{x * 100:.2f}%"


def compare(db: Session, portfolio_ids: list[int], as_of: dt.date | None, base_ccy: str, methodology: str = "reported",
            class_proxy_returns: dict[str, float] | None = None, rf_series: dict | None = None,
            report_ids: list[int] | None = None, labels: list[str] | None = None) -> dict:
    """Compare 2-3 portfolios (latest committed report each) or, with report_ids, 2-3 specific committed reports."""
    if report_ids is not None:
        if not 2 <= len(report_ids) <= 3:
            raise AnalyticsError("Select two or three reports")
        reps = [db.get(UploadedReport, rid) for rid in report_ids]
        if any(r is None or r.portfolio_id is None for r in reps):
            raise AnalyticsError("Every selected report must have readable figures")
        portfolio_ids = [r.portfolio_id for r in reps]
    if not 2 <= len(portfolio_ids) <= 3:
        raise AnalyticsError("Select two or three portfolios")
    if methodology not in RETURN_BASIS:
        raise AnalyticsError(f"Unknown methodology '{methodology}'")
    if report_ids is not None:
        snaps = [snapshot(db, pid, None, base_ccy, rf_series, report_id=rid) for pid, rid in zip(portfolio_ids, report_ids)]
    else:
        snaps = [snapshot(db, pid, as_of, base_ccy, rf_series) for pid in portfolio_ids]
    if labels:
        for s_, lab in zip(snaps, labels):
            s_["portfolio"]["name"] = lab
    key, basis_label = RETURN_BASIS[methodology]
    names = [s["portfolio"]["name"] for s in snaps]
    warnings: list[str] = []
    meths = {s["portfolio"]["name"]: s["performance"].get("return_methodology_reported") for s in snaps}
    if methodology == "reported" and len(set(meths.values())) > 1:
        warnings.append("Reported return methodologies differ between managers: " +
                        "; ".join(f"{k}: {v}" for k, v in meths.items()) + ". Reported returns are not directly comparable; "
                        "consider the calculated Modified Dietz / MWR basis.")
    periods = {(s["performance"]["period_start"], s["performance"]["period_end"]) for s in snaps}
    if len(periods) > 1:
        warnings.append(f"Reporting periods differ between portfolios: {sorted(periods)}")
    for s in snaps:
        if s["source"]["is_synthetic"]:
            warnings.append(f"{s['portfolio']['name']}: source report is SYNTHETIC test data")
            break

    def row(metric, label, values, fmt="pct", explanation_fn=None, higher_is="better"):
        diffs = [None if (values[0] is None or v is None) else v - values[0] for v in values[1:]]
        expl = explanation_fn(values, diffs) if explanation_fn else _default_expl(label, names, values, diffs, fmt, higher_is)
        return {"metric": metric, "label": label, "format": fmt, "values": values, "differences_vs_first": diffs, "explanation": expl}

    P = lambda k: [s["performance"].get(k) for s in snaps]  # noqa: E731
    rows = [
        row("total_value", f"Total portfolio value ({base_ccy})", P("total_value"), "amount"),
        row("absolute_return", f"Absolute return ({base_ccy})", P("absolute_return"), "amount"),
        row("return_primary", f"Period return — {basis_label}", P(key)),
        row("twr_reported", "Time-weighted return (reported)", P("twr_reported")),
        row("twr_from_monthly", "TWR chained from reported monthly returns", P("twr_from_monthly")),
        row("mwr_period", "Money-weighted return (period IRR)", P("mwr_period")),
        row("modified_dietz", "Modified Dietz return", P("modified_dietz")),
        row("annualized_return", "Annualized return (trailing 12 months)", P("annualized_return")),
        row("cumulative_return", "Cumulative return (full monthly history)", P("cumulative_return")),
        row("investment_income", f"Investment income ({base_ccy})", P("investment_income"), "amount"),
        row("income_yield", "Income yield on average capital", P("income_yield")),
        row("capital_appreciation", f"Capital appreciation ({base_ccy})", P("capital_appreciation"), "amount"),
        row("fees", f"Fees ({base_ccy})", P("fees"), "amount", higher_is="worse"),
        row("fee_drag", "Fee drag on average capital", P("fee_drag"), higher_is="worse"),
        row("gross_return_reported", "Gross return (reported, where available)", P("gross_return_reported")),
    ]
    classes = ["Equities", "Fixed Income", "Cash", "Real Estate", "Private Equity", "Alternatives", "Commodities", "Other"]
    alloc_rows = [row(f"alloc_{c}", f"Allocation: {c}", [s["allocation"].get(c, 0.0) for s in snaps]) for c in classes
                  if any(s["allocation"].get(c) for s in snaps)]
    conc_rows = [row("top1", "Largest position weight", [s["concentration"]["top1"] for s in snaps], higher_is="worse"),
                 row("top10", "Top-10 holdings weight", [s["concentration"]["top10"] for s in snaps], higher_is="worse"),
                 row("hhi", "Herfindahl index (concentration)", [s["concentration"]["hhi"] for s in snaps], "ratio", higher_is="worse"),
                 row("effective_n", "Effective number of positions", [s["concentration"]["effective_n"] for s in snaps], "ratio"),
                 row("holding_count", "Number of holdings", [s["concentration"]["holding_count"] for s in snaps], "count")]
    R = lambda k: [s["risk"].get(k) for s in snaps]  # noqa: E731
    risk_rows = [row("volatility", "Volatility (annualized, monthly data)", R("volatility"), higher_is="worse"),
                 row("max_drawdown", "Maximum drawdown", R("max_drawdown")),
                 row("sharpe_ratio", "Sharpe ratio", R("sharpe_ratio"), "ratio"),
                 row("beta", "Beta vs manager-reported benchmark", R("beta_vs_reported_benchmark"), "ratio"),
                 row("tracking_error", "Tracking error vs reported benchmark", R("tracking_error_vs_reported_benchmark")),
                 row("information_ratio", "Information ratio vs reported benchmark", R("information_ratio_vs_reported_benchmark"), "ratio")]
    # holdings overlap
    isin_sets = [{h["isin"] for h in s["holdings"] if h["isin"]} for s in snaps]
    common = set.intersection(*isin_sets) if isin_sets else set()
    by_isin = {h["isin"]: h["name"] for s in snaps for h in s["holdings"] if h["isin"]}
    overlap = {"common": [{"isin": i, "name": by_isin[i], "weights": [next((h["weight"] for h in s["holdings"] if h["isin"] == i), None) for s in snaps]}
                          for i in sorted(common)],
               "unique": {names[k]: [{"isin": i, "name": by_isin[i]} for i in sorted(isin_sets[k] - set().union(*(isin_sets[:k] + isin_sets[k + 1:])))]
                          for k in range(len(snaps))}}
    drivers = [_drivers(snaps[0], s, key, class_proxy_returns) for s in snaps[1:]]
    return {"as_of": as_of.isoformat() if as_of else None, "base_currency": base_ccy, "methodology": methodology,
            "methodology_label": basis_label, "portfolios": names, "snapshots": snaps,
            "table": {"performance": rows, "allocation": alloc_rows, "concentration": conc_rows, "risk": risk_rows},
            "overlap": overlap, "drivers": drivers, "warnings": warnings,
            "limitations": sorted({f"{s['portfolio']['name']}: {l}" for s in snaps for l in s["limitations"]})}


def _default_expl(label, names, values, diffs, fmt, higher_is) -> str:
    if all(v is None for v in values):
        return "Not available for any portfolio (not reported and not calculable)."
    missing = [n for n, v in zip(names, values) if v is None]
    parts = []
    for n, d in zip(names[1:], diffs):
        if d is None:
            continue
        if fmt == "pct":
            parts.append(f"{n} is {abs(d) * 100:.2f} pp {'higher' if d > 0 else 'lower'} than {names[0]}")
        elif fmt == "amount":
            parts.append(f"{n} is {abs(d):,.0f} {'higher' if d > 0 else 'lower'} than {names[0]}")
        else:
            parts.append(f"{n} is {abs(d):.2f} {'higher' if d > 0 else 'lower'} than {names[0]}")
    s = "; ".join(parts) if parts else "No comparable values."
    if missing:
        s += f" Not available for: {', '.join(missing)}."
    return s


def _drivers(a: dict, b: dict, key: str, proxies: dict[str, float] | None) -> dict:
    ra, rb = a["performance"].get(key), b["performance"].get(key)
    out = {"portfolio_a": a["portfolio"]["name"], "portfolio_b": b["portfolio"]["name"], "basis": key}
    if ra is None or rb is None:
        out["note"] = "Primary return unavailable for one portfolio — drivers not decomposed."
        return out
    total = rb - ra
    comps: dict[str, float | None] = {}
    notes = []
    if proxies:
        wa, wb_ = a["allocation"], b["allocation"]
        measured = [c for c in set(wa) | set(wb_) if c in proxies]
        ref_a = sum(wa.get(c, 0) * proxies[c] for c in measured)
        comps["asset_allocation_effect"] = sum((wb_.get(c, 0) - wa.get(c, 0)) * (proxies[c] - ref_a) for c in measured)
        notes.append("Asset allocation effect estimated with approved benchmark returns as asset-class proxies for: "
                     + ", ".join(f"{c} ({proxies[c]:.2%})" for c in sorted(measured)))
        unmeasured = sorted((set(wa) | set(wb_)) - set(proxies))
        if unmeasured:
            notes.append("No proxy return for " + ", ".join(unmeasured) + " — their allocation effect is inside the residual")
    else:
        comps["asset_allocation_effect"] = None
        notes.append("No approved benchmark proxies: allocation effect not measured")
    fa, fb = a["performance"].get("fee_drag"), b["performance"].get("fee_drag")
    if fa is not None and fb is not None and key != "gross_return_reported":
        comps["fee_effect"] = -(fb - fa)
        notes.append("Fee effect = difference in fees / average capital (returns are net of fees where reported net)")
    xa, xb = a["performance"].get("fx_return"), b["performance"].get("fx_return")
    if xa is not None or xb is not None:
        comps["currency_effect"] = (xb or 0) - (xa or 0)
    ta, tb = a["performance"].get("twr_reported"), b["performance"].get("twr_reported")
    ma, mb = a["performance"].get("mwr_period"), b["performance"].get("mwr_period")
    if key == "mwr_period" and None not in (ta, tb, ma, mb):
        comps["cash_flow_timing_effect"] = (mb - tb) - (ma - ta)
        notes.append("Cash-flow timing effect = difference in (MWR − TWR) between portfolios")
    dec = decompose_difference(total, comps)
    out.update(dec)
    out["notes"] = notes
    out["caveat"] = ("Effects are arithmetic decompositions of measured data, not causal claims. The residual combines "
                     "security selection, unmeasured asset classes, methodology differences and other factors.")
    return out
