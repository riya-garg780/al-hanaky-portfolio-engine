"""Deterministic financial calculations checked against independently computed values."""
import datetime as dt
import math

import numpy as np
import pytest

from app.services import attribution, returns, risk

D0, D1 = dt.date(2026, 7, 1), dt.date(2026, 9, 30)


def test_modified_dietz_matches_hand_calculation():
    days = (D1 - D0).days
    flow_date = dt.date(2026, 8, 15)
    w = (D1 - flow_date).days / days
    expected = (1_100_000 - 1_000_000 - 50_000) / (1_000_000 + 50_000 * w)
    assert returns.modified_dietz(1_000_000, 1_100_000, [(flow_date, 50_000)], D0, D1) == pytest.approx(expected, rel=1e-12)
    assert returns.modified_dietz(100, 110, [], D0, D1) == pytest.approx(0.10)


def test_modified_dietz_midpoint():
    assert returns.modified_dietz_midpoint(100, 115, 10) == pytest.approx(5 / 105)


def test_link_and_annualize():
    assert returns.link([0.10, -0.05]) == pytest.approx(1.1 * 0.95 - 1)
    assert returns.annualize(0.21, 730) == pytest.approx(0.10, abs=1e-3)
    assert returns.annualize(0.05, 200) is None, "returns under one year must not be annualized"


def test_xirr_simple_and_with_flows():
    r = returns.xirr([(dt.date(2025, 1, 1), -100.0), (dt.date(2026, 1, 1), 110.0)])
    assert r == pytest.approx(0.10, abs=1e-6)
    flows = [(dt.date(2025, 1, 1), -1000.0), (dt.date(2025, 7, 1), -500.0), (dt.date(2026, 1, 1), 1650.0)]
    r = returns.xirr(flows)
    assert returns.xnpv(r, flows) == pytest.approx(0.0, abs=1e-6)


def test_twr_subperiods():
    # (begin, end incl. flow, net flow at end of subperiod): flow of +50 lands at end of period 1
    r = returns.time_weighted_return([(100, 160, 50), (160, 168, 0)])
    assert r == pytest.approx(1.10 * 1.05 - 1)
    with pytest.raises(ZeroDivisionError):
        returns.time_weighted_return([(0, 10, 0)])


def test_risk_statistics():
    rng = np.random.default_rng(7)
    p = rng.normal(0.006, 0.03, 36)
    b = p * 0.8 + rng.normal(0, 0.01, 36)
    assert risk.volatility(p) == pytest.approx(np.std(p, ddof=1) * math.sqrt(12))
    cov = np.cov(p, b, ddof=1)
    assert risk.beta(p, b) == pytest.approx(cov[0, 1] / cov[1, 1])
    assert risk.tracking_error(p, b) == pytest.approx(np.std(p - b, ddof=1) * math.sqrt(12))
    assert risk.beta(p, p) == pytest.approx(1.0)
    assert risk.tracking_error(p, p) == pytest.approx(0.0)
    assert risk.volatility([0.01, 0.02]) is None, "too few observations must not produce a statistic"


def test_max_drawdown():
    assert risk.max_drawdown([0.10, -0.50, 0.20]) == pytest.approx(-0.50)
    assert risk.max_drawdown([0.10, -0.10, -0.10, 0.50]) == pytest.approx(0.9 * 0.9 - 1)


def test_sharpe():
    r = [0.01, 0.02, -0.005, 0.015, 0.0, 0.01]
    ex = np.array(r) - 0.002
    assert risk.sharpe_ratio(r, 0.002) == pytest.approx(ex.mean() / ex.std(ddof=1) * math.sqrt(12))


def test_concentration():
    c = risk.concentration([0.5, 0.3, 0.2])
    assert c["hhi"] == pytest.approx(0.25 + 0.09 + 0.04)
    assert c["effective_n"] == pytest.approx(1 / 0.38)
    assert c["top1"] == pytest.approx(0.5)


def test_brinson_fachler_sums_to_active_return():
    wp, rp = {"Eq": 0.7, "FI": 0.3}, {"Eq": 0.05, "FI": 0.01}
    wb, rb = {"Eq": 0.6, "FI": 0.4}, {"Eq": 0.04, "FI": 0.015}
    res = attribution.brinson_fachler(wp, rp, wb, rb)
    active = sum(wp[k] * rp[k] for k in wp) - sum(wb[k] * rb[k] for k in wb)
    assert res["allocation"] + res["selection"] + res["interaction"] == pytest.approx(active)


def test_brinson_missing_segment_return_is_reported_not_invented():
    res = attribution.brinson_fachler({"Eq": 0.7, "FI": 0.3}, {"Eq": 0.05}, {"Eq": 0.6, "FI": 0.4}, {"Eq": 0.04, "FI": 0.015})
    assert "FI" in res["unmeasured_segments"]
    fi = next(s for s in res["segments"] if s["segment"] == "FI")
    assert fi["selection"] is None


def test_decomposition_residual_is_explicit():
    d = attribution.decompose_difference(0.02, {"fee_effect": -0.003, "allocation": 0.012, "currency": None})
    assert d["residual"] == pytest.approx(0.011)
    assert "currency" not in d["components"]
