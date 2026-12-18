"""Benchmark intelligence: catalog, data import & validation, provider integrations, composites,
selection with justification, and benchmark-relative analysis.

No benchmark values are ever fabricated. Only *approved* datasets are used in analysis; every result
states its data source, whether the data is synthetic, and the observation dates used.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import os
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Benchmark, BenchmarkDataset, BenchmarkObservation, DataProvider, FxRate
from . import risk
from .attribution import brinson_fachler
from .normalize import month_end, parse_date, parse_number
from .returns import link

CATALOG = [
    dict(code="SP500", name="S&P 500 (Total Return)", family="S&P", asset_class="Equities", region="United States", currency="USD",
         return_type="total_return", provider="S&P Dow Jones Indices", risk_level="high",
         universe="~500 US large-cap equities, float-adjusted market-cap weighted",
         description="US large-cap equity reference."),
    dict(code="MSCI_WORLD", name="MSCI World (Net Total Return)", family="MSCI", asset_class="Equities", region="Global Developed",
         currency="USD", return_type="net_total_return", provider="MSCI", risk_level="high",
         universe="Large/mid-cap equities across 23 developed markets", description="Global developed-market equities."),
    dict(code="MSCI_ACWI", name="MSCI ACWI (Net Total Return)", family="MSCI", asset_class="Equities", region="Global",
         currency="USD", return_type="net_total_return", provider="MSCI", risk_level="high",
         universe="Large/mid-cap equities across developed and emerging markets", description="All-country world equities."),
    dict(code="MSCI_EM", name="MSCI Emerging Markets (Net Total Return)", family="MSCI", asset_class="Equities",
         region="Emerging Markets", currency="USD", return_type="net_total_return", provider="MSCI", risk_level="very high",
         universe="Large/mid-cap equities across emerging markets", description="Emerging-market equities."),
    dict(code="TASI", name="Tadawul All Share Index (TASI)", family="Tadawul", asset_class="Equities", region="Saudi Arabia",
         currency="SAR", return_type="price", provider="Saudi Exchange (Tadawul)", risk_level="high",
         universe="All listed Saudi equities on the Main Market", description="Saudi equity market (price index)."),
    dict(code="BBG_US_AGG", name="Bloomberg US Aggregate Bond Index", family="Bloomberg", asset_class="Fixed Income",
         region="United States", currency="USD", return_type="total_return", provider="Bloomberg Index Services", risk_level="low",
         universe="USD investment-grade taxable bonds: Treasuries, agencies, corporates, MBS", description="US investment-grade bonds."),
    dict(code="BBG_GLOBAL_AGG", name="Bloomberg Global Aggregate Bond Index (USD)", family="Bloomberg", asset_class="Fixed Income",
         region="Global", currency="USD", return_type="total_return", provider="Bloomberg Index Services", risk_level="low",
         universe="Global investment-grade debt across 28+ currency markets", description="Global investment-grade bonds."),
    dict(code="USD_CASH_3M", name="3-Month USD Cash (T-Bill proxy)", family="Cash", asset_class="Cash", region="United States",
         currency="USD", return_type="total_return", provider="Approved rate source", risk_level="very low",
         universe="3-month US Treasury bills", description="USD cash / money-market reference."),
    dict(code="SAR_CASH_3M", name="3-Month SAR Cash (SAIBOR proxy)", family="Cash", asset_class="Cash", region="Saudi Arabia",
         currency="SAR", return_type="total_return", provider="Approved rate source", risk_level="very low",
         universe="3-month SAR interbank deposits", description="SAR cash reference."),
]

US = {"United States"}
EM_COUNTRIES = {"Emerging Markets", "Asia Pacific ex-Japan"}
SAUDI = {"Saudi Arabia"}
GCC = {"Saudi Arabia", "GCC (ex-KSA)", "United Arab Emirates"}


class BenchmarkError(Exception):
    pass


def seed_catalog(db: Session) -> int:
    n = 0
    have = {b.code for b in db.execute(select(Benchmark)).scalars()}
    for c in CATALOG:
        if c["code"] not in have:
            db.add(Benchmark(**c, license_required=c["family"] != "Cash"))
            n += 1
    return n


# ------------------------------------------------------------------ import & validation
def validate_series(rows: list[tuple[dt.date, Decimal | None, Decimal | None]]) -> dict:
    issues, warnings = [], []
    dates = [d for d, _, _ in rows]
    if len(set(dates)) != len(dates):
        issues.append("Duplicate observation dates")
    if any(l is not None and l <= 0 for _, l, _ in rows):
        issues.append("Non-positive index levels")
    if all(l is None and r is None for _, l, r in rows):
        issues.append("No usable values")
    srt = sorted(rows)
    for (d1, l1, _), (d2, l2, r2) in zip(srt, srt[1:]):
        gap = (d2 - d1).days
        if gap > 35:
            warnings.append(f"Gap of {gap} days between {d1} and {d2}")
        ret = (l2 / l1 - 1) if (l1 and l2) else r2
        if ret is not None and abs(ret) > Decimal("0.25"):
            warnings.append(f"Extreme monthly move {float(ret):.1%} at {d2} — verify")
    return {"errors": issues, "warnings": warnings[:50], "observations": len(rows),
            "first": srt[0][0].isoformat() if srt else None, "last": srt[-1][0].isoformat() if srt else None}


def import_csv(db: Session, data: bytes, provider: str, source_description: str, user_id: int | None, filename: str = "") -> list[BenchmarkDataset]:
    """CSV columns: date, benchmark_code, level and/or return. Lines starting with '#' are comments."""
    text = data.decode("utf-8-sig")
    synthetic = "synthetic" in text[:500].lower() or "synthetic" in filename.lower()
    lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    reader = csv.DictReader(lines)
    cols = {c.lower().strip(): c for c in (reader.fieldnames or [])}
    if "date" not in cols or "benchmark_code" not in cols or not ({"level", "return"} & set(cols)):
        raise BenchmarkError("CSV must have columns: date, benchmark_code, and level and/or return")
    grouped: dict[str, list] = defaultdict(list)
    bad = 0
    for r in reader:
        d = parse_date(r[cols["date"]])
        code = (r[cols["benchmark_code"]] or "").strip().upper()
        lvl = parse_number(r[cols["level"]]) if "level" in cols else None
        ret = None
        if "return" in cols and r[cols["return"]]:
            raw = r[cols["return"]].strip()
            ret = parse_number(raw.replace("%", ""))
            ret = ret / 100 if ret is not None and "%" in raw else ret
        if not d or not code or (lvl is None and ret is None):
            bad += 1
            continue
        grouped[code].append((d, lvl, ret))
    if not grouped:
        raise BenchmarkError("No valid rows found")
    out = []
    for code, rows in grouped.items():
        bm = db.execute(select(Benchmark).where(Benchmark.code == code)).scalars().first()
        if not bm:
            raise BenchmarkError(f"Unknown benchmark code '{code}' — create it in the catalog first")
        val = validate_series(rows)
        val["rejected_rows"] = bad
        ds = BenchmarkDataset(benchmark_id=bm.id, provider=provider, source_description=source_description +
                              (" [SYNTHETIC — development only]" if synthetic else ""), filename=filename, is_synthetic=synthetic,
                              status="rejected" if val["errors"] else "pending", row_count=len(rows), validation=val, imported_by=user_id)
        db.add(ds)
        db.flush()
        if not val["errors"]:
            for d, lvl, ret in sorted(rows):
                db.add(BenchmarkObservation(benchmark_id=bm.id, dataset_id=ds.id, obs_date=d, level=lvl, period_return=ret))
        out.append(ds)
    return out


def import_fx_csv(db: Session, data: bytes, source: str) -> int:
    text = data.decode("utf-8-sig")
    synthetic = "synthetic" in text[:300].lower()
    lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    n = 0
    for r in csv.DictReader(lines):
        d = parse_date(r.get("date"))
        rate = parse_number(r.get("rate"))
        if not d or rate is None or rate <= 0:
            continue
        base, quote = r["base"].strip().upper(), r["quote"].strip().upper()
        exists = db.execute(select(FxRate).where(FxRate.rate_date == d, FxRate.base_currency == base, FxRate.quote_currency == quote,
                                                 FxRate.source == source)).scalars().first()
        if exists:
            exists.rate = rate
        else:
            db.add(FxRate(rate_date=d, base_currency=base, quote_currency=quote, rate=rate, source=source, is_synthetic=synthetic))
        n += 1
    return n


# ------------------------------------------------------------------ provider integrations
class ProviderNotConfigured(Exception):
    pass


class BenchmarkProvider:
    """Interface for licensed market-data providers. Implementations must return real provider data only."""

    def __init__(self, cfg: DataProvider):
        self.cfg = cfg

    def secret(self) -> str:
        var = self.cfg.secret_env_var
        if not var or not os.getenv(var):
            raise ProviderNotConfigured(f"Provider '{self.cfg.name}' requires credentials in environment variable "
                                        f"'{var or '<unset>'}' and a licence for the requested indices")
        return os.environ[var]

    def fetch(self, benchmark_code: str, start: dt.date, end: dt.date) -> list[tuple[dt.date, Decimal]]:
        raise NotImplementedError


class RestApiProvider(BenchmarkProvider):
    """Generic authorized REST endpoint returning JSON [{date, level}] or {data:[...]}.
    config: {"url": "https://.../indices/{code}/levels?from={start}&to={end}", "auth_header": "Authorization",
             "auth_prefix": "Bearer ", "code_map": {"SP500": "SPXT"}}"""

    def fetch(self, benchmark_code, start, end):
        import httpx

        url_t = (self.cfg.config or {}).get("url")
        if not url_t:
            raise ProviderNotConfigured(f"Provider '{self.cfg.name}' has no URL configured")
        key = self.secret()
        cfg = self.cfg.config
        code = (cfg.get("code_map") or {}).get(benchmark_code, benchmark_code)
        url = url_t.format(code=code, start=start.isoformat(), end=end.isoformat())
        resp = httpx.get(url, headers={cfg.get("auth_header", "Authorization"): cfg.get("auth_prefix", "Bearer ") + key}, timeout=30)
        resp.raise_for_status()
        payload = resp.json()
        rows = payload.get("data", payload) if isinstance(payload, dict) else payload
        out = []
        for r in rows:
            d, lvl = parse_date(r.get("date")), parse_number(r.get("level", r.get("value")))
            if d and lvl is not None:
                out.append((d, lvl))
        if not out:
            raise BenchmarkError(f"Provider '{self.cfg.name}' returned no observations for {benchmark_code}")
        return out


# Bloomberg / MSCI / S&P / Tadawul use the same authorized-REST contract; each requires a commercial licence
# and its own endpoint configuration. They are registered but disabled until an administrator configures them.
PROVIDER_KINDS = {"rest_api": RestApiProvider, "bloomberg": RestApiProvider, "msci": RestApiProvider,
                  "sp": RestApiProvider, "tadawul": RestApiProvider}


def fetch_from_provider(db: Session, provider: DataProvider, bm: Benchmark, start: dt.date, end: dt.date, user_id: int | None) -> BenchmarkDataset:
    if not provider.enabled:
        raise ProviderNotConfigured(f"Provider '{provider.name}' is disabled")
    cls = PROVIDER_KINDS.get(provider.kind)
    if not cls:
        raise ProviderNotConfigured(f"Provider kind '{provider.kind}' does not support API retrieval (use CSV import)")
    rows = cls(provider).fetch(bm.code, start, end)
    val = validate_series([(d, l, None) for d, l in rows])
    ds = BenchmarkDataset(benchmark_id=bm.id, provider=provider.name, source_description=f"API: {provider.name}",
                          status="rejected" if val["errors"] else "pending", row_count=len(rows), validation=val, imported_by=user_id)
    db.add(ds)
    db.flush()
    for d, l in sorted(rows):
        db.add(BenchmarkObservation(benchmark_id=bm.id, dataset_id=ds.id, obs_date=d, level=l))
    return ds


# ------------------------------------------------------------------ series
def approved_dataset(db: Session, bm: Benchmark) -> BenchmarkDataset | None:
    return db.execute(select(BenchmarkDataset).where(BenchmarkDataset.benchmark_id == bm.id, BenchmarkDataset.status == "approved")
                      .order_by(BenchmarkDataset.created_at.desc())).scalars().first()


def monthly_returns(db: Session, bm: Benchmark) -> tuple[dict[dt.date, float], list[dict]]:
    """Month-end -> return, plus the data sources used. Composites are built from component series."""
    if bm.is_composite:
        return composite_returns(db, bm)
    ds = approved_dataset(db, bm)
    if not ds:
        raise BenchmarkError(f"No approved data for {bm.name}. Import data from an authorized source and approve it.")
    obs = db.execute(select(BenchmarkObservation).where(BenchmarkObservation.dataset_id == ds.id)
                     .order_by(BenchmarkObservation.obs_date)).scalars().all()
    out: dict[dt.date, float] = {}
    prev = None
    for o in obs:
        me = month_end(o.obs_date)
        if o.level is not None:
            if prev is not None and prev[1]:
                out[me] = float(Decimal(str(o.level)) / prev[1] - 1)
            prev = (me, Decimal(str(o.level)))
        elif o.period_return is not None:
            out[me] = float(o.period_return)
    src = [{"benchmark": bm.code, "name": bm.name, "dataset_id": ds.id, "provider": ds.provider, "source": ds.source_description,
            "synthetic": ds.is_synthetic, "imported_at": ds.created_at.isoformat() if ds.created_at else None,
            "first_obs": obs[0].obs_date.isoformat() if obs else None, "last_obs": obs[-1].obs_date.isoformat() if obs else None,
            "return_type": bm.return_type, "currency": bm.currency}]
    return out, src


def composite_returns(db: Session, bm: Benchmark) -> tuple[dict[dt.date, float], list[dict]]:
    comps = bm.components or []
    if not comps:
        raise BenchmarkError("Composite has no components")
    tw = sum(float(c["weight"]) for c in comps)
    if abs(tw - 1) > 1e-6:
        raise BenchmarkError(f"Composite weights sum to {tw:.4f}, not 1")
    series, sources = [], []
    for c in comps:
        cb = db.execute(select(Benchmark).where(Benchmark.code == c["benchmark_code"])).scalars().first()
        if not cb:
            raise BenchmarkError(f"Unknown component {c['benchmark_code']}")
        s, src = monthly_returns(db, cb)
        series.append((float(c["weight"]), s))
        sources += src
    dates = sorted(set.intersection(*(set(s) for _, s in series)))
    if not dates:
        raise BenchmarkError("Component series have no common dates")
    period_m = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12, "none": 10 ** 6}.get(bm.rebalance or "monthly", 1)
    weights = [w for w, _ in series]
    out = {}
    for i, d in enumerate(dates):
        if i % period_m == 0:
            weights = [w for w, _ in series]  # rebalance to target
        rets = [s[d] for _, s in series]
        port = sum(w * r for w, r in zip(weights, rets))
        out[d] = port
        grown = [w * (1 + r) for w, r in zip(weights, rets)]
        tot = sum(grown)
        weights = [g / tot for g in grown]  # drift until next rebalance
    return out, sources


# ------------------------------------------------------------------ selection & justification
def _geo_share(exposure: dict[str, float], region: str) -> float:
    if region in ("Global", "Global Developed"):
        return 1.0 if region == "Global" else 1.0 - sum(v for k, v in exposure.items() if k in EM_COUNTRIES | GCC)
    if region == "United States":
        return sum(v for k, v in exposure.items() if k in US)
    if region == "Saudi Arabia":
        return sum(v for k, v in exposure.items() if k in SAUDI)
    if region == "Emerging Markets":
        return sum(v for k, v in exposure.items() if k in EM_COUNTRIES | GCC)
    return exposure.get(region, 0.0)


def _class_geo(holdings: list[dict], asset_class: str) -> dict[str, float]:
    tot = sum(h["market_value"] or 0 for h in holdings if h["asset_class"] == asset_class)
    agg: dict[str, float] = defaultdict(float)
    for h in holdings:
        if h["asset_class"] == asset_class and tot:
            agg[h["geography"] or "Unclassified"] += (h["market_value"] or 0) / tot
    return dict(agg)


def recommend(db: Session, snap: dict, period_start: dt.date | None, period_end: dt.date | None) -> dict:
    """Score catalog benchmarks against the portfolio's measured exposures and propose single or composite benchmarks."""
    alloc = snap["allocation"]
    holdings = snap["holdings"]
    port_ccy = snap["performance"]["currency_local"]
    cands = db.execute(select(Benchmark).where(Benchmark.is_active.is_(True), Benchmark.is_composite.is_(False))).scalars().all()
    scored = []
    for bm in cands:
        class_w = alloc.get(bm.asset_class, 0.0)
        geo = _class_geo(holdings, bm.asset_class)
        geo_fit = _geo_share(geo, bm.region) if geo else 0.0
        ccy_fit = 1.0 if bm.currency == port_ccy else 0.0
        ds = approved_dataset(db, bm)
        covers = bool(ds) and _covers(db, ds, period_start, period_end)
        score = 0.55 * class_w + 0.30 * class_w * geo_fit + 0.10 * ccy_fit + 0.05 * (bm.return_type != "price")
        scored.append({"benchmark": bm, "score": round(score, 4), "class_weight": class_w, "geo_fit": geo_fit, "ccy_fit": ccy_fit,
                       "data_available": covers, "dataset": ds})
    scored.sort(key=lambda x: -x["score"])
    max_class = max(alloc.items(), key=lambda kv: kv[1]) if alloc else (None, 0)
    recs = []
    if max_class[1] >= 0.8 and scored:
        best = [s for s in scored if s["benchmark"].asset_class == max_class[0]]
        if best:
            recs.append(_justify_single(best[0], [s for s in scored if s is not best[0]][:3], snap))
    composite = _propose_composite(db, snap, scored)
    if composite:
        recs.append(composite)
    for s in scored[:3]:
        if not any(r.get("benchmark_code") == s["benchmark"].code for r in recs):
            recs.append(_justify_single(s, [x for x in scored if x is not s][:3], snap))
    return {"portfolio": snap["portfolio"], "exposures": {"allocation": alloc, "geography": snap["exposure"]["geography"],
                                                          "currency": snap["exposure"]["currency"]},
            "recommendations": recs[:4],
            "scores": [{"code": s["benchmark"].code, "name": s["benchmark"].name, "score": s["score"], "class_weight": s["class_weight"],
                        "geo_fit": s["geo_fit"], "currency_match": bool(s["ccy_fit"]), "approved_data": s["data_available"]} for s in scored]}


def _covers(db: Session, ds: BenchmarkDataset, start: dt.date | None, end: dt.date | None) -> bool:
    if not start or not end:
        return True
    first = db.execute(select(BenchmarkObservation.obs_date).where(BenchmarkObservation.dataset_id == ds.id)
                       .order_by(BenchmarkObservation.obs_date)).scalars().first()
    last = db.execute(select(BenchmarkObservation.obs_date).where(BenchmarkObservation.dataset_id == ds.id)
                      .order_by(BenchmarkObservation.obs_date.desc())).scalars().first()
    return bool(first and last and first < start and last >= month_end(end))


def _limitations(bm: Benchmark, snap: dict, s: dict) -> list[str]:
    lim = []
    if bm.return_type == "price":
        lim.append("Price index — excludes dividends, so it understates total return versus a portfolio that earns income")
    if bm.currency != snap["performance"]["currency_local"]:
        lim.append(f"Benchmark is in {bm.currency}; portfolio reports in {snap['performance']['currency_local']} — "
                   "comparison requires currency alignment")
    if not s["data_available"]:
        lim.append("No approved data covering the reporting period — performance comparison is not possible until data is imported and approved")
    elif s["dataset"] is not None and s["dataset"].is_synthetic:
        lim.append("Approved dataset is SYNTHETIC development data — not valid for client reporting")
    if bm.license_required:
        lim.append(f"Index data is licensed from {bm.provider}; confirm the licence covers client reporting use")
    return lim


def _justify_single(s: dict, alts: list[dict], snap: dict) -> dict:
    bm = s["benchmark"]
    rep_holdings = [h["name"] for h in snap["holdings"] if h["asset_class"] == bm.asset_class][:6]
    why_not = []
    for a in alts:
        ab = a["benchmark"]
        reason = []
        if ab.asset_class != bm.asset_class:
            reason.append(f"covers {ab.asset_class} ({a['class_weight']:.0%} of the portfolio) rather than {bm.asset_class}")
        elif a["geo_fit"] < s["geo_fit"]:
            reason.append(f"weaker geographic fit ({a['geo_fit']:.0%} vs {s['geo_fit']:.0%} of the {bm.asset_class} exposure)")
        if a["ccy_fit"] < s["ccy_fit"]:
            reason.append("currency differs from the portfolio")
        if not a["data_available"]:
            reason.append("no approved data for the period")
        why_not.append({"code": ab.code, "name": ab.name, "score": a["score"], "reason": "; ".join(reason) or "lower overall fit score"})
    return {"type": "single", "benchmark_code": bm.code, "name": bm.name, "score": s["score"], "data_ready": s["data_available"],
            "justification": {
                "why_selected": f"{bm.name} represents {bm.universe}. The portfolio holds {s['class_weight']:.0%} in {bm.asset_class}, "
                                f"of which {s['geo_fit']:.0%} falls within the index's region ({bm.region}).",
                "represents": rep_holdings, "alignment": {"asset_class_weight": s["class_weight"], "geographic_fit": s["geo_fit"],
                                                          "currency_match": bool(s["ccy_fit"]), "return_type": bm.return_type},
                "alternatives": why_not, "limitations": _limitations(bm, snap, s),
                "not_represented": f"{1 - s['class_weight']:.0%} of the portfolio is outside {bm.asset_class} and is not represented"
                                   if s["class_weight"] < 0.999 else None}}


def _best_for_class(scored: list[dict], asset_class: str, geo: dict[str, float], ccy: str) -> dict | None:
    pool = [s for s in scored if s["benchmark"].asset_class == asset_class]
    if not pool:
        return None
    if asset_class == "Cash":
        pool.sort(key=lambda s: (-(s["benchmark"].currency == ccy), -s["data_available"]))
        return pool[0]
    us, sa, em = _geo_share(geo, "United States"), _geo_share(geo, "Saudi Arabia"), _geo_share(geo, "Emerging Markets")
    prefs = []
    if asset_class == "Equities":
        prefs = ["SP500"] if us >= 0.7 else ["TASI"] if sa >= 0.5 else ["MSCI_EM"] if em >= 0.5 else (["MSCI_ACWI"] if em >= 0.1 else ["MSCI_WORLD"])
    elif asset_class == "Fixed Income":
        prefs = ["BBG_US_AGG"] if us >= 0.7 else ["BBG_GLOBAL_AGG"]
    for code in prefs:
        for s in pool:
            if s["benchmark"].code == code:
                return s
    return max(pool, key=lambda s: s["geo_fit"])


def _propose_composite(db: Session, snap: dict, scored: list[dict]) -> dict | None:
    alloc = snap["allocation"]
    ccy = snap["performance"]["currency_local"]
    comps, unrepresented, rationale = [], {}, []
    for cls, w in sorted(alloc.items(), key=lambda kv: -kv[1]):
        if w < 0.02:
            unrepresented[cls] = w
            continue
        geo = _class_geo(snap["holdings"], cls)
        best = _best_for_class(scored, cls, geo, ccy)
        if best is None:
            unrepresented[cls] = w
            continue
        comps.append({"benchmark_code": best["benchmark"].code, "name": best["benchmark"].name, "asset_class": cls, "raw_weight": w})
        rationale.append(f"{cls} {w:.0%} → {best['benchmark'].name}" + (f" (equity exposure: {', '.join(f'{k} {v:.0%}' for k, v in sorted(geo.items(), key=lambda kv: -kv[1])[:3])})" if geo else ""))
    if len(comps) < 2:
        return None
    covered = sum(c["raw_weight"] for c in comps)
    for c in comps:
        c["weight"] = round(c["raw_weight"] / covered, 4)
    diff = round(1 - sum(c["weight"] for c in comps), 4)
    comps[0]["weight"] = round(comps[0]["weight"] + diff, 4)
    lim = []
    if unrepresented:
        lim.append("No approved index in the catalog for " + ", ".join(f"{k} ({v:.0%})" for k, v in unrepresented.items()) +
                   "; their weight was re-allocated pro-rata to represented classes (an assumption — consider adding a suitable index)")
    for c in comps:
        bm = next(s for s in scored if s["benchmark"].code == c["benchmark_code"])
        lim += [f"{c['name']}: {x}" for x in _limitations(bm["benchmark"], snap, bm)]
    return {"type": "composite", "benchmark_code": None, "name": "Weighted composite: " + " / ".join(f"{c['weight']:.0%} {c['benchmark_code']}" for c in comps),
            "score": round(sum(c["raw_weight"] for c in comps), 4), "components": [{k: c[k] for k in ("benchmark_code", "name", "asset_class", "weight")} for c in comps],
            "rebalance": "monthly",
            "data_ready": all(next(s for s in scored if s["benchmark"].code == c["benchmark_code"])["data_available"] for c in comps),
            "missing_data": [c["benchmark_code"] for c in comps
                             if not next(s for s in scored if s["benchmark"].code == c["benchmark_code"])["data_available"]],
            "justification": {"why_selected": "The portfolio is multi-asset; a weighted composite matching its measured asset-class weights "
                                              "is a closer reference than any single-asset index.",
                              "represents": rationale, "alternatives": [{"code": s["benchmark"].code, "name": s["benchmark"].name,
                                                                         "reason": f"single index covers only {s['class_weight']:.0%} of the portfolio"}
                                                                        for s in scored[:3]],
                              "limitations": lim, "weights_basis": "Current asset-class weights from approved holdings (illustrative strategic weights should be confirmed with the client's IPS)"}}


# ------------------------------------------------------------------ analysis
def analyze(db: Session, snap: dict, bm: Benchmark, period_start: dt.date | None, period_end: dt.date | None) -> dict:
    b_series, sources = monthly_returns(db, bm)
    p_series = {dt.date.fromisoformat(x["date"]): x["return"] for x in snap["monthly_returns"]}
    common = sorted(set(p_series) & set(b_series))
    checks = []
    port_ccy = snap["performance"]["currency_local"]
    comp_ccys = {s["currency"] for s in sources}
    if comp_ccys - {port_ccy}:
        checks.append({"check": "currency", "status": "warning",
                       "message": f"Benchmark data currency {sorted(comp_ccys)} differs from portfolio reporting currency {port_ccy}; "
                                  "returns are compared in their native currencies (no FX adjustment applied)"})
    else:
        checks.append({"check": "currency", "status": "ok", "message": f"Both in {port_ccy}"})
    rtypes = {s["return_type"] for s in sources}
    if "price" in rtypes:
        checks.append({"check": "dividend_treatment", "status": "warning",
                       "message": "Benchmark includes a price index (no dividends) — portfolio total return is not like-for-like"})
    else:
        checks.append({"check": "dividend_treatment", "status": "ok", "message": "Total-return benchmark data"})
    meth = snap["performance"].get("return_methodology_reported") or "unknown"
    checks.append({"check": "return_convention", "status": "info",
                   "message": f"Portfolio returns as reported by manager ({meth}); benchmark returns are index total returns before any fees"})
    if any(s["synthetic"] for s in sources):
        checks.append({"check": "data_status", "status": "warning", "message": "Benchmark data is SYNTHETIC (development only)"})
    result = {"benchmark": {"code": bm.code, "name": bm.name, "is_composite": bm.is_composite, "components": bm.components,
                            "rebalance": bm.rebalance, "currency": bm.currency},
              "portfolio": snap["portfolio"], "data_sources": sources, "consistency_checks": checks}
    period = None
    if period_start and period_end:
        months = [d for d in sorted(b_series) if period_start <= d <= period_end]
        expected = []
        d = month_end(period_start)
        while d <= period_end:
            expected.append(d)
            d = month_end(d + dt.timedelta(days=1))
        missing = [x.isoformat() for x in expected if x not in b_series]
        b_ret = link(b_series[x] for x in months) if months and not missing else None
        p_ret = snap["performance"].get("twr_reported")
        if p_ret is None:
            p_ret = snap["performance"].get("twr_from_monthly")
        period = {"start": period_start.isoformat(), "end": period_end.isoformat(), "portfolio_return": p_ret, "benchmark_return": b_ret,
                  "excess_return": (p_ret - b_ret) if p_ret is not None and b_ret is not None else None,
                  "benchmark_months_used": [x.isoformat() for x in months], "missing_benchmark_months": missing}
        if missing:
            checks.append({"check": "period_alignment", "status": "error",
                           "message": f"Benchmark data missing for {missing}: period return not calculated"})
    result["period"] = period
    pr = [p_series[d] for d in common]
    br = [b_series[d] for d in common]
    result["series"] = {"observations": len(common), "range": [common[0].isoformat(), common[-1].isoformat()] if common else None,
                        "reliability": risk.reliability(len(common)),
                        "portfolio_cumulative": link(pr) if pr else None, "benchmark_cumulative": link(br) if br else None,
                        "monthly": [{"date": d.isoformat(), "portfolio": p_series[d], "benchmark": b_series[d]} for d in common]}
    result["statistics"] = {"tracking_error": risk.tracking_error(pr, br), "information_ratio": risk.information_ratio(pr, br),
                            "beta": risk.beta(pr, br), "portfolio_volatility": risk.volatility(pr), "benchmark_volatility": risk.volatility(br),
                            "portfolio_max_drawdown": risk.max_drawdown(pr), "benchmark_max_drawdown": risk.max_drawdown(br),
                            "excess_return_cumulative": (link(pr) - link(br)) if pr else None}
    # attribution vs composite components (allocation measured; selection = residual because segment returns unavailable)
    if bm.is_composite and period and period.get("benchmark_return") is not None and period.get("portfolio_return") is not None:
        wb, rb, wp = {}, {}, {}
        cls_of = {}
        for c in bm.components:
            cb = db.execute(select(Benchmark).where(Benchmark.code == c["benchmark_code"])).scalars().first()
            s, _ = monthly_returns(db, cb)
            months = [d for d in sorted(s) if period_start <= d <= period_end]
            cls = c.get("asset_class") or cb.asset_class
            cls_of[cb.code] = cls
            wb[cls] = wb.get(cls, 0) + float(c["weight"])
            rb[cls] = link(s[m] for m in months)
        for cls, w in snap["allocation"].items():
            wp[cls] = w
        bf = brinson_fachler(wp, {}, wb, rb)
        excess = period["portfolio_return"] - period["benchmark_return"]
        result["attribution"] = {"method": "Brinson-Fachler allocation effect using composite component returns",
                                 "segments": bf["segments"], "allocation_effect": bf["allocation"],
                                 "selection_and_other_residual": excess - bf["allocation"], "excess_return": excess,
                                 "note": "Portfolio asset-class returns are not reported, so selection and interaction effects cannot be "
                                         "separated; they are shown together as a residual (also contains fee and methodology differences)."}
    return result
