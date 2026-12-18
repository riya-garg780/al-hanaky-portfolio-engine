"""Editable PowerPoint generation (python-pptx). Charts are native PowerPoint charts (editable data);
tables are native tables. Only approved calculated figures are passed in by the caller."""
from __future__ import annotations

import datetime as dt
import io

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

SLIDES = {
    "overview": "Portfolio Comparison Overview",
    "performance": "Portfolio Performance Comparison",
    "allocation": "Asset Allocation Comparison",
    "benchmark": "Benchmark Performance Analysis",
    "risk": "Risk and Concentration Analysis",
    "drivers": "Key Performance Drivers",
    "insights": "Investment Insights and Conclusions",
}
DEFAULT_ORDER = list(SLIDES)
PALETTE = ["0B3D5C", "2E86AB", "A23B72", "F18F01", "6A994E", "8D99AE"]


def _rgb(h: str) -> RGBColor:
    return RGBColor.from_string(h.lstrip("#").upper())


def pct(x):
    return "n/a" if x is None else f"{x * 100:.2f}%"


def num(x, d=0):
    return "n/a" if x is None else f"{x:,.{d}f}"


class Deck:
    def __init__(self, template: bytes | None, brand: str, client: str, period: str, footer_sources: str, status: str, synthetic: bool):
        self.prs = Presentation(io.BytesIO(template)) if template else Presentation()
        if template:
            # keep masters/layouts/theme from the client template; drop its example slides
            sldIdLst = self.prs.slides._sldIdLst
            for sldId in list(sldIdLst):
                self.prs.part.drop_rel(sldId.rId)
                sldIdLst.remove(sldId)
        else:
            self.prs.slide_width, self.prs.slide_height = Inches(13.333), Inches(7.5)
        self.brand, self.client, self.period = brand, client, period
        self.footer, self.status, self.synthetic = footer_sources, status, synthetic
        self.W, self.H = self.prs.slide_width, self.prs.slide_height

    def _layout(self):
        for name in ("Title Only", "Blank"):
            for l in self.prs.slide_layouts:
                if l.name == name:
                    return l
        return self.prs.slide_layouts[min(5, len(self.prs.slide_layouts) - 1)]

    def text(self, slide, x, y, w, h, text, size=12, bold=False, color="222222", align=None):
        tb = slide.shapes.add_textbox(x, y, w, h)
        tf = tb.text_frame
        tf.word_wrap = True
        lines = text if isinstance(text, list) else [text]
        for i, ln in enumerate(lines):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.text = ln
            p.font.size, p.font.bold = Pt(size), bold
            p.font.color.rgb = _rgb(color)
            if align:
                p.alignment = align
        return tb

    def slide(self, title: str):
        s = self.prs.slides.add_slide(self._layout())
        if s.shapes.title is not None:
            s.shapes.title.text = title
            s.shapes.title.text_frame.paragraphs[0].font.size = Pt(26)
            s.shapes.title.text_frame.paragraphs[0].font.color.rgb = _rgb(self.brand)
        else:
            self.text(s, Inches(0.5), Inches(0.3), self.W - Inches(1), Inches(0.8), title, 26, True, self.brand)
        bar = s.shapes.add_shape(1, 0, self.H - Inches(0.55), self.W, Inches(0.04))
        bar.fill.solid()
        bar.fill.fore_color.rgb = _rgb(self.brand)
        bar.line.fill.background()
        note = f"{self.client} | {self.period} | {self.status}" + (" | SYNTHETIC TEST DATA — NOT CLIENT RESULTS" if self.synthetic else "")
        self.text(s, Inches(0.4), self.H - Inches(0.5), self.W - Inches(0.8), Inches(0.25), note, 9, False, "555555")
        self.text(s, Inches(0.4), self.H - Inches(0.3), self.W - Inches(0.8), Inches(0.25), f"Sources: {self.footer}", 7, False, "777777")
        return s

    def table(self, slide, rows: list[list[str]], x, y, w, h, font=10, col_widths: list[float] | None = None):
        nr, nc = len(rows), len(rows[0])
        t = slide.shapes.add_table(nr, nc, x, y, w, h).table
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                cell = t.cell(i, j)
                cell.text = "" if v is None else str(v)
                para = cell.text_frame.paragraphs[0]
                para.font.size = Pt(font)
                if j > 0:
                    para.alignment = PP_ALIGN.RIGHT
                if i == 0:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = _rgb(self.brand)
                    para.font.color.rgb = RGBColor(255, 255, 255)
                    para.font.bold = True
        if col_widths:
            tot = sum(col_widths)
            for j, cw in enumerate(col_widths):
                t.columns[j].width = Emu(int(w * cw / tot))
        return t

    def chart(self, slide, kind, categories, series: list[tuple[str, list]], x, y, w, h, title=None, pct_axis=True, legend=True):
        cd = CategoryChartData()
        cd.categories = categories
        for name, vals in series:
            cd.add_series(name, [None if v is None else v for v in vals])
        gf = slide.shapes.add_chart(kind, x, y, w, h, cd)
        ch = gf.chart
        ch.has_legend = legend and len(series) > 1
        if ch.has_legend:
            ch.legend.position = XL_LEGEND_POSITION.BOTTOM
            ch.legend.include_in_layout = False
        if title:
            ch.has_title = True
            ch.chart_title.text_frame.text = title
            ch.chart_title.text_frame.paragraphs[0].font.size = Pt(12)
        try:
            if pct_axis:
                ch.value_axis.tick_labels.number_format = "0.0%"
                ch.value_axis.tick_labels.number_format_is_linked = False
            ch.value_axis.has_major_gridlines = True
            ch.value_axis.tick_labels.font.size = Pt(9)
            ch.category_axis.tick_labels.font.size = Pt(9)
            # keep category labels clear of negative bars
            ch.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        except (AttributeError, ValueError):
            pass
        for i, s in enumerate(ch.series):
            try:
                s.format.fill.solid()
                s.format.fill.fore_color.rgb = _rgb(PALETTE[i % len(PALETTE)] if i else self.brand)
            except (AttributeError, TypeError):
                pass
        return ch

    def bytes(self) -> bytes:
        buf = io.BytesIO()
        self.prs.save(buf)
        return buf.getvalue()


def build_deck(*, comparison: dict, benchmark_results: list[dict | None], insight: dict | None, client_name: str, brand_color: str,
               period_label: str, sections: list[str] | None, include_benchmark: bool, template: bytes | None, status: str) -> bytes:
    snaps = comparison["snapshots"]
    names = [s["portfolio"]["name"] for s in snaps]
    ccy = comparison["base_currency"]
    synthetic = any(s["source"]["is_synthetic"] for s in snaps) or any(
        any(src.get("synthetic") for src in (b or {}).get("data_sources", [])) for b in benchmark_results if b)
    sources = "; ".join(f"{s['source']['filename']} ({s['source']['report_date']})" for s in snaps)
    deck = Deck(template, brand_color, client_name, period_label, sources + "; calculations: Al Hanaky Portfolio Engine", status, synthetic)
    order = [s for s in (sections or DEFAULT_ORDER) if s in SLIDES]
    if not include_benchmark:
        order = [s for s in order if s != "benchmark"]
    W, H = deck.W, deck.H
    L, T, CW = Inches(0.5), Inches(1.3), W - Inches(1.0)
    # title slide
    t = deck.prs.slides.add_slide(deck.prs.slide_layouts[0] if template else deck._layout())
    if t.shapes.title is not None:
        t.shapes.title.text = f"{client_name}\nPortfolio Review — {period_label}"
    else:
        deck.text(t, L, Inches(2.3), CW, Inches(1.5), [client_name, f"Portfolio Review — {period_label}"], 32, True, brand_color)
    deck.text(t, L, Inches(4.3), CW, Inches(1.2), [f"Portfolios: {', '.join(names)}", f"Base currency: {ccy} | Prepared {dt.date.today():%d %B %Y}",
                                                   f"Status: {status}" + (" | SYNTHETIC TEST DATA — NOT CLIENT RESULTS" if synthetic else "")], 14)
    perf = {r["metric"]: r for r in comparison["table"]["performance"]}
    for sec in order:
        s = deck.slide(SLIDES[sec])
        if sec == "overview":
            rows = [["Portfolio", "Manager", "Account", f"Value ({ccy})", "Period return", "Holdings", "Report date"]]
            for sn in snaps:
                rows.append([sn["portfolio"]["name"], sn["portfolio"]["manager"] or "", sn["portfolio"]["account"] or "",
                             num(sn["performance"]["total_value"]), pct(sn["performance"].get(_key(comparison))),
                             str(sn["concentration"]["holding_count"]), sn["source"]["report_date"]])
            deck.table(s, rows, L, T, CW, Inches(0.4) * len(rows), 11, [2.2, 1.6, 1.3, 1.5, 1.1, 0.8, 1.1])
            bullets = [f"Return basis: {comparison['methodology_label']}"] + [f"⚠ {w}" for w in comparison["warnings"][:3]]
            deck.text(s, L, T + Inches(0.45) * len(rows) + Inches(0.3), CW, Inches(2), bullets, 11)
        elif sec == "performance":
            keys = [k for k in ("twr_reported", "mwr_period", "modified_dietz") if k in perf and any(v is not None for v in perf[k]["values"])]
            deck.chart(s, XL_CHART_TYPE.COLUMN_CLUSTERED, [perf[k]["label"].split(" (")[0] for k in keys],
                       [(n, [perf[k]["values"][i] for k in keys]) for i, n in enumerate(names)], L, T, Inches(6.3), Inches(4.8), "Period returns")
            rows = [["Metric"] + names]
            for k in ("total_value", "absolute_return", "investment_income", "capital_appreciation", "fees", "fee_drag", "annualized_return", "cumulative_return"):
                r = perf.get(k)
                if r:
                    rows.append([r["label"]] + [num(v) if r["format"] == "amount" else pct(v) for v in r["values"]])
            deck.table(s, rows, Inches(7.0), T, W - Inches(7.5), Inches(0.33) * len(rows), 9, [2.6] + [1.3] * len(names))
        elif sec == "allocation":
            arows = comparison["table"]["allocation"]
            cats = [r["label"].replace("Allocation: ", "") for r in arows]
            deck.chart(s, XL_CHART_TYPE.BAR_CLUSTERED, cats, [(n, [r["values"][i] for r in arows]) for i, n in enumerate(names)],
                       L, T, Inches(6.3), Inches(4.8), "Asset allocation (% of portfolio)")
            rows = [["Asset class"] + names] + [[c] + [pct(v) for v in r["values"]] for c, r in zip(cats, arows)]
            deck.table(s, rows, Inches(7.0), T, W - Inches(7.5), Inches(0.35) * len(rows), 10)
        elif sec == "benchmark":
            rows = [["Portfolio", "Benchmark", "Portfolio return", "Benchmark return", "Excess", "Tracking error", "Info. ratio", "Data"]]
            line = None
            for sn, b in zip(snaps, benchmark_results):
                if not b:
                    rows.append([sn["portfolio"]["name"], "No approved benchmark", "", "", "", "", "", ""])
                    continue
                per = b.get("period") or {}
                st = b["statistics"]
                rows.append([sn["portfolio"]["name"], b["benchmark"]["name"], pct(per.get("portfolio_return")), pct(per.get("benchmark_return")),
                             pct(per.get("excess_return")), pct(st.get("tracking_error")),
                             "n/a" if st.get("information_ratio") is None else f"{st['information_ratio']:.2f}",
                             ", ".join(f"{d['provider']} to {d['last_obs']}{' (SYNTHETIC)' if d['synthetic'] else ''}" for d in b["data_sources"])[:80]])
                if line is None and b["series"]["monthly"]:
                    line = (sn["portfolio"]["name"], b)
            deck.table(s, rows, L, T, CW, Inches(0.38) * len(rows), 9, [1.8, 2.2, 1, 1, 0.9, 0.9, 0.8, 2.4])
            if line:
                m = line[1]["series"]["monthly"]
                cum_p, cum_b, cp, cb = [], [], 1.0, 1.0
                for x in m:
                    cp *= 1 + x["portfolio"]
                    cb *= 1 + x["benchmark"]
                    cum_p.append(cp - 1)
                    cum_b.append(cb - 1)
                deck.chart(s, XL_CHART_TYPE.LINE_MARKERS, [x["date"][:7] for x in m], [(line[0], cum_p), (line[1]["benchmark"]["name"], cum_b)],
                           L, T + Inches(0.4) * len(rows) + Inches(0.2), CW, Inches(5.6) - Inches(0.4) * len(rows) - Inches(0.2),
                           "Cumulative return vs benchmark")
        elif sec == "risk":
            rrows = comparison["table"]["risk"] + comparison["table"]["concentration"]
            rows = [["Measure"] + names]
            for r in rrows:
                rows.append([r["label"]] + [pct(v) if r["format"] == "pct" else ("n/a" if v is None else f"{v:,.2f}" if r["format"] == "ratio" else f"{v:,.0f}")
                                            for v in r["values"]])
            deck.table(s, rows, L, T, Inches(6.6), Inches(0.32) * len(rows), 9, [2.8] + [1.2] * len(names))
            top = snaps[0]["top_holdings"][:10]
            deck.chart(s, XL_CHART_TYPE.BAR_CLUSTERED, [h["name"][:28] for h in top][::-1], [("Weight", [h["weight"] for h in top][::-1])],
                       Inches(7.3), T, W - Inches(7.8), Inches(4.8), f"Top holdings — {names[0]}", legend=False)
            rel = ", ".join(f"{sn['portfolio']['name']}: {sn['risk']['observations']} obs ({sn['risk']['reliability']})" for sn in snaps)
            deck.text(s, L, T + Inches(0.33) * len(rows) + Inches(0.15), Inches(6.6), Inches(0.8), [f"Risk data: {rel}"], 9, color="555555")
        elif sec == "drivers":
            y = T
            for d in comparison["drivers"]:
                if "total_difference" not in d:
                    deck.text(s, L, y, CW, Inches(0.5), d.get("note", ""), 11)
                    y += Inches(0.6)
                    continue
                cats = [k.replace("_", " ").capitalize() for k in d["components"]] + ["Selection & other (residual)", "Total difference"]
                vals = list(d["components"].values()) + [d["residual"], d["total_difference"]]
                hh = Inches(2.6) if len(comparison["drivers"]) > 1 else Inches(4.0)
                deck.chart(s, XL_CHART_TYPE.BAR_CLUSTERED, cats, [("Effect", vals)], L, y, Inches(7.5), hh,
                           f"{d['portfolio_b']} vs {d['portfolio_a']} ({pct(d['total_difference'])})", legend=False)
                deck.text(s, Inches(8.2), y, W - Inches(8.7), hh, (d.get("notes") or [])[:3], 9, color="444444")
                y += hh + Inches(0.1)
            deck.text(s, L, H - Inches(1.05), CW, Inches(0.45),
                      "Effects are arithmetic decompositions of measured data — not causal claims. The residual includes security selection, "
                      "unmeasured asset classes and methodology differences.", 9, color="666666")
        elif sec == "insights":
            if not insight:
                deck.text(s, L, T, CW, Inches(1.5), ["No reviewer-approved investment insight is attached to this package.",
                                                     "Approve an insight in 'AI Investment Insights' and regenerate the presentation."], 14)
                continue
            secs = insight["sections"]
            lines = []
            for label, key in (("Key observations", "interpretations"), ("Recommendations (for committee consideration)", "recommendations"),
                               ("Limitations", "limitations")):
                items = secs.get(key) or []
                if items:
                    lines.append(label.upper())
                    lines += [f"• {i['text']}" + (f"  [{', '.join(i['evidence'])}]" if i.get("evidence") else "") for i in items[:5]]
            deck.text(s, L, T, CW, H - T - Inches(0.8), lines, 11)
    return deck.bytes()


def _key(comparison):
    return {"reported": "twr_reported", "calculated_mwr": "mwr_period", "modified_dietz": "modified_dietz"}[comparison["methodology"]]
