"""Materialize *approved* extracted values into the standardized financial tables.

Only approved values flow into analytics, Excel population and presentations.
Sign convention for standardized amounts: outflow metrics (withdrawals, fees) are stored as positive
amounts representing money leaving the portfolio. The original signed value stays on the ExtractedValue.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..catalog import METRICS
from ..models import CashFlow, ExtractedValue, FinancialMetric, Holding, Security, Transaction, UploadedReport

OUTFLOW_METRICS = {"withdrawals", "management_fees", "other_fees", "total_fees"}


def standardized_amount(metric_code: str | None, value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    v = Decimal(str(value))
    return abs(v) if metric_code in OUTFLOW_METRICS else v


def effective_value(ev: ExtractedValue) -> Decimal | None:
    return Decimal(str(ev.override_value)) if ev.override_value is not None else (
        Decimal(str(ev.std_value)) if ev.std_value is not None else None)


def _upsert_security(db: Session, p: dict) -> Security | None:
    isin = p.get("isin")
    sec = None
    if isin:
        sec = db.execute(select(Security).where(Security.isin == isin)).scalars().first()
    if sec is None and p.get("ticker"):
        sec = db.execute(select(Security).where(Security.ticker == p["ticker"], Security.name == p.get("name"))).scalars().first()
    if sec is None:
        sec = Security(name=p.get("name") or isin or "Unknown", isin=isin, ticker=p.get("ticker"),
                       other_identifier=p.get("identifier"))
        db.add(sec)
    for attr, key in (("asset_class", "asset_class"), ("sector", "sector"), ("geography", "geography"), ("currency", "currency")):
        if p.get(key) and not getattr(sec, attr):
            setattr(sec, attr, p.get(key))
    db.flush()
    return sec


def _dec(x) -> Decimal | None:
    if x in (None, "", "None"):
        return None
    try:
        return Decimal(str(x))
    except Exception:
        return None


def materialize_report(db: Session, rep: UploadedReport) -> dict:
    """Rebuild standardized rows for a report from its approved extracted values. Idempotent."""
    if rep.portfolio_id is None:
        raise ValueError(f"Report #{rep.id} is not assigned to a portfolio")
    as_of = rep.report_date or rep.period_end
    if as_of is None:
        raise ValueError(f"Report #{rep.id} has no report date")
    for model in (Holding, FinancialMetric, Transaction, CashFlow):
        db.execute(delete(model).where(model.report_id == rep.id))
    evs = db.execute(select(ExtractedValue).where(ExtractedValue.report_id == rep.id,
                                                  ExtractedValue.status == "approved")).scalars().all()
    counts = {"metrics": 0, "holdings": 0, "transactions": 0, "allocations": 0, "returns": 0}
    methodology = (rep.manager.profile or {}).get("return_methodology") if rep.manager else None
    for ev in evs:
        val = effective_value(ev)
        if ev.kind in ("metric", "allocation", "return_series"):
            if not ev.metric_code or val is None:
                continue
            unit = METRICS.get(ev.metric_code, {}).get("unit", ev.unit or "amount")
            db.add(FinancialMetric(portfolio_id=rep.portfolio_id, report_id=rep.id, extracted_value_id=ev.id,
                                   metric_code=ev.metric_code, dimension=ev.dimension,
                                   period_start=rep.period_start if ev.kind == "metric" else None,
                                   as_of_date=ev.as_of_date or as_of, value=standardized_amount(ev.metric_code, val),
                                   unit=unit, currency=None if unit == "percent" else (ev.currency or rep.currency),
                                   methodology=methodology if unit == "percent" else None, source_label=ev.raw_label))
            counts["metrics" if ev.kind == "metric" else "allocations" if ev.kind == "allocation" else "returns"] += 1
        elif ev.kind == "holding":
            p = dict(ev.payload or {})
            if ev.override_value is not None:
                p["market_value"] = str(ev.override_value)
            sec = _upsert_security(db, p)
            db.add(Holding(portfolio_id=rep.portfolio_id, report_id=rep.id, extracted_value_id=ev.id, security_id=sec.id if sec else None,
                           as_of_date=as_of, name=p.get("name") or "Unknown", isin=p.get("isin"), ticker=p.get("ticker"),
                           asset_class=p.get("asset_class") or "Other", sector=p.get("sector"), geography=p.get("geography"),
                           currency=p.get("currency") or rep.currency, quantity=_dec(p.get("quantity")), price=_dec(p.get("price")),
                           market_value=_dec(p.get("market_value")), cost_basis=_dec(p.get("cost_basis")),
                           unrealized_gain=_dec(p.get("unrealized_gain")), realized_gain=_dec(p.get("realized_gain")),
                           income=_dec(p.get("income")), period_return=_dec(p.get("period_return")), weight=_dec(p.get("weight"))))
            counts["holdings"] += 1
        elif ev.kind == "transaction":
            p = ev.payload or {}
            d = dt.date.fromisoformat(p["date"]) if p.get("date") else (ev.as_of_date or as_of)
            if val is None:
                continue
            db.add(Transaction(portfolio_id=rep.portfolio_id, report_id=rep.id, extracted_value_id=ev.id, trade_date=d,
                               txn_type=p.get("type", "other"), description=p.get("description"), quantity=_dec(p.get("quantity")),
                               amount=val, currency=ev.currency or rep.currency))
            if p.get("type") in ("contribution", "withdrawal"):
                amt = abs(val) if p["type"] == "contribution" else -abs(val)
                db.add(CashFlow(portfolio_id=rep.portfolio_id, report_id=rep.id, flow_date=d, flow_type=p["type"], amount=amt,
                                currency=ev.currency or rep.currency or "USD", source=f"transaction EV#{ev.id}"))
            counts["transactions"] += 1
    db.flush()
    return counts
