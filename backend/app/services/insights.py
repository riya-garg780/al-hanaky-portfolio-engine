"""AI investment insights: evidence-linked, source-grounded commentary.

Every statement cites evidence IDs. Evidence items are either source-reported facts (with document/page
references) or deterministic calculation results (with methodology). Statements are separated into:
source facts, calculated results, analytical interpretations, assumptions, limitations, recommendations.
"""
from __future__ import annotations

import datetime as dt
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Benchmark, BenchmarkAssignment, FinancialMetric
from . import analytics, benchmarks
from .llm import LLMUnavailable, structured_call, validate_statements

INTENTS = [
    ("ic_summary", ["investment committee", "ic summary", "committee summary", "summary for the committee", "prepare a summary"]),
    ("benchmark_why", ["why is", "why was", "appropriate"]),
    ("benchmark_compare", ["against their benchmark", "against benchmarks", "vs benchmark", "versus benchmark", "relative to benchmark"]),
    ("benchmark_choice", ["which benchmark", "benchmark should", "select a benchmark", "suitable benchmark", "benchmark"]),
    ("concentration", ["concentration", "concentrated", "diversif", "largest position"]),
    ("return_difference", ["caused", "cause", "why did", "difference in", "driver", "explain the difference", "attribution"]),
    ("which_better", ["performed better", "better", "best", "outperform", "worse"]),
    ("compare_reports", ["compare"]),
]


def classify_intent(q: str) -> str:
    ql = q.lower()
    for intent, kws in INTENTS:
        if any(k in ql for k in kws):
            return intent
    return "general"


def pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.2f}%"


def amt(x, ccy="") -> str:
    return "n/a" if x is None else f"{ccy + ' ' if ccy else ''}{x:,.0f}"


class Evidence:
    def __init__(self):
        self.items: dict[str, dict] = {}

    def add(self, kind: str, label: str, values: list, display: str, source: dict, portfolio: str | None = None) -> str:
        eid = f"E{len(self.items) + 1}"
        self.items[eid] = {"id": eid, "kind": kind, "label": label, "portfolio": portfolio, "display": display,
                           "values": [float(v) for v in values if v is not None], "source": source}
        return eid


def _src(snap: dict, metric: str | None = None, db: Session | None = None) -> dict:
    s = {"report_id": snap["source"]["report_id"], "filename": snap["source"]["filename"], "report_date": snap["source"]["report_date"],
         "synthetic": snap["source"]["is_synthetic"]}
    if metric and db:
        fm = db.execute(select(FinancialMetric).where(FinancialMetric.report_id == s["report_id"], FinancialMetric.metric_code == metric,
                                                      FinancialMetric.dimension.is_(None))).scalars().first()
        if fm and fm.extracted_value_id:
            from ..models import ExtractedValue
            ev = db.get(ExtractedValue, fm.extracted_value_id)
            s.update({"page": ev.page, "source_ref": ev.source_ref, "raw_label": ev.raw_label, "raw_value": ev.raw_value,
                      "extracted_value_id": ev.id})
    return s


def build_context(db: Session, client_id: int, portfolio_ids: list[int], as_of: dt.date | None, base_ccy: str, methodology: str) -> dict:
    proxies = class_proxy_returns(db, as_of, portfolio_ids)
    if len(portfolio_ids) >= 2:
        comp = analytics.compare(db, portfolio_ids, as_of, base_ccy, methodology, proxies)
        snaps = comp["snapshots"]
    else:
        comp = None
        snaps = [analytics.snapshot(db, portfolio_ids[0], as_of, base_ccy)]
    bench = []
    for s in snaps:
        asg = db.execute(select(BenchmarkAssignment).where(BenchmarkAssignment.portfolio_id == s["portfolio"]["id"],
                                                           BenchmarkAssignment.status.in_(["approved", "overridden"]))
                         .order_by(BenchmarkAssignment.decided_at.desc())).scalars().first()
        if not asg:
            bench.append(None)
            continue
        ps = dt.date.fromisoformat(s["performance"]["period_start"]) if s["performance"]["period_start"] else None
        pe = dt.date.fromisoformat(s["performance"]["period_end"]) if s["performance"]["period_end"] else None
        try:
            bench.append({"assignment": asg, "analysis": benchmarks.analyze(db, s, asg.benchmark, ps, pe)})
        except benchmarks.BenchmarkError as exc:
            bench.append({"assignment": asg, "error": str(exc)})
    return {"comparison": comp, "snapshots": snaps, "benchmarks": bench, "proxies": proxies}


def class_proxy_returns(db: Session, as_of: dt.date | None, portfolio_ids: list[int]) -> dict[str, float] | None:
    """Approved benchmark period returns used as asset-class proxies for allocation effects."""
    from ..models import UploadedReport

    rep = db.execute(select(UploadedReport).where(UploadedReport.portfolio_id.in_(portfolio_ids), UploadedReport.status == "committed")
                     .order_by(UploadedReport.report_date.desc())).scalars().first()
    if not rep or not rep.period_start or not rep.report_date:
        return None
    out = {}
    for cls, code in (("Equities", "MSCI_ACWI"), ("Fixed Income", "BBG_GLOBAL_AGG"), ("Cash", "USD_CASH_3M")):
        bm = db.execute(select(Benchmark).where(Benchmark.code == code)).scalars().first()
        if not bm:
            continue
        try:
            s, _ = benchmarks.monthly_returns(db, bm)
        except benchmarks.BenchmarkError:
            continue
        months = [d for d in s if rep.period_start <= d <= rep.report_date]
        if len(months) >= max(1, round((rep.report_date - rep.period_start).days / 30.4)):
            from .returns import link
            out[cls] = link(s[m] for m in sorted(months))
    return out or None


def compose(db: Session, question: str, ctx: dict) -> dict:
    intent = classify_intent(question)
    ev = Evidence()
    snaps, comp = ctx["snapshots"], ctx["comparison"]
    facts, calcs, interp, assumptions, limits, recs = [], [], [], [], [], []
    base = comp["base_currency"] if comp else snaps[0]["performance"]["currency_base"]
    key = analytics.RETURN_BASIS[comp["methodology"]][0] if comp else "twr_reported"
    ids: dict[str, dict[str, str]] = {}
    for s in snaps:
        n, p = s["portfolio"]["name"], s["performance"]
        e = ids.setdefault(n, {})
        e["value"] = ev.add("source", f"{n} closing value", [p["total_value_local"], p["total_value"]],
                            amt(p["total_value_local"], p["currency_local"]), _src(s, "closing_value", db), n)
        if p.get("twr_reported") is not None:
            e["twr"] = ev.add("source", f"{n} reported period return", [p["twr_reported"]], pct(p["twr_reported"]),
                              {**_src(s, "period_return", db), "methodology": p.get("return_methodology_reported")}, n)
        for k, label in (("mwr_period", "money-weighted return (IRR)"), ("modified_dietz", "Modified Dietz return")):
            if p.get(k) is not None:
                e[k] = ev.add("calculated", f"{n} {label}", [p[k]], pct(p[k]),
                              {"calculation": label, "flow_dating": p.get("flow_dating"), "inputs_from": _src(s)}, n)
        if p.get("investment_income") is not None:
            e["income"] = ev.add("source", f"{n} investment income", [p["investment_income"], p.get("income_yield")],
                                 amt(p["investment_income"], base), _src(s, "investment_income", db), n)
        if p.get("fee_drag") is not None:
            e["fees"] = ev.add("calculated", f"{n} fees and fee drag", [p["fees"], p["fee_drag"]],
                               f"{amt(p['fees'], base)} ({pct(p['fee_drag'])} of average capital)",
                               {"calculation": "fees / (opening value + net flows / 2)", "inputs_from": _src(s)}, n)
        alloc = s["allocation"]
        e["alloc"] = ev.add("calculated", f"{n} asset allocation", list(alloc.values()),
                            ", ".join(f"{k} {pct(v)}" for k, v in alloc.items()), {"calculation": f"weights from {s['allocation_basis']}",
                                                                                   "inputs_from": _src(s)}, n)
        c = s["concentration"]
        e["conc"] = ev.add("calculated", f"{n} concentration", [c["top1"], c["top10"], c["hhi"], c["effective_n"], c["holding_count"]],
                           f"largest position {pct(c['top1'])} ({c['largest_position']}), top-10 {pct(c['top10'])}, HHI "
                           f"{(c['hhi'] or 0):.3f}, {c['holding_count']} holdings", {"calculation": "holding weights", "inputs_from": _src(s)}, n)
        r = s["risk"]
        sharpe_txt = "n/a" if r["sharpe_ratio"] is None else f"{r['sharpe_ratio']:.2f}"
        e["risk"] = ev.add("calculated", f"{n} risk statistics", [r["volatility"], r["max_drawdown"], r["sharpe_ratio"], r["observations"]],
                           f"volatility {pct(r['volatility'])}, max drawdown {pct(r['max_drawdown'])}, Sharpe {sharpe_txt} "
                           f"({r['observations']} monthly observations, {r['reliability']} reliability; risk-free: {r['risk_free_basis']})",
                           {"calculation": "monthly returns, annualized with sqrt(12)", "series_range": r["series_range"]}, n)
    # ---- facts & calculations common to most intents
    for s in snaps:
        n, p, e = s["portfolio"]["name"], s["performance"], ids[s["portfolio"]["name"]]
        if "twr" in e:
            facts.append({"text": f"{n} reported a period return of {pct(p['twr_reported'])} "
                                  f"({p.get('return_methodology_reported') or 'methodology not stated'}).", "evidence": [e["twr"]]})
        facts.append({"text": f"{n} closing value was {amt(p['total_value_local'], p['currency_local'])} on {p['period_end']}.",
                      "evidence": [e["value"]]})
    ranked = sorted([s for s in snaps if s["performance"].get(key) is not None], key=lambda s: -s["performance"][key])
    if comp:
        for w in comp["warnings"]:
            limits.append({"text": w, "evidence": []})
        for l in comp["limitations"][:8]:
            limits.append({"text": l, "evidence": []})
    if intent in ("compare_reports", "which_better", "ic_summary", "general", "return_difference") and ranked:
        for s in snaps:
            n = s["portfolio"]["name"]
            if "mwr_period" in ids[n]:
                calcs.append({"text": f"{n}: calculated money-weighted return {pct(s['performance']['mwr_period'])} for the period.",
                              "evidence": [ids[n]["mwr_period"]]})
        top = ranked[0]
        ref = [ids[s["portfolio"]["name"]].get("twr" if key == "twr_reported" else key) for s in ranked]
        interp.append({"text": f"On the selected basis ({analytics.RETURN_BASIS[comp['methodology'] if comp else 'reported'][1]}), "
                               f"{top['portfolio']['name']} recorded the highest return at {pct(top['performance'][key])}"
                               + (f", versus {ranked[-1]['portfolio']['name']} at {pct(ranked[-1]['performance'][key])}." if len(ranked) > 1 else "."),
                       "evidence": [r for r in ref if r]})
        risk_ok = [s for s in snaps if s["risk"]["sharpe_ratio"] is not None]
        if len(risk_ok) >= 2:
            best = max(risk_ok, key=lambda s: s["risk"]["sharpe_ratio"])
            interp.append({"text": f"On a risk-adjusted basis, {best['portfolio']['name']} has the highest Sharpe ratio "
                                   f"({best['risk']['sharpe_ratio']:.2f}) over {best['risk']['observations']} monthly observations.",
                           "evidence": [ids[s["portfolio"]["name"]]["risk"] for s in risk_ok]})
    if intent in ("return_difference", "ic_summary", "compare_reports") and comp:
        for d in comp["drivers"]:
            if "total_difference" not in d:
                limits.append({"text": d.get("note", "Drivers not available"), "evidence": []})
                continue
            parts = {k: v for k, v in d["components"].items()}
            eid = ev.add("calculated", f"Return difference decomposition {d['portfolio_b']} vs {d['portfolio_a']}",
                         [d["total_difference"], d["residual"], *parts.values(), *(ctx.get("proxies") or {}).values()],
                         f"total {pct(d['total_difference'])}; " + "; ".join(f"{k} {pct(v)}" for k, v in parts.items()) +
                         f"; residual {pct(d['residual'])}", {"calculation": "arithmetic decomposition", "notes": d.get("notes")})
            calcs.append({"text": f"{d['portfolio_b']} vs {d['portfolio_a']}: return difference {pct(d['total_difference'])}, of which "
                                  + ", ".join(f"{k.replace('_', ' ')} {pct(v)}" for k, v in parts.items())
                                  + f"; unexplained residual {pct(d['residual'])}.", "evidence": [eid]})
            biggest = max(parts.items(), key=lambda kv: abs(kv[1]), default=None)
            if biggest and abs(biggest[1]) > abs(d["residual"]):
                interp.append({"text": f"The largest measured component of the {d['portfolio_b']}–{d['portfolio_a']} gap is the "
                                       f"{biggest[0].replace('_', ' ')} ({pct(biggest[1])}).", "evidence": [eid]})
            else:
                interp.append({"text": f"Most of the {d['portfolio_b']}–{d['portfolio_a']} gap ({pct(d['residual'])} of "
                                       f"{pct(d['total_difference'])}) is not explained by measured allocation, fee or currency effects "
                                       "and is attributed to security selection and other factors (residual).", "evidence": [eid]})
            assumptions.append({"text": d["caveat"], "evidence": [eid]})
            for note in d.get("notes", []):
                assumptions.append({"text": note, "evidence": [eid]})
    if intent in ("concentration", "ic_summary", "compare_reports"):
        cs = sorted(snaps, key=lambda s: -(s["concentration"]["hhi"] or 0))
        for s in snaps:
            n = s["portfolio"]["name"]
            calcs.append({"text": f"{n}: largest position {pct(s['concentration']['top1'])} ({s['concentration']['largest_position']}), "
                                  f"top-10 holdings {pct(s['concentration']['top10'])}, {s['concentration']['holding_count']} holdings.",
                          "evidence": [ids[n]["conc"]]})
        if len(cs) > 1:
            interp.append({"text": f"{cs[0]['portfolio']['name']} has the greatest concentration risk by the Herfindahl measure "
                                   f"({cs[0]['concentration']['hhi']:.3f} vs {cs[-1]['concentration']['hhi']:.3f} for {cs[-1]['portfolio']['name']}).",
                           "evidence": [ids[s["portfolio"]["name"]]["conc"] for s in cs]})
        if comp and comp["overlap"]["common"]:
            names = ", ".join(c["name"] for c in comp["overlap"]["common"][:5])
            eid = ev.add("calculated", "Common holdings", [len(comp["overlap"]["common"])], f"{len(comp['overlap']['common'])} common: {names}",
                         {"calculation": "ISIN intersection"})
            calcs.append({"text": f"{len(comp['overlap']['common'])} securities are held in all selected portfolios ({names}).", "evidence": [eid]})
    if intent in ("compare_reports", "ic_summary", "which_better"):
        for s in snaps:
            n = s["portfolio"]["name"]
            calcs.append({"text": f"{n} allocation: " + ", ".join(f"{k} {pct(v)}" for k, v in list(s["allocation"].items())[:5]) + ".",
                          "evidence": [ids[n]["alloc"]]})
            if "fees" in ids[n]:
                calcs.append({"text": f"{n} fees: {amt(s['performance']['fees'], base)}, a fee drag of {pct(s['performance']['fee_drag'])}.",
                              "evidence": [ids[n]["fees"]]})
    if intent in ("benchmark_choice", "benchmark_why", "ic_summary", "benchmark_compare"):
        for s, b in zip(snaps, ctx["benchmarks"]):
            n = s["portfolio"]["name"]
            if b is None:
                ps = s["performance"]
                rec = benchmarks.recommend(db, s, dt.date.fromisoformat(ps["period_start"]) if ps["period_start"] else None,
                                           dt.date.fromisoformat(ps["period_end"]) if ps["period_end"] else None)
                if rec["recommendations"]:
                    r0 = rec["recommendations"][0]
                    eid = ev.add("calculated", f"{n} benchmark fit", [r0["score"], *s["allocation"].values()],
                                 f"{r0['name']} (fit score {r0['score']:.2f})", {"calculation": "benchmark selection engine", "justification": r0["justification"]}, n)
                    recs.append({"text": f"{n}: consider {r0['name']} — {r0['justification']['why_selected']}", "evidence": [eid, ids[n]["alloc"]]})
                    for lim in r0["justification"].get("limitations", [])[:3]:
                        limits.append({"text": f"{n} benchmark: {lim}", "evidence": [eid]})
                limits.append({"text": f"{n}: no approved benchmark assignment yet — benchmark-relative figures are not reported.", "evidence": []})
                continue
            asg = b["assignment"]
            j = asg.justification or {}
            align = j.get("alignment") or {}
            eid_j = ev.add("calculated", f"{n} benchmark justification",
                           [asg.score or 0, *s["allocation"].values(), align.get("asset_class_weight"), align.get("geographic_fit")],
                           asg.benchmark.name, {"calculation": "benchmark selection engine", "status": asg.status,
                                                "analyst_rationale": asg.analyst_rationale}, n)
            if j.get("why_selected"):
                facts.append({"text": f"{n} is assessed against {asg.benchmark.name} ({asg.status}). {j['why_selected']}",
                              "evidence": [eid_j, ids[n]["alloc"]]})
            if "error" in b:
                limits.append({"text": f"{n}: benchmark analysis unavailable — {b['error']}", "evidence": [eid_j]})
                continue
            a = b["analysis"]
            per = a.get("period") or {}
            st = a["statistics"]
            srcs = "; ".join(f"{x['name']} via {x['provider']} (data to {x['last_obs']}{', SYNTHETIC' if x['synthetic'] else ''})" for x in a["data_sources"])
            eid = ev.add("calculated", f"{n} benchmark-relative performance",
                         [per.get("portfolio_return"), per.get("benchmark_return"), per.get("excess_return"), st.get("tracking_error"),
                          st.get("information_ratio"), st.get("beta"), a["series"]["observations"]],
                         f"portfolio {pct(per.get('portfolio_return'))}, {asg.benchmark.name} {pct(per.get('benchmark_return'))}, "
                         f"excess {pct(per.get('excess_return'))}; data: {srcs}",
                         {"calculation": "benchmark analysis", "data_sources": srcs}, n)
            if per.get("excess_return") is not None:
                calcs.append({"text": f"{n}: period return {pct(per['portfolio_return'])} vs {asg.benchmark.name} {pct(per['benchmark_return'])} "
                                      f"— excess return {pct(per['excess_return'])}. Data: {srcs}.", "evidence": [eid]})
                interp.append({"text": f"{n} {'outperformed' if per['excess_return'] > 0 else 'underperformed'} its approved benchmark "
                                       f"by {pct(abs(per['excess_return']))} over the period.", "evidence": [eid]})
            if st.get("tracking_error") is not None:
                calcs.append({"text": f"{n}: tracking error {pct(st['tracking_error'])}, information ratio "
                                      f"{st['information_ratio']:.2f}, beta {st['beta']:.2f} ({a['series']['observations']} months).",
                              "evidence": [eid]})
            for chk in a["consistency_checks"]:
                if chk["status"] in ("warning", "error"):
                    limits.append({"text": f"{n}: {chk['message']}", "evidence": [eid]})
    if intent in ("ic_summary", "which_better", "compare_reports"):
        recs.append({"text": "Analyst to confirm return methodologies with each manager before external distribution, and to review all "
                             "flagged limitations.", "evidence": []})
    assumptions.append({"text": "Only analyst-approved extracted data and approved benchmark datasets are used. No missing values were estimated.",
                        "evidence": []})
    return {"intent": intent, "question": question,
            "sections": {"source_facts": facts, "calculated_results": calcs, "interpretations": interp,
                         "assumptions": assumptions, "limitations": limits, "recommendations": recs},
            "evidence": ev.items, "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "review_required": True}


LLM_SYSTEM = ("You are an investment analyst assistant at a consulting firm. Write concise, Investment Committee-ready commentary "
              "using ONLY the evidence provided. Every statement must cite evidence IDs that support it, and every figure you write "
              "must appear in the cited evidence. Never compute new numbers, never invent data, never make causal claims beyond the "
              "evidence. Keep source facts, calculated results, interpretations, assumptions, limitations and recommendations separate.")

SECTION_SCHEMA = {"type": "array", "items": {"type": "object", "properties": {"text": {"type": "string"},
                                                                             "evidence": {"type": "array", "items": {"type": "string"}}},
                                             "required": ["text", "evidence"], "additionalProperties": False}}
LLM_SCHEMA = {"type": "object", "properties": {k: SECTION_SCHEMA for k in
                                               ("source_facts", "calculated_results", "interpretations", "assumptions", "limitations", "recommendations")},
              "required": ["source_facts", "calculated_results", "interpretations", "assumptions", "limitations", "recommendations"],
              "additionalProperties": False}


def answer(db: Session, question: str, ctx: dict) -> tuple[dict, str]:
    """Deterministic answer, optionally rephrased by the LLM. Returns (response, provider)."""
    base = compose(db, question, ctx)
    # self-check: the deterministic composer must also pass the grounding validator
    for sec, items in base["sections"].items():
        cited = [s for s in items if s["evidence"]]
        _, rej = validate_statements(cited, base["evidence"])
        if rej:
            base.setdefault("validation_warnings", []).extend(f"{sec}: {r['rejection']}" for r in rej)
    try:
        evidence_compact = {k: {kk: v[kk] for kk in ("label", "kind", "display", "portfolio", "source")} for k, v in base["evidence"].items()}
        user = (f"Question: {question}\n\nEvidence (JSON):\n{json.dumps(evidence_compact, default=str)[:60000]}\n\n"
                f"Draft analysis (JSON, already validated):\n{json.dumps(base['sections'], default=str)[:30000]}\n\n"
                "Rewrite the draft into clear Investment Committee language, keeping each statement's evidence IDs.")
        out = structured_call(db, LLM_SYSTEM, user, LLM_SCHEMA, purpose="insight")
    except LLMUnavailable as exc:
        base["llm"] = {"used": False, "reason": str(exc)}
        return base, "deterministic"
    rejected_all = []
    sections = {}
    for sec, items in out.items():
        no_cite = [s for s in items if not s.get("evidence")] if sec in ("assumptions", "limitations", "recommendations") else []
        cited = [s for s in items if s.get("evidence")]
        ok, rej = validate_statements(cited, base["evidence"])
        no_num = [s for s in no_cite if not any(ch.isdigit() for ch in s["text"])]
        sections[sec] = ok + no_num
        rejected_all += rej + [{**s, "rejection": "uncited statement containing figures"} for s in no_cite if s not in no_num]
    base["sections"] = sections
    base["llm"] = {"used": True, "rejected_statements": rejected_all}
    return base, "anthropic"
