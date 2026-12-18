"""Deterministic return calculations. Pure functions, unit-tested.

Conventions
- Returns are decimal fractions (0.0125 = 1.25%).
- Modified Dietz weights each flow by the fraction of the period it was invested. When flow dates are
  unknown the caller must say so; a mid-period assumption is then applied and reported.
- Periods shorter than one year are NOT annualized (GIPS convention); `annualize` returns None.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Iterable, Sequence

Flow = tuple[dt.date, float]  # positive = contribution into the portfolio, negative = withdrawal


def modified_dietz(begin_value: float, end_value: float, flows: Sequence[Flow], start: dt.date, end: dt.date) -> float:
    days = (end - start).days
    if days <= 0:
        raise ValueError("end must be after start")
    net = sum(a for _, a in flows)
    weighted = sum(a * max(0, min(days, (end - d).days)) / days for d, a in flows)
    denom = begin_value + weighted
    if denom == 0:
        raise ZeroDivisionError("Average capital is zero; return undefined")
    return (end_value - begin_value - net) / denom


def modified_dietz_midpoint(begin_value: float, end_value: float, net_flow: float) -> float:
    denom = begin_value + net_flow / 2
    if denom == 0:
        raise ZeroDivisionError("Average capital is zero; return undefined")
    return (end_value - begin_value - net_flow) / denom


def link(returns: Iterable[float]) -> float:
    acc = 1.0
    for r in returns:
        acc *= 1 + r
    return acc - 1


def annualize(cumulative: float, days: int) -> float | None:
    if days < 365:
        return None
    return (1 + cumulative) ** (365.25 / days) - 1


def annualize_periodic(returns: Sequence[float], periods_per_year: int) -> float | None:
    if len(returns) < periods_per_year:
        return None
    return (1 + link(returns)) ** (periods_per_year / len(returns)) - 1


def xnpv(rate: float, cashflows: Sequence[Flow]) -> float:
    t0 = cashflows[0][0]
    return sum(a / (1 + rate) ** ((d - t0).days / 365.0) for d, a in cashflows)


def xirr(cashflows: Sequence[Flow], tol: float = 1e-10, max_iter: int = 200) -> float:
    """Annualized internal rate of return for dated cash flows (investor perspective)."""
    cfs = sorted(cashflows)
    if not (any(a > 0 for _, a in cfs) and any(a < 0 for _, a in cfs)):
        raise ValueError("IRR requires both positive and negative cash flows")
    lo, hi = -0.9999, 10.0
    f_lo, f_hi = xnpv(lo, cfs), xnpv(hi, cfs)
    while f_lo * f_hi > 0 and hi < 1e6:
        hi *= 4
        f_hi = xnpv(hi, cfs)
    if f_lo * f_hi > 0:
        raise ValueError("IRR not bracketed")
    for _ in range(max_iter):
        mid = (lo + hi) / 2
        f_mid = xnpv(mid, cfs)
        if abs(f_mid) < tol or (hi - lo) / 2 < tol:
            return mid
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def money_weighted_return(begin_value: float, end_value: float, flows: Sequence[Flow], start: dt.date, end: dt.date) -> dict:
    """Period IRR (de-annualized for the period) and annualized IRR."""
    cfs: list[Flow] = [(start, -begin_value)] + [(d, -a) for d, a in flows] + [(end, end_value)]
    annual = xirr(cfs)
    days = (end - start).days
    period = (1 + annual) ** (days / 365.0) - 1
    return {"period": period, "annualized": annual if days >= 365 else None}


def time_weighted_return(subperiods: Sequence[tuple[float, float, float]]) -> float:
    """Chain-link sub-period returns. Each tuple = (begin_value, end_value, net_flow_at_end_of_subperiod)."""
    rs = []
    for b, e, f in subperiods:
        if b == 0:
            raise ZeroDivisionError("Sub-period begins at zero value")
        rs.append((e - f) / b - 1)
    return link(rs)
