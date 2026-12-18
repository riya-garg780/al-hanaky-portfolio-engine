"""Generate SYNTHETIC development/test fixtures.

*** ALL DATA PRODUCED HERE IS SYNTHETIC — FOR DEVELOPMENT AND TESTING ONLY. ***
Bank names are used solely to exercise format detection; layouts are invented and do not reproduce
any real bank's statement. Numbers are generated, internally consistent, and fictional.

Usage:  python -m fixtures.generate [output_dir]
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import random
import sys
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

D = Decimal
OUT = Path(__file__).resolve().parent / "synthetic"
PERIOD_START, PERIOD_END = dt.date(2026, 7, 1), dt.date(2026, 9, 30)
CLIENT = "Synthetic Family Office Alpha"
BANNER = "SYNTHETIC TEST DATA - NOT A REAL STATEMENT - FOR DEVELOPMENT ONLY"


def q2(x) -> Decimal:
    return D(str(x)).quantize(D("0.01"), ROUND_HALF_UP)


def isin(prefix: str, body: str) -> str:
    base = (prefix + body)[:11]
    digits = "".join(str(int(c, 36)) for c in base)
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 0:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return base + str((10 - total % 10) % 10)


@dataclass
class Sec:
    name: str
    isin: str
    ticker: str
    asset_class: str
    sector: str
    country: str
    currency: str
    weight: float
    ret: float  # quarter return of the security, used for gains


@dataclass
class PortfolioData:
    bank: str
    account: str
    name: str
    currency: str
    opening: Decimal
    contributions: Decimal
    withdrawals: Decimal
    dividends: Decimal
    interest: Decimal
    fees: Decimal
    realized: Decimal
    closing: Decimal = D(0)
    change_in_value: Decimal = D(0)
    holdings: list[dict] = field(default_factory=list)
    allocation: dict[str, Decimal] = field(default_factory=dict)
    monthly: list[tuple[dt.date, Decimal, Decimal]] = field(default_factory=list)
    quarter_return: Decimal = D(0)
    bench_quarter: Decimal = D(0)
    transactions: list[tuple] = field(default_factory=list)


UNIVERSE = {
    "global_balanced": [
        Sec("Synthetic Global Tech Corp", isin("US", "SYN000001"), "SGTC", "Equities", "Information Technology", "United States", "USD", .14, .061),
        Sec("Synthetic Health Holdings", isin("US", "SYN000002"), "SHH", "Equities", "Health Care", "United States", "USD", .08, .022),
        Sec("Synthetic Euro Industrials AG", isin("DE", "SYN000003"), "SEIA", "Equities", "Industrials", "Germany", "USD", .07, .015),
        Sec("Synthetic Asia Consumer Ltd", isin("HK", "SYN000004"), "SACL", "Equities", "Consumer Discretionary", "Hong Kong", "USD", .06, -.031),
        Sec("Synthetic Japan Robotics KK", isin("JP", "SYN000005"), "SJRK", "Equities", "Industrials", "Japan", "USD", .05, .044),
        Sec("Synthetic US Treasury 4.25% 2031", isin("US", "SYN000006"), "SUST31", "Fixed Income", "Government", "United States", "USD", .18, .011),
        Sec("Synthetic Corp Bond 5.1% 2029", isin("XS", "SYN000007"), "SCB29", "Fixed Income", "Corporate", "Global", "USD", .12, .014),
        Sec("Synthetic Global Property REIT", isin("US", "SYN000008"), "SGPR", "Real Estate", "Real Estate", "United States", "USD", .06, -.012),
        Sec("Synthetic Private Equity Fund IV", isin("KY", "SYN000009"), "SPEF4", "Private Equity", "Diversified", "Global", "USD", .08, .025),
        Sec("Synthetic Absolute Return Fund", isin("IE", "SYN000010"), "SARF", "Alternatives", "Multi-Strategy", "Global", "USD", .06, .009),
        Sec("USD Cash & Deposits", isin("XS", "SYNCASH01"), "CASH", "Cash", "Cash", "United States", "USD", .10, .012),
    ],
    "us_growth": [
        Sec("Synthetic Global Tech Corp", isin("US", "SYN000001"), "SGTC", "Equities", "Information Technology", "United States", "USD", .22, .061),
        Sec("Synthetic Cloud Software Inc", isin("US", "SYN000011"), "SCSI", "Equities", "Information Technology", "United States", "USD", .16, .083),
        Sec("Synthetic Health Holdings", isin("US", "SYN000002"), "SHH", "Equities", "Health Care", "United States", "USD", .12, .022),
        Sec("Synthetic Consumer Brands Co", isin("US", "SYN000012"), "SCBC", "Equities", "Consumer Staples", "United States", "USD", .10, -.008),
        Sec("Synthetic Energy Partners", isin("US", "SYN000013"), "SENP", "Equities", "Energy", "United States", "USD", .08, -.044),
        Sec("Synthetic Financials Bancorp", isin("US", "SYN000014"), "SFBC", "Equities", "Financials", "United States", "USD", .10, .037),
        Sec("Synthetic US Treasury 4.25% 2031", isin("US", "SYN000006"), "SUST31", "Fixed Income", "Government", "United States", "USD", .12, .011),
        Sec("Synthetic Hedge Strategy Fund", isin("KY", "SYN000015"), "SHSF", "Alternatives", "Multi-Strategy", "Global", "USD", .05, .018),
        Sec("USD Cash & Deposits", isin("XS", "SYNCASH01"), "CASH", "Cash", "Cash", "United States", "USD", .05, .012),
    ],
    "gcc_income": [
        Sec("Synthetic Saudi Petrochem Co", isin("SA", "SYN000021"), "2SYN", "Equities", "Materials", "Saudi Arabia", "SAR", .14, .021),
        Sec("Synthetic Saudi National Bank", isin("SA", "SYN000022"), "1SYN", "Equities", "Financials", "Saudi Arabia", "SAR", .13, .034),
        Sec("Synthetic Riyadh Telecom", isin("SA", "SYN000023"), "7SYN", "Equities", "Communication Services", "Saudi Arabia", "SAR", .09, -.017),
        Sec("Synthetic UAE Logistics PJSC", isin("AE", "SYN000024"), "SULP", "Equities", "Industrials", "United Arab Emirates", "SAR", .06, .012),
        Sec("Synthetic Global Tech Corp", isin("US", "SYN000001"), "SGTC", "Equities", "Information Technology", "United States", "SAR", .05, .061),
        Sec("Synthetic KSA Sukuk 4.8% 2030", isin("SA", "SYN000025"), "SKS30", "Fixed Income", "Government", "Saudi Arabia", "SAR", .22, .012),
        Sec("Synthetic GCC Corp Sukuk 5.5% 2028", isin("XS", "SYN000026"), "SGCS28", "Fixed Income", "Corporate", "GCC", "SAR", .14, .015),
        Sec("Synthetic Riyadh Office REIT", isin("SA", "SYN000027"), "4SYN", "Real Estate", "Real Estate", "Saudi Arabia", "SAR", .07, .006),
        Sec("SAR Cash & Murabaha Deposits", isin("XS", "SYNCASH02"), "CASH", "Cash", "Cash", "Saudi Arabia", "SAR", .10, .013),
    ],
}


def build(bank, account, name, ccy, universe, opening, contrib, withdraw, div, intr, fees, realized, seed, bench_q) -> PortfolioData:
    rnd = random.Random(seed)
    p = PortfolioData(bank, account, name, ccy, q2(opening), q2(contrib), q2(withdraw), q2(div), q2(intr), q2(fees), q2(realized))
    secs = UNIVERSE[universe]
    gain = sum(D(str(s.weight)) * D(str(s.ret)) for s in secs) * p.opening
    p.change_in_value = q2(gain)
    income = p.dividends + p.interest
    p.closing = q2(p.opening + p.contributions - p.withdrawals + income + p.change_in_value - p.fees)
    # holdings sum exactly to closing
    running = D(0)
    for i, s in enumerate(secs):
        mv = q2(p.closing * D(str(s.weight))) if i < len(secs) - 1 else p.closing - running
        running += mv
        if s.asset_class == "Cash":
            qty, price = mv, D(1)
        elif s.asset_class == "Fixed Income":
            price = q2(D(str(rnd.uniform(94, 104))))
            qty = (mv / price * 100).quantize(D("1"))
            price = (mv / qty * 100).quantize(D("0.0001"))
        else:
            price = q2(D(str(rnd.uniform(20, 400))))
            qty = (mv / price).quantize(D("1"))
            price = (mv / qty).quantize(D("0.0001"))
        cost = q2(mv / (D(1) + D(str(s.ret)) + D(str(rnd.uniform(-0.05, 0.25))))) if s.asset_class != "Cash" else mv
        p.holdings.append({"name": s.name, "isin": s.isin, "ticker": s.ticker, "asset_class": s.asset_class, "sector": s.sector,
                           "country": s.country, "currency": s.currency, "quantity": qty, "price": price, "mv": mv,
                           "cost": cost, "unrealized": mv - cost, "weight": (mv / p.closing)})
        p.allocation[s.asset_class] = p.allocation.get(s.asset_class, D(0)) + mv
    # Modified Dietz with mid-period flows -> reported quarter return (chain of monthly)
    net_flow = p.contributions - p.withdrawals
    md = (p.closing - p.opening - net_flow) / (p.opening + net_flow / 2)
    m1, m2 = D(str(round(rnd.uniform(-0.01, 0.02), 4))), D(str(round(rnd.uniform(-0.01, 0.02), 4)))
    m3 = ((D(1) + md) / ((D(1) + m1) * (D(1) + m2)) - 1).quantize(D("0.0001"))
    p.quarter_return = ((1 + m1) * (1 + m2) * (1 + m3) - 1).quantize(D("0.0001"))
    hist = [D(str(round(rnd.gauss(0.006, 0.022), 4))) for _ in range(9)] + [m1, m2, m3]
    bh = [D(str(round(float(r) - rnd.gauss(0.0005, 0.006), 4))) for r in hist]
    b1, b2 = bh[-3], bh[-2]
    bh[-1] = ((D(1) + D(str(bench_q))) / ((1 + b1) * (1 + b2)) - 1).quantize(D("0.0001"))
    p.bench_quarter = ((1 + bh[-3]) * (1 + bh[-2]) * (1 + bh[-1]) - 1).quantize(D("0.0001"))
    month = dt.date(2025, 10, 31)
    for r, b in zip(hist, bh):
        p.monthly.append((month, r, b))
        nm = dt.date(month.year + (month.month == 12), month.month % 12 + 1, 28) + dt.timedelta(days=4)
        month = nm - dt.timedelta(days=nm.day)
    p.transactions = [
        (dt.date(2026, 7, 15), "Contribution", "Client capital contribution", p.contributions),
        (dt.date(2026, 8, 20), "Withdrawal", "Client distribution", -p.withdrawals),
        (dt.date(2026, 9, 30), "Fee", "Management fee Q3", -p.fees),
    ]
    return p


def all_portfolios() -> list[PortfolioData]:
    return [
        build("J.P. Morgan", "JPM-100245", "JPM Global Balanced", "USD", "global_balanced", 25_000_000, 1_500_000, 400_000,
              96_500, 118_250, 46_875, 210_400, 11, 0.0195),
        build("Citi Private Bank", "CITI-778812", "Citi US Growth", "USD", "us_growth", 18_000_000, 0, 750_000,
              54_300, 31_120, 52_100, 380_900, 22, 0.0287),
        build("Barclays", "BARC-55120", "Barclays GCC Income", "SAR", "gcc_income", 37_500_000, 2_000_000, 0,
              310_000, 265_500, 61_400, 95_000, 33, 0.0140),
    ]


def fmt(x: Decimal, nd=2) -> str:
    return f"{x:,.{nd}f}" if x >= 0 else f"({abs(x):,.{nd}f})"


def pct(x: Decimal) -> str:
    return f"{x * 100:.2f}%"


# ------------------------------------------------------------------ J.P. Morgan-style PDF (digital)
def jpm_pdf(p: PortfolioData, path: Path, drop_page: int | None = None) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    grid = TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                       ("FONTSIZE", (0, 0), (-1, -1), 8)])
    pages = []
    pages.append([Paragraph("J.P. Morgan Private Bank — Portfolio Statement", ss["Title"]),
                  Paragraph(BANNER, ss["Normal"]),
                  Paragraph(f"Prepared for: {CLIENT}", ss["Normal"]),
                  Paragraph(f"Account Number: {p.account}", ss["Normal"]),
                  Paragraph(f"Statement Period: {PERIOD_START:%d %b %Y} to {PERIOD_END:%d %b %Y}", ss["Normal"]),
                  Paragraph(f"As of: {PERIOD_END:%d %B %Y}", ss["Normal"]),
                  Paragraph(f"Base Currency: {p.currency}", ss["Normal"]), Spacer(1, 12),
                  Paragraph("Portfolio Summary", ss["Heading2"]),
                  Table([["Description", "This Period", "Year to Date"],
                         ["Beginning Market Value", fmt(p.opening), fmt(p.opening * D("0.93"))],
                         ["Contributions", fmt(p.contributions), fmt(p.contributions * 2)],
                         ["Withdrawals", fmt(-p.withdrawals), fmt(-p.withdrawals * 2)],
                         ["Dividends", fmt(p.dividends), fmt(p.dividends * 3)],
                         ["Interest Income", fmt(p.interest), fmt(p.interest * 3)],
                         ["Income Earned", fmt(p.dividends + p.interest), fmt((p.dividends + p.interest) * 3)],
                         ["Realized Gain/Loss", fmt(p.realized), fmt(p.realized * 2)],
                         ["Change in Investment Value", fmt(p.change_in_value), fmt(p.change_in_value * 2)],
                         ["Management Fees", fmt(-p.fees), fmt(-p.fees * 3)],
                         ["Ending Market Value", fmt(p.closing), fmt(p.closing)]], style=grid),
                  Spacer(1, 10), Paragraph("Performance", ss["Heading2"]),
                  Table([["Measure", "Quarter"], ["Net Return", pct(p.quarter_return)],
                         ["Benchmark Return", pct(p.bench_quarter)]], style=grid)])
    alloc_rows = [["Asset Class", "Market Value", "% of Portfolio"]] + \
                 [[k, fmt(v), pct(v / p.closing)] for k, v in p.allocation.items()] + [["Total", fmt(p.closing), "100.00%"]]
    hold = [["Security", "ISIN", "Asset Class", "Quantity", "Price", "Market Value", "Cost Basis", "Unrealized Gain/Loss", "% of Portfolio"]]
    for h in p.holdings:
        hold.append([h["name"][:28], h["isin"], h["asset_class"], fmt(h["quantity"], 0), fmt(h["price"], 4), fmt(h["mv"]),
                     fmt(h["cost"]), fmt(h["unrealized"]), pct(h["weight"])])
    hold.append(["Total", "", "", "", "", fmt(p.closing), "", "", "100.00%"])
    pages.append([Paragraph("Asset Allocation", ss["Heading2"]), Table(alloc_rows, style=grid), Spacer(1, 10),
                  Paragraph("Holdings", ss["Heading2"]), Table(hold, style=grid, repeatRows=1)])
    mrows = [["Month", "Portfolio Return", "Benchmark Return"]] + [[m.strftime("%b %Y"), pct(r), pct(b)] for m, r, b in p.monthly]
    txn = [["Date", "Type", "Description", "Amount"]] + [[d.strftime("%d %b %Y"), t, desc, fmt(a)] for d, t, desc, a in p.transactions]
    pages.append([Paragraph("Monthly Performance History", ss["Heading2"]), Table(mrows, style=grid), Spacer(1, 10),
                  Paragraph("Transaction Activity", ss["Heading2"]), Table(txn, style=grid)])
    total = len(pages)
    story = []
    for i, content in enumerate(pages, 1):
        if drop_page == i:
            continue
        story += content + [Spacer(1, 8), Paragraph(f"Page {i} of {total} — {BANNER}", ss["Normal"])]
        if i < total:
            story.append(PageBreak())
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=24, rightMargin=24).build(story)


# ------------------------------------------------------------------ Citi-style XLSX (different terminology)
def citi_xlsx(p: PortfolioData, path: Path) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Account Overview"
    rows = [["Citi Private Bank"], [BANNER], ["Client Name:", CLIENT], ["Portfolio No:", p.account],
            ["Valuation Date:", PERIOD_END.strftime("%d/%m/%Y")],
            ["Reporting Period:", f"{PERIOD_START:%d/%m/%Y} to {PERIOD_END:%d/%m/%Y}"], ["Reporting Currency:", p.currency], [],
            ["Item", "Current Quarter"],
            ["Opening Net Assets", float(p.opening)], ["Net Additions", float(p.contributions)],
            ["Redemptions", float(-p.withdrawals)], ["Dividends Received", float(p.dividends)],
            ["Coupons Received", float(p.interest)], ["Realised Gains", float(p.realized)],
            ["Market Movement", float(p.change_in_value)], ["Advisory Fees", float(-p.fees)],
            ["Closing Net Assets", float(p.closing)], ["Performance (Gross)", float(p.quarter_return + p.fees / p.opening)],
            ["Return Net of Fees", float(p.quarter_return)], ["Reference Index Return", float(p.bench_quarter)]]
    for r in rows:
        ws.append(r)
    for r in ws.iter_rows(min_row=19, max_row=21, min_col=2, max_col=2):
        for c in r:
            c.number_format = "0.00%"
    pos = wb.create_sheet("Positions")
    pos.append(["Description", "ISIN", "Symbol", "Asset Type", "Sector", "Country", "Ccy", "Units", "Unit Price",
                "Market Value", "Book Cost", "Unrealized Capital Appreciation", "Weight %"])
    for h in p.holdings:
        pos.append([h["name"], h["isin"], h["ticker"], {"Equities": "Equity", "Fixed Income": "Bonds", "Cash": "Cash & Equivalents",
                                                        "Alternatives": "Hedge Funds"}.get(h["asset_class"], h["asset_class"]),
                    h["sector"], h["country"], h["currency"], float(h["quantity"]), float(h["price"]), float(h["mv"]),
                    float(h["cost"]), float(h["unrealized"]), float(h["weight"])])
    pos.append(["Total", None, None, None, None, None, None, None, None, float(p.closing)])
    al = wb.create_sheet("Allocation")
    al.append(["Asset Allocation", "Value", "Weight %"])
    for k, v in p.allocation.items():
        al.append([k, float(v), float(v / p.closing)])
    perf = wb.create_sheet("Performance History")
    perf.append(["Month", "Portfolio Return", "Benchmark Return"])
    for m, r, b in p.monthly:
        perf.append([m.strftime("%Y-%m"), float(r), float(b)])
    wb.save(path)


# ------------------------------------------------------------------ Barclays-style CSV (blocks)
def barclays_csv(p: PortfolioData, path: Path) -> None:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Barclays Wealth - Valuation Report"])
    w.writerow([BANNER])
    w.writerow(["Account Holder:", CLIENT])
    w.writerow(["Account No:", p.account])
    w.writerow(["Period:", f"{PERIOD_START:%Y-%m-%d} to {PERIOD_END:%Y-%m-%d}"])
    w.writerow(["Valuation Currency:", p.currency])
    w.writerow([])
    w.writerow(["Summary", "Amount"])
    for k, v in [("Opening Balance", p.opening), ("Deposits", p.contributions), ("Withdrawals", -p.withdrawals),
                 ("Dividend Income", p.dividends), ("Coupon Income", p.interest), ("Realized P&L", p.realized),
                 ("Capital Appreciation", p.change_in_value), ("Portfolio Management Fees", -p.fees),
                 ("Closing Balance", p.closing), ("Net Performance", pct(p.quarter_return)),
                 ("Benchmark Performance", pct(p.bench_quarter))]:
        w.writerow([k, fmt(v) if isinstance(v, Decimal) else v])
    w.writerow([])
    w.writerow(["Instrument", "ISIN", "Asset Category", "Region", "Currency", "Nominal", "Price", "Valuation", "Unrealised P&L"])
    for h in p.holdings:
        w.writerow([h["name"], h["isin"], h["asset_class"], h["country"], h["currency"], fmt(h["quantity"], 0),
                    fmt(h["price"], 4), fmt(h["mv"]), fmt(h["unrealized"])])
    w.writerow(["Total", "", "", "", "", "", "", fmt(p.closing), ""])
    path.write_text(buf.getvalue())


# ------------------------------------------------------------------ scanned PDF / screenshot (image-only)
def summary_image(p: PortfolioData, width=1700):
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 30)
    except OSError:
        font = ImageFont.load_default()
    lines = ["J.P. Morgan Private Bank - Portfolio Statement", BANNER, f"Prepared for: {CLIENT}",
             f"Account Number: {p.account}", f"Statement Period: {PERIOD_START:%d %b %Y} to {PERIOD_END:%d %b %Y}",
             f"As of: {PERIOD_END:%d %B %Y}", f"Base Currency: {p.currency}", "", "Portfolio Summary",
             f"Beginning Market Value    {fmt(p.opening)}", f"Contributions    {fmt(p.contributions)}",
             f"Withdrawals    {fmt(-p.withdrawals)}", f"Income Earned    {fmt(p.dividends + p.interest)}",
             f"Change in Investment Value    {fmt(p.change_in_value)}", f"Management Fees    {fmt(-p.fees)}",
             f"Ending Market Value    {fmt(p.closing)}", f"Net Return    {pct(p.quarter_return)}"]
    img = Image.new("RGB", (width, 60 + 48 * len(lines)), "white")
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        d.text((60, 30 + i * 48), ln, fill="black", font=font)
    return img


def scanned_pdf(p: PortfolioData, path: Path) -> None:
    img = summary_image(p)
    img = img.rotate(0.4, expand=True, fillcolor="white")  # slight skew like a scan
    img.save(path, "PDF", resolution=200)


# ------------------------------------------------------------------ Excel reporting template
def excel_template(ports: list[PortfolioData], path: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.workbook.defined_name import DefinedName

    wb = Workbook()
    hdr_fill = PatternFill("solid", fgColor="0B3D5C")
    hdr_font = Font(color="FFFFFF", bold=True)
    thin = Side(style="thin", color="999999")
    num = '#,##0.00;(#,##0.00)'
    cover = wb.active
    cover.title = "Cover"
    cover["A1"] = "Quarterly Investment Report"
    cover["A1"].font = Font(size=16, bold=True)
    cover["A2"] = "SYNTHETIC TEMPLATE - development only"
    cover["A3"], cover["B3"] = "Client", CLIENT
    cover["A4"], cover["B4"] = "Report Date", None
    cover["B4"].number_format = "dd mmm yyyy"
    cover["A5"], cover["B5"] = "Prepared by", "Preferred Square"
    wb.defined_names["ReportDate"] = DefinedName("ReportDate", attr_text="Cover!$B$4")
    wb.defined_names["ClientName"] = DefinedName("ClientName", attr_text="Cover!$B$3")

    s = wb.create_sheet("Summary")
    s["A1"] = "Portfolio Summary (local reporting currency)"
    s["A1"].font = Font(size=13, bold=True)
    s.append([])
    s.append(["Line Item"] + [p.name for p in ports] + ["Total (mixed ccy - see FX)"])
    for c in s[3]:
        c.fill, c.font = hdr_fill, hdr_font
    labels = ["Opening Value", "Contributions", "Withdrawals", "Dividend Income", "Interest Income", "Change in Market Value",
              "Management Fees", "Closing Value", "Reported Closing Value", "Difference"]
    for i, lab in enumerate(labels, start=4):
        s.cell(row=i, column=1, value=lab)
    n = len(ports)
    for j in range(n):
        col = chr(ord("B") + j)
        s[f"{col}11"] = f"={col}4+{col}5-{col}6+{col}7+{col}8+{col}9-{col}10"
        s[f"{col}13"] = f"={col}11-{col}12"
    tcol = chr(ord("B") + n)
    for r in range(4, 14):
        s[f"{tcol}{r}"] = f"=SUM(B{r}:{chr(ord('B') + n - 1)}{r})"
        for j in range(n + 1):
            c = s.cell(row=r, column=2 + j)
            c.number_format = num
            c.border = Border(top=thin, bottom=thin)
    s["A11"].font = Font(bold=True)
    s["A15"], s["A16"] = "Quarter Return (reported)", "Benchmark Return (reported)"
    s["A17"] = "Excess Return"
    for j in range(n):
        col = chr(ord("B") + j)
        s[f"{col}17"] = f"={col}15-{col}16"
        for r in (15, 16, 17):
            s[f"{col}{r}"].number_format = "0.00%"
    s.column_dimensions["A"].width = 32
    for j in range(n + 1):
        s.column_dimensions[chr(ord("B") + j)].width = 22

    a = wb.create_sheet("Allocation")
    a.append(["Asset Class"] + [p.name for p in ports] + ["Total"])
    for c in a[1]:
        c.fill, c.font = hdr_fill, hdr_font
    classes = ["Equities", "Fixed Income", "Cash", "Real Estate", "Private Equity", "Alternatives"]
    for i, cl in enumerate(classes, start=2):
        a.cell(row=i, column=1, value=cl)
        a[f"{chr(ord('B') + n)}{i}"] = f"=SUM(B{i}:{chr(ord('B') + n - 1)}{i})"
    tr = len(classes) + 2
    a.cell(row=tr, column=1, value="Total").font = Font(bold=True)
    for j in range(n + 1):
        col = chr(ord("B") + j)
        a[f"{col}{tr}"] = f"=SUM({col}2:{col}{tr - 1})"
        for r in range(2, tr + 1):
            a[f"{col}{r}"].number_format = num
    chart = BarChart()
    chart.title = "Asset Allocation by Portfolio"
    chart.add_data(Reference(a, min_col=2, max_col=1 + n, min_row=1, max_row=tr - 1), titles_from_data=True)
    chart.set_categories(Reference(a, min_col=1, min_row=2, max_row=tr - 1))
    a.add_chart(chart, "H2")
    a.column_dimensions["A"].width = 20

    h = wb.create_sheet("Holdings - JPM")
    h["A1"] = f"Holdings — {ports[0].name}"
    h.append([])
    h.append(["Security", "ISIN", "Asset Class", "Market Value", "Weight"])
    for c in h[3]:
        c.fill, c.font = hdr_fill, hdr_font
    for r in range(4, 34):
        h[f"E{r}"] = f'=IF(D{r}="","",D{r}/SUM($D$4:$D$33))'
        h[f"E{r}"].number_format = "0.00%"
        h[f"D{r}"].number_format = num
    h["C35"], h["D35"] = "Total", "=SUM(D4:D33)"
    h["D35"].number_format = num
    h.column_dimensions["A"].width = 36
    h.column_dimensions["B"].width = 16
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                c.alignment = Alignment(vertical="center")
    wb.save(path)


# ------------------------------------------------------------------ benchmark data (synthetic, monthly levels)
BENCH_PARAMS = {
    "SP500": (0.009, 0.042), "MSCI_WORLD": (0.007, 0.038), "MSCI_ACWI": (0.0068, 0.037), "MSCI_EM": (0.005, 0.048),
    "TASI": (0.004, 0.045), "BBG_US_AGG": (0.0025, 0.012), "BBG_GLOBAL_AGG": (0.002, 0.014), "USD_CASH_3M": (0.0035, 0.0003),
}


def benchmark_csv(path: Path, seed=7) -> None:
    rnd = random.Random(seed)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["# SYNTHETIC BENCHMARK DATA - NOT REAL INDEX VALUES - DEVELOPMENT ONLY"])
    w.writerow(["date", "benchmark_code", "level"])
    for code, (mu, sigma) in BENCH_PARAMS.items():
        level = 1000.0
        d = dt.date(2024, 9, 30)
        w.writerow([d.isoformat(), code, f"{level:.4f}"])
        for _ in range(24):
            nm = dt.date(d.year + (d.month == 12), d.month % 12 + 1, 28) + dt.timedelta(days=4)
            d = nm - dt.timedelta(days=nm.day)
            level *= 1 + rnd.gauss(mu, sigma)
            w.writerow([d.isoformat(), code, f"{level:.4f}"])
    path.write_text(buf.getvalue())


def fx_csv(path: Path) -> None:
    rows = ["# SYNTHETIC FX RATES - DEVELOPMENT ONLY (SAR peg approximated)", "date,base,quote,rate"]
    for d in ["2026-06-30", "2026-07-31", "2026-08-31", "2026-09-30"]:
        rows.append(f"{d},USD,SAR,3.7500")
        rows.append(f"{d},USD,EUR,0.9200")
    path.write_text("\n".join(rows) + "\n")


def main(out: Path = OUT) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    ports = all_portfolios()
    files = {
        "jpm_pdf": out / "SYNTHETIC_JPM_Statement_Q3_2026.pdf",
        "citi_xlsx": out / "SYNTHETIC_Citi_Account_Overview_Q3_2026.xlsx",
        "barclays_csv": out / "SYNTHETIC_Barclays_Valuation_Q3_2026.csv",
        "scanned_pdf": out / "SYNTHETIC_JPM_Scanned_Summary_Q3_2026.pdf",
        "screenshot_png": out / "SYNTHETIC_JPM_Summary_Screenshot.png",
        "missing_page_pdf": out / "SYNTHETIC_JPM_Statement_MISSING_PAGE.pdf",
        "template_xlsx": out / "SYNTHETIC_Alpha_Quarterly_Template.xlsx",
        "benchmarks_csv": out / "SYNTHETIC_benchmark_levels.csv",
        "fx_csv": out / "SYNTHETIC_fx_rates.csv",
    }
    jpm_pdf(ports[0], files["jpm_pdf"])
    jpm_pdf(ports[0], files["missing_page_pdf"], drop_page=2)
    citi_xlsx(ports[1], files["citi_xlsx"])
    barclays_csv(ports[2], files["barclays_csv"])
    scanned_pdf(ports[0], files["scanned_pdf"])
    summary_image(ports[0]).save(files["screenshot_png"])
    excel_template(ports, files["template_xlsx"])
    benchmark_csv(files["benchmarks_csv"])
    fx_csv(files["fx_csv"])
    return files


if __name__ == "__main__":
    for k, v in main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT).items():
        print(f"{k}: {v}")
