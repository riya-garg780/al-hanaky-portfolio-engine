"""Benchmark engine: validation of invalid data, no fabrication, composites, provider integration contract."""
import datetime as dt
from decimal import Decimal

import pytest

from app.models import Benchmark, BenchmarkDataset, BenchmarkObservation, DataProvider
from app.services import benchmarks as B
from app.services.normalize import month_end


def months(n, start=dt.date(2024, 1, 31)):
    out, d = [], start
    for _ in range(n):
        out.append(d)
        d = month_end(d + dt.timedelta(days=5))
    return out


def test_validate_series_detects_invalid_data():
    d = months(4)
    v = B.validate_series([(d[0], Decimal(100), None), (d[0], Decimal(101), None), (d[1], Decimal(-5), None)])
    assert "Duplicate observation dates" in v["errors"] and "Non-positive index levels" in v["errors"]
    v = B.validate_series([(d[0], Decimal(100), None), (d[3], Decimal(150), None)])
    assert not v["errors"] and any("Gap" in w for w in v["warnings"]) and any("Extreme" in w for w in v["warnings"])
    assert B.validate_series([(d[0], None, None)])["errors"]


def test_import_rejects_bad_files(db):
    with pytest.raises(B.BenchmarkError):
        B.import_csv(db, b"when,what\n2024-01-31,1\n", "t", "SYNTHETIC", None)
    with pytest.raises(B.BenchmarkError):
        B.import_csv(db, b"date,benchmark_code,level\n2024-01-31,NOT_A_REAL_CODE,100\n", "t", "SYNTHETIC", None)
    with pytest.raises(B.BenchmarkError):
        B.import_csv(db, b"date,benchmark_code,level\nxx,SP500,\n", "t", "SYNTHETIC", None)
    db.rollback()


def test_invalid_dataset_is_rejected_and_not_usable(db):
    csv = b"# SYNTHETIC\ndate,benchmark_code,level\n2024-01-31,MSCI_EM,100\n2024-01-31,MSCI_EM,101\n2024-02-29,MSCI_EM,0\n"
    ds = B.import_csv(db, csv, "t", "SYNTHETIC invalid", None)[0]
    assert ds.status == "rejected" and ds.validation["errors"]
    assert db.query(BenchmarkObservation).filter_by(dataset_id=ds.id).count() == 0
    db.rollback()


def test_no_data_means_no_numbers(db):
    bm = Benchmark(code="SYN_EMPTY", name="Synthetic empty", family="Test", asset_class="Equities", region="Global", currency="USD",
                   return_type="total_return", provider="none", is_composite=False)
    db.add(bm)
    db.flush()
    with pytest.raises(B.BenchmarkError):
        B.monthly_returns(db, bm)
    db.rollback()


def _approved_series(db, code, rets, synthetic=True):
    bm = Benchmark(code=code, name=code, family="Test", asset_class="Equities", region="Global", currency="USD",
                   return_type="total_return", provider="SYNTHETIC", is_composite=False)
    db.add(bm)
    db.flush()
    ds = BenchmarkDataset(benchmark_id=bm.id, provider="SYNTHETIC", source_description="SYNTHETIC", is_synthetic=synthetic,
                          status="approved", row_count=len(rets) + 1, validation={"errors": []})
    db.add(ds)
    db.flush()
    lvl = Decimal(100)
    ds_dates = months(len(rets) + 1)
    db.add(BenchmarkObservation(benchmark_id=bm.id, dataset_id=ds.id, obs_date=ds_dates[0], level=lvl))
    for d, r in zip(ds_dates[1:], rets):
        lvl = lvl * (1 + Decimal(str(r)))
        db.add(BenchmarkObservation(benchmark_id=bm.id, dataset_id=ds.id, obs_date=d, level=lvl))
    db.flush()
    return bm


def test_composite_rebalancing_and_drift(db):
    _approved_series(db, "SYN_A", [0.10, 0.10, 0.10])
    _approved_series(db, "SYN_B", [0.00, 0.00, 0.00])
    comp = Benchmark(code="SYN_COMP", name="c", family="Composite", asset_class="Multi-Asset", region="Global", currency="USD",
                     return_type="total_return", provider="calc", is_composite=True, rebalance="monthly",
                     components=[{"benchmark_code": "SYN_A", "weight": 0.5}, {"benchmark_code": "SYN_B", "weight": 0.5}])
    db.add(comp)
    db.flush()
    r, src = B.composite_returns(db, comp)
    assert [round(x, 10) for x in r.values()] == [0.05, 0.05, 0.05]
    assert src, "sources must be reported"
    comp.rebalance = "none"
    r2 = list(B.composite_returns(db, comp)[0].values())
    assert r2[0] == pytest.approx(0.05) and r2[1] == pytest.approx(0.55 / 1.05 * 0.10)  # weights drift without rebalancing
    comp.components = [{"benchmark_code": "SYN_A", "weight": 0.6}, {"benchmark_code": "SYN_B", "weight": 0.6}]
    with pytest.raises(B.BenchmarkError):
        B.composite_returns(db, comp)
    db.rollback()


def test_provider_not_configured_is_explicit(db, monkeypatch):
    monkeypatch.delenv("MSCI_API_KEY", raising=False)
    p = db.query(DataProvider).filter_by(name="MSCI Index API").one()
    bm = db.query(Benchmark).filter_by(code="MSCI_WORLD").one()
    with pytest.raises(B.ProviderNotConfigured):  # disabled by default
        B.fetch_from_provider(db, p, bm, dt.date(2026, 1, 1), dt.date(2026, 9, 30), None)
    p.enabled, p.config = True, {"url": "https://provider.invalid/{code}?from={start}&to={end}"}
    with pytest.raises(B.ProviderNotConfigured, match="MSCI_API_KEY"):
        B.fetch_from_provider(db, p, bm, dt.date(2026, 1, 1), dt.date(2026, 9, 30), None)
    db.rollback()


def test_rest_provider_contract_with_mocked_transport(db, monkeypatch):
    """Exercises the integration code path against a mocked HTTP response (no real provider is contacted)."""
    import httpx

    monkeypatch.setenv("MSCI_API_KEY", "test-key-not-real")
    seen = {}

    def fake_get(url, headers=None, timeout=None):
        seen["url"], seen["headers"] = url, headers
        return httpx.Response(200, json={"data": [{"date": "2026-07-31", "level": 100.0}, {"date": "2026-08-31", "level": 101.0}]},
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)
    p = db.query(DataProvider).filter_by(name="MSCI Index API").one()
    p.enabled, p.config = True, {"url": "https://provider.invalid/{code}?from={start}&to={end}", "code_map": {"MSCI_WORLD": "990100"}}
    bm = db.query(Benchmark).filter_by(code="MSCI_WORLD").one()
    ds = B.fetch_from_provider(db, p, bm, dt.date(2026, 7, 1), dt.date(2026, 8, 31), None)
    assert ds.status == "pending" and ds.row_count == 2, "API data still requires approval before use"
    assert "990100" in seen["url"] and seen["headers"]["Authorization"] == "Bearer test-key-not-real"
    db.rollback()


def test_provider_secret_never_stored_via_api(api, H):
    r = api.post("/api/admin/providers", headers=H["admin"], json={"name": "Leaky", "kind": "rest_api",
                                                                   "config": {"url": "https://x.invalid", "api_key": "abc123"}})
    assert r.status_code == 400
