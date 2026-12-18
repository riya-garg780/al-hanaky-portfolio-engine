"""PDF and Excel exports of approved analysis, and the downloadable reporting package (zip + manifest)."""
from __future__ import annotations

import datetime as dt
import io
import json
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import GeneratedReport, ReportingPackage
from ..storage import get_storage
from .excel_service import simple_xlsx


def pct(x):
    return "n/a" if x is None else f"{x * 100:.2f}%"


def fmtv(v, f):
    if v is None:
        return "n/a"
    if f == "pct":
        return pct(v)
    if f == "amount":
        return f"{v:,.0f}"
    if f == "count":
        return f"{v:,.0f}"
    return f"{v:,.3f}"


def analysis_workbook(comparison: dict, benchmark_results: list) -> bytes:
    names = comparison["portfolios"]
    sheets = {}
    for sec in ("performance", "allocation", "concentration", "risk"):
        rows = [["Metric"] + names + [f"Δ {n} vs {names[0]}" for n in names[1:]] + ["Explanation"]]
        for r in comparison["table"][sec]:
            rows.append([r["label"]] + [None if v is None else round(v, 8) for v in r["values"]] +
                        [None if d is None else round(d, 8) for d in r["differences_vs_first"]] + [r["explanation"]])
        sheets[sec.capitalize()] = rows
    drv = [["Comparison", "Component", "Effect"]]
    for d in comparison["drivers"]:
        if "total_difference" in d:
            for k, v in d["components"].items():
                drv.append([f"{d['portfolio_b']} vs {d['portfolio_a']}", k, v])
            drv.append([f"{d['portfolio_b']} vs {d['portfolio_a']}", d["residual_label"], d["residual"]])
            drv.append([f"{d['portfolio_b']} vs {d['portfolio_a']}", "Total difference", d["total_difference"]])
    sheets["Drivers"] = drv
    hold = [["Portfolio", "Security", "ISIN", "Asset class", "Sector", "Geography", "Currency", f"Market value ({comparison['base_currency']})", "Weight"]]
    for s in comparison["snapshots"]:
        for h in s["holdings"]:
            hold.append([s["portfolio"]["name"], h["name"], h["isin"], h["asset_class"], h["sector"], h["geography"], h["currency"],
                         h["market_value"], h["weight"]])
    sheets["Holdings"] = hold
    bm = [["Portfolio", "Benchmark", "Portfolio return", "Benchmark return", "Excess", "Tracking error", "Information ratio", "Beta", "Data sources"]]
    for s, b in zip(comparison["snapshots"], benchmark_results):
        if b:
            per, st = b.get("period") or {}, b["statistics"]
            bm.append([s["portfolio"]["name"], b["benchmark"]["name"], per.get("portfolio_return"), per.get("benchmark_return"),
                       per.get("excess_return"), st.get("tracking_error"), st.get("information_ratio"), st.get("beta"),
                       "; ".join(f"{d['name']} / {d['provider']} / to {d['last_obs']}{' SYNTHETIC' if d['synthetic'] else ''}" for d in b["data_sources"])])
    sheets["Benchmarks"] = bm
    sheets["Notes"] = [["Notes"]] + [[w] for w in comparison["warnings"]] + [[l] for l in comparison["limitations"]] + \
                      [[f"Return basis: {comparison['methodology_label']}"], [f"Generated {dt.datetime.now():%Y-%m-%d %H:%M}"]]
    return simple_xlsx(sheets)


def analysis_pdf(comparison: dict, benchmark_results: list, insight: dict | None, client: str, period: str, status: str) -> bytes:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    names = comparison["portfolios"]
    synthetic = any(s["source"]["is_synthetic"] for s in comparison["snapshots"])
    style = TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B3D5C")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                        ("ALIGN", (1, 1), (-1, -1), "RIGHT")])
    story = [Paragraph(f"{client} — Portfolio Review", ss["Title"]), Paragraph(f"Period: {period} | Status: {status} | Base currency: "
                                                                             f"{comparison['base_currency']}", ss["Normal"])]
    if synthetic:
        story.append(Paragraph("<b>SYNTHETIC TEST DATA — NOT CLIENT RESULTS</b>", ss["Normal"]))
    story.append(Paragraph(f"Return basis: {comparison['methodology_label']}", ss["Normal"]))
    for w in comparison["warnings"]:
        story.append(Paragraph(f"⚠ {w}", ss["Normal"]))
    for sec in ("performance", "allocation", "risk", "concentration"):
        story.append(Paragraph(sec.capitalize(), ss["Heading2"]))
        rows = [["Metric"] + names] + [[r["label"]] + [fmtv(v, r["format"]) for v in r["values"]] for r in comparison["table"][sec]]
        story.append(Table(rows, style=style, repeatRows=1))
    fig, ax = plt.subplots(figsize=(7, 3))
    arows = comparison["table"]["allocation"]
    cats = [r["label"].replace("Allocation: ", "") for r in arows]
    width = 0.8 / len(names)
    for i, n in enumerate(names):
        ax.bar([x + i * width for x in range(len(cats))], [r["values"][i] for r in arows], width, label=n)
    ax.set_xticks([x + width * (len(names) - 1) / 2 for x in range(len(cats))], cats, fontsize=7)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.legend(fontsize=7)
    ax.set_title("Asset allocation", fontsize=9)
    buf = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buf, format="png", dpi=150)
    plt.close(fig)
    buf.seek(0)
    story += [Spacer(1, 6), Image(buf, width=500, height=215)]
    story.append(PageBreak())
    story.append(Paragraph("Benchmark analysis", ss["Heading2"]))
    rows = [["Portfolio", "Benchmark", "Portfolio", "Benchmark", "Excess", "TE", "IR", "Data source"]]
    for s, b in zip(comparison["snapshots"], benchmark_results):
        if not b:
            rows.append([s["portfolio"]["name"], "not approved", "", "", "", "", "", ""])
            continue
        per, st = b.get("period") or {}, b["statistics"]
        rows.append([s["portfolio"]["name"], b["benchmark"]["name"][:40], pct(per.get("portfolio_return")), pct(per.get("benchmark_return")),
                     pct(per.get("excess_return")), pct(st.get("tracking_error")), "n/a" if st.get("information_ratio") is None else f"{st['information_ratio']:.2f}",
                     "; ".join(f"{d['provider']}{' SYNTH' if d['synthetic'] else ''}" for d in b["data_sources"])[:50]])
    story.append(Table(rows, style=style, repeatRows=1))
    story.append(Paragraph("Performance drivers", ss["Heading2"]))
    for d in comparison["drivers"]:
        if "total_difference" in d:
            story.append(Paragraph(f"{d['portfolio_b']} vs {d['portfolio_a']}: total {pct(d['total_difference'])}; " +
                                   "; ".join(f"{k.replace('_', ' ')} {pct(v)}" for k, v in d["components"].items()) +
                                   f"; residual {pct(d['residual'])}. {d['caveat']}", ss["Normal"]))
    if insight:
        story.append(Paragraph("Investment insights (reviewer-approved)", ss["Heading2"]))
        for label, key in (("Observations", "interpretations"), ("Recommendations", "recommendations"), ("Limitations", "limitations")):
            for i in (insight["sections"].get(key) or [])[:6]:
                story.append(Paragraph(f"<b>{label}:</b> {i['text']}", ss["Normal"]))
    story.append(Paragraph("Limitations", ss["Heading2"]))
    for l in comparison["limitations"]:
        story.append(Paragraph(l, ss["Normal"]))
    story.append(Paragraph("Sources: " + "; ".join(f"{s['source']['filename']} ({s['source']['report_date']})" for s in comparison["snapshots"]),
                           ss["Normal"]))
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24).build(story)
    return out.getvalue()


def package_zip(db: Session, pkg: ReportingPackage, only_published: bool = False) -> bytes:
    q = select(GeneratedReport).where(GeneratedReport.package_id == pkg.id, GeneratedReport.kind != "package_zip")
    if only_published:
        q = q.where(GeneratedReport.status == "published")
    reports = db.execute(q.order_by(GeneratedReport.kind, GeneratedReport.version)).scalars().all()
    latest: dict[str, GeneratedReport] = {}
    for r in reports:
        latest[r.kind] = r  # newest version of each kind
    buf = io.BytesIO()
    manifest = {"package": {"id": pkg.id, "name": pkg.name, "client": pkg.client.name, "period": pkg.period.label, "status": pkg.status,
                            "published_at": pkg.published_at.isoformat() if pkg.published_at else None},
                "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(), "files": []}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for r in latest.values():
            z.writestr(f"{r.kind}/{r.filename}", get_storage().get(r.storage_key))
            manifest["files"].append({"path": f"{r.kind}/{r.filename}", "title": r.title, "version": r.version, "status": r.status,
                                      "sha256": r.sha256})
        manifest["reconciliation"] = {k: v for k, v in (pkg.reconciliation or {}).items() if k != "checks"}
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
    return buf.getvalue()
