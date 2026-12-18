"""Risk statistics from periodic return series. Each function reports None when data are insufficient."""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np

MIN_OBS = 3          # absolute minimum to compute anything
RELIABLE_OBS = 12    # below this, statistics are flagged as low reliability


def _arr(x: Sequence[float]) -> np.ndarray:
    return np.asarray([float(v) for v in x], dtype=float)


def volatility(returns: Sequence[float], periods_per_year: int = 12) -> float | None:
    r = _arr(returns)
    if len(r) < MIN_OBS:
        return None
    return float(np.std(r, ddof=1) * math.sqrt(periods_per_year))


def max_drawdown(returns: Sequence[float]) -> float | None:
    r = _arr(returns)
    if len(r) < 2:
        return None
    wealth = np.concatenate([[1.0], np.cumprod(1 + r)])
    peaks = np.maximum.accumulate(wealth)
    return float(np.min(wealth / peaks - 1))


def sharpe_ratio(returns: Sequence[float], rf_per_period: Sequence[float] | float = 0.0, periods_per_year: int = 12) -> float | None:
    r = _arr(returns)
    if len(r) < MIN_OBS:
        return None
    rf = _arr(rf_per_period) if not isinstance(rf_per_period, (int, float)) else np.full(len(r), float(rf_per_period))
    if len(rf) != len(r):
        return None
    ex = r - rf
    sd = np.std(ex, ddof=1)
    if sd == 0:
        return None
    return float(np.mean(ex) / sd * math.sqrt(periods_per_year))


def beta(port: Sequence[float], bench: Sequence[float]) -> float | None:
    p, b = _arr(port), _arr(bench)
    if len(p) != len(b) or len(p) < MIN_OBS:
        return None
    vb = np.var(b, ddof=1)
    if vb == 0:
        return None
    return float(np.cov(p, b, ddof=1)[0, 1] / vb)


def tracking_error(port: Sequence[float], bench: Sequence[float], periods_per_year: int = 12) -> float | None:
    p, b = _arr(port), _arr(bench)
    if len(p) != len(b) or len(p) < MIN_OBS:
        return None
    return float(np.std(p - b, ddof=1) * math.sqrt(periods_per_year))


def information_ratio(port: Sequence[float], bench: Sequence[float], periods_per_year: int = 12) -> float | None:
    te = tracking_error(port, bench, periods_per_year)
    if not te:
        return None
    p, b = _arr(port), _arr(bench)
    return float(np.mean(p - b) * periods_per_year / te)


def reliability(n: int) -> str:
    return "insufficient" if n < MIN_OBS else "low" if n < RELIABLE_OBS else "adequate"


def concentration(weights: Sequence[float]) -> dict:
    w = sorted((float(x) for x in weights if x is not None), reverse=True)
    if not w:
        return {"hhi": None, "top1": None, "top5": None, "top10": None, "effective_n": None}
    tot = sum(w)
    w = [x / tot for x in w] if tot else w
    hhi = sum(x * x for x in w)
    return {"hhi": hhi, "top1": w[0], "top5": sum(w[:5]), "top10": sum(w[:10]), "effective_n": (1 / hhi) if hhi else None}
