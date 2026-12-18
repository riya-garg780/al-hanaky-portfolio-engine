"""Turn DocumentContent into identified, source-traced financial items.

No value is ever invented: if something cannot be parsed it is recorded with value=None and an issue.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from ...catalog import HOLDING_COLUMNS, ISO_CURRENCIES, MANAGER_PROFILES, REPORT_TYPE_KEYWORDS
from ..normalize import (
    classify_asset_class,
    classify_geography,
    isin_is_valid,
    normalize_currency,
    normalize_isin,
    normalize_label,
    normalize_ticker,
    parse_date,
    parse_month,
    parse_number,
    parse_percent,
)
from .readers import Cell, DocumentContent, Page, Table

ISIN_RE = re.compile(r"\b([A-Z]{2}[A-Z0-9]{9}\d)\b")
NUM_TOKEN = r"\(?[-+]?(?:[A-Z]{3}\s?|[$€£])?\d[\d,]*(?:\.\d+)?\)?%?"
KV_LINE = re.compile(rf"^(?P<label>[A-Za-z][A-Za-z0-9 &/\-\(\)\.,'’]{{2,80}}?)\s*[:]?\s+(?P<value>{NUM_TOKEN})(?P<rest>(?:\s+{NUM_TOKEN})*)\s*$")
PAGE_OF = re.compile(r"page\s+(\d+)\s+of\s+(\d+)", re.I)
SKIP_LABEL = re.compile(r"^(page|tel|phone|fax|account|acct|isin|ref|date|as of|as at|period|statement|swift|iban|"
                        r"portfolio (no|number|id)|valuation date|report(ing)? (date|period|currency)|base currency|"
                        r"valuation currency|currency|client|prepared for|account holder)\b", re.I)
DATE_TOKEN = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}[/.]\d{1,2}[/.]\d{4}|\d{1,2}\s+[A-Za-z]{3,9}\.?,?\s+\d{4}|"
                        r"[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}")


@dataclass
class Item:
    kind: str  # metric | holding | allocation | return_series | transaction
    raw_label: str
    raw_value: str | None
    value: Decimal | None = None
    unit: str = "amount"
    page: int | None = None
    source_ref: str | None = None
    dimension: str | None = None
    payload: dict = field(default_factory=dict)
    as_of_date: dt.date | None = None
    confidence: float = 0.9
    issues: list[dict] = field(default_factory=list)
    metric_code: str | None = None  # set directly for structural items (holdings_total, monthly_return ...)


@dataclass
class Identification:
    manager_code: str | None = None
    manager_confidence: float = 0.0
    client_name: str | None = None
    account_number: str | None = None
    report_date: dt.date | None = None
    period_start: dt.date | None = None
    period_end: dt.date | None = None
    currency: str | None = None
    report_type: str | None = None
    is_synthetic: bool = False
    evidence: dict = field(default_factory=dict)


@dataclass
class ParsedDocument:
    identification: Identification
    items: list[Item]
    document_issues: list[dict]


# ------------------------------------------------------------------ identification
def _first(rx: str, text: str, flags=re.I) -> tuple[str | None, str | None]:
    m = re.search(rx, text, flags)
    return (m.group(m.lastindex or 0).strip(), m.group(0).strip()) if m else (None, None)


def identify(content: DocumentContent, filename: str = "") -> Identification:
    text = re.sub(r"[ \t]+", " ", content.full_text)
    low = (text + "\n" + filename).lower()
    ident = Identification()
    scores = {}
    for prof in MANAGER_PROFILES:
        n = sum(low.count(k) for k in prof["keywords"])
        if n:
            scores[prof["code"]] = n
    if scores:
        code = max(scores, key=scores.get)
        ident.manager_code = code
        ident.manager_confidence = min(0.99, 0.7 + 0.1 * scores[code])
        ident.evidence["manager"] = f"keyword matches: {scores}"
    val, ev = _first(r"(?:prepared for|client name|client|account name|account holder|portfolio owner)\s*[:\-]\s*([^\n]{3,80})", text)
    if val:
        ident.client_name = re.split(r"\s{2,}|\s+(?:account|acct|portfolio)\b", val, flags=re.I)[0].strip(" .")
        ident.evidence["client"] = ev
    val, ev = _first(r"(?:account|acct|portfolio)\s*(?:no\.?|number|#|id)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]{3,30})", text)
    if val:
        ident.account_number = val
        ident.evidence["account"] = ev
    for line in text.splitlines():
        if re.search(r"\bperiod\b|\bfrom\b", line, re.I):
            toks = DATE_TOKEN.findall(line)
            if len(toks) >= 2 and re.search(r"\b(to|through|until)\b|[-–]", line, re.I):
                a, b = parse_date(toks[0]), parse_date(toks[1])
                if a and b and a < b:
                    ident.period_start, ident.period_end = a, b
                    ident.evidence["period"] = line.strip()
                    break
    val, ev = _first(r"(?:as of|as at|statement date|valuation date|report date|period ending|period ended|position date)\s*[:\-]?\s*([0-9A-Za-z ,/\-\.]{6,22}?\d{4})", text)
    if val:
        ident.report_date = parse_date(val)
        ident.evidence["report_date"] = ev
    if not ident.report_date and ident.period_end:
        ident.report_date = ident.period_end
    val, ev = _first(r"(?:base currency|reporting currency|valuation currency|currency|ccy)\s*[:\-]?\s*\(?([A-Z]{3})\b", text, 0)
    if not val:
        val, ev = _first(r"(?:base currency|reporting currency|valuation currency|currency)\s*[:\-]?\s*\(?([A-Za-z]{3})\b", text)
    if val and normalize_currency(val.upper()):
        ident.currency = normalize_currency(val.upper())
        ident.evidence["currency"] = ev
    else:
        codes = Counter(c for c in re.findall(r"\b([A-Z]{3})\b", text) if c in ISO_CURRENCIES)
        if codes:
            ident.currency = codes.most_common(1)[0][0]
            ident.evidence["currency"] = f"most frequent ISO code {dict(codes)} (inferred — confirm)"
    for rtype, kws in REPORT_TYPE_KEYWORDS.items():
        if any(k in low for k in kws):
            ident.report_type = rtype
            break
    ident.is_synthetic = "synthetic" in low
    return ident


# ------------------------------------------------------------------ helpers
def _cell_text(c: Cell) -> str:
    v = c.value
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _is_pct_cell(c: Cell) -> bool:
    return bool(c.fmt and "%" in c.fmt) or "%" in _cell_text(c)


def _is_numeric_cell(c: Cell) -> bool:
    v = c.value
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        return True
    s = _cell_text(c)
    return bool(s) and parse_number(s.replace("%", "")) is not None and bool(re.search(r"\d", s))


def _ref(table: Table, cell: Cell) -> str:
    return cell.ref


def _match_header(h: str, table: dict[str, list[str]]) -> str | None:
    n = normalize_label(h)
    if not n:
        return None
    for fieldname, syns in table.items():
        if n in [normalize_label(s) for s in syns]:
            return fieldname
    best, blen = None, 0
    for fieldname, syns in table.items():
        for s in syns:
            ns = normalize_label(s)
            if len(ns) > 3 and ns in n and len(ns) > blen:
                best, blen = fieldname, len(ns)
    return best


def _to_fraction(raw, header: str = "") -> Decimal | None:
    """Percent cells: '12.5%' -> 0.125; bare numbers under a percent header are percent points."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float, Decimal)) and not isinstance(raw, bool):
        # Native spreadsheet numbers: percent-formatted cells are stored as fractions (0.125 = 12.5%).
        # Values above 1.5 can only be percent points (e.g. 12.5) and are scaled.
        d = Decimal(str(raw))
        return d / 100 if abs(d) > Decimal("1.5") else d
    s = str(raw)
    if "%" in s:
        return parse_percent(s)
    n = parse_number(s)
    return None if n is None else n / 100


def _row_label(row: list[Cell]) -> tuple[str, int]:
    for i, c in enumerate(row):
        t = _cell_text(c)
        if t and not _is_numeric_cell(c):
            return t, i
    return "", -1


# ------------------------------------------------------------------ table classifiers
def _header_index(table: Table, matcher, min_hits: int, look: int = 4):
    for ri, row in enumerate(table.rows[:look]):
        cols = {}
        for ci, c in enumerate(row):
            f = matcher(_cell_text(c))
            if f and f not in cols.values():
                cols[ci] = f
        if len(cols) >= min_hits:
            return ri, cols
    return None, None


def parse_holdings_table(table: Table, page: int, base_conf: float, currency: str | None) -> list[Item] | None:
    hi, cols = _header_index(table, lambda h: _match_header(h, HOLDING_COLUMNS), 3)
    if hi is None:
        return None
    fields = set(cols.values())
    if not ({"name", "isin"} & fields) or "market_value" not in fields:
        return None
    headers = {ci: _cell_text(table.rows[hi][ci]) for ci in cols}
    items: list[Item] = []
    totals: list[tuple[Decimal | None, Cell]] = []
    for row in table.rows[hi + 1:]:
        vals = {cols[ci]: row[ci] for ci in cols if ci < len(row)}
        label = _cell_text(vals["name"]) if "name" in vals else ""
        first = next((_cell_text(c) for c in row if _cell_text(c)), "")
        if not first:
            continue
        if first.lower().startswith(("total", "grand total", "sub-total", "subtotal")):
            mv_cell = vals.get("market_value")
            if mv_cell is not None:
                totals.append((parse_number(mv_cell.value), mv_cell))
            continue
        isin = normalize_isin(_cell_text(vals["isin"])) if "isin" in vals else None
        if not label and not isin:
            continue
        payload: dict = {"name": label or isin}
        issues: list[dict] = []
        for f, c in vals.items():
            raw = c.value
            if f in ("name",):
                continue
            if f == "isin":
                payload["isin"] = isin
                if isin and not isin_is_valid(isin):
                    issues.append({"code": "invalid_isin", "severity": "warning", "message": f"ISIN {isin} fails checksum"})
            elif f == "ticker":
                payload["ticker"] = normalize_ticker(_cell_text(c))
            elif f == "identifier":
                payload["identifier"] = _cell_text(c) or None
            elif f == "asset_class":
                payload["asset_class_raw"] = _cell_text(c) or None
                payload["asset_class"] = classify_asset_class(_cell_text(c))
                if _cell_text(c) and not payload["asset_class"]:
                    issues.append({"code": "unclassified", "severity": "info", "message": f"Asset class '{_cell_text(c)}' not in taxonomy"})
            elif f == "sector":
                payload["sector"] = _cell_text(c) or None
            elif f == "geography":
                payload["geography_raw"] = _cell_text(c) or None
                payload["geography"] = classify_geography(_cell_text(c)) or (_cell_text(c) or None)
            elif f == "currency":
                payload["currency"] = normalize_currency(_cell_text(c))
            elif f in ("weight", "period_return"):
                fr = _to_fraction(raw, headers.get(next(k for k, v in cols.items() if v == f), ""))
                payload[f] = str(fr) if fr is not None else None
            else:
                n = parse_number(raw)
                payload[f] = str(n) if n is not None else None
                if raw not in (None, "") and n is None:
                    issues.append({"code": "unreadable", "severity": "warning", "message": f"Unreadable {f}: '{raw}'"})
            payload.setdefault("source_refs", {})[f] = c.ref
        payload.setdefault("currency", currency)
        mv = parse_number(vals["market_value"].value) if "market_value" in vals else None
        if mv is None:
            issues.append({"code": "missing_value", "severity": "warning", "message": "Market value missing or unreadable"})
        q, p = payload.get("quantity"), payload.get("price")
        if mv is not None and q and p:
            implied = Decimal(q) * Decimal(p)
            if mv != 0 and min(abs(implied - mv), abs(implied / 100 - mv)) / abs(mv) > Decimal("0.01"):
                issues.append({"code": "price_quantity_mismatch", "severity": "warning",
                               "message": f"Quantity x price ({implied:,.2f}) differs from market value ({mv:,.2f})"})
        items.append(Item("holding", payload["name"], _cell_text(vals["market_value"]) if "market_value" in vals else None,
                          mv, "amount", page, f"{table.ref}, row of '{payload['name']}'", payload=payload,
                          confidence=base_conf * (0.8 if issues else 1.0), issues=issues))
    if totals and totals[-1][0] is not None:
        tv, tc = totals[-1]
        items.append(Item("metric", "Total of holdings", _cell_text(tc), tv, "amount", page, tc.ref,
                          confidence=base_conf, metric_code="holdings_total"))
    return items


def parse_allocation_table(table: Table, page: int, base_conf: float) -> list[Item] | None:
    header_row = None
    for ri, row in enumerate(table.rows[:3]):
        txt = " ".join(_cell_text(c).lower() for c in row)
        if "asset class" in txt or "allocation" in txt or "asset type" in txt:
            header_row = ri
            break
    if header_row is None:
        return None
    hdr = [_cell_text(c).lower() for c in table.rows[header_row]]
    items: list[Item] = []
    for row in table.rows[header_row + 1:]:
        label, li = _row_label(row)
        if not label or label.lower().startswith("total"):
            continue
        ac = classify_asset_class(label)
        if not ac:
            continue
        for ci in range(li + 1, len(row)):
            c = row[ci]
            if not _is_numeric_cell(c):
                continue
            h = hdr[ci] if ci < len(hdr) else ""
            s = _cell_text(c)
            is_pct = _is_pct_cell(c) or "%" in h or "weight" in h or ("allocation" in h and "value" not in h)
            if is_pct:
                items.append(Item("allocation", label, s, _to_fraction(c.value if not isinstance(c.value, str) else s, h),
                                  "percent", page, c.ref, dimension=ac, confidence=base_conf, metric_code="allocation_weight"))
            else:
                items.append(Item("allocation", label, s, parse_number(c.value), "amount", page, c.ref, dimension=ac,
                                  confidence=base_conf, metric_code="allocation_value"))
    return items or None


def parse_returns_table(table: Table, page: int, base_conf: float) -> list[Item] | None:
    hi = None
    for ri, row in enumerate(table.rows[:3]):
        hdr = [_cell_text(c).lower() for c in row]
        if hdr and any(h in ("month", "period", "date", "month end") for h in hdr) and any("return" in h or "portfolio" in h or "performance" in h for h in hdr):
            hi = ri
            break
    if hi is None:
        return None
    hdr = [_cell_text(c).lower() for c in table.rows[hi]]
    port_col = next((i for i, h in enumerate(hdr) if ("portfolio" in h or "return" in h or "performance" in h) and "benchmark" not in h and "index" not in h), None)
    bench_col = next((i for i, h in enumerate(hdr) if "benchmark" in h or "index" in h), None)
    items: list[Item] = []
    for row in table.rows[hi + 1:]:
        if not row:
            continue
        d = parse_month(row[0].value)
        if not d:
            continue
        for col, code in ((port_col, "monthly_return"), (bench_col, "monthly_benchmark_return")):
            if col is None or col >= len(row):
                continue
            c = row[col]
            s = _cell_text(c)
            v = _to_fraction(c.value if not isinstance(c.value, str) else s, hdr[col])
            it = Item("return_series", f"{hdr[col]} {_cell_text(row[0])}", s, v, "percent", page, c.ref,
                      as_of_date=d, confidence=base_conf, metric_code=code)
            if v is None and s:
                it.issues.append({"code": "unreadable", "severity": "warning", "message": f"Unreadable return '{s}'"})
            items.append(it)
    return items or None


TXN_TYPES = [("contribution", ["contribution", "deposit", "cash in", "transfer in", "subscription"]),
             ("withdrawal", ["withdrawal", "distribution", "cash out", "transfer out", "redemption"]),
             ("dividend", ["dividend"]), ("interest", ["interest", "coupon"]), ("fee", ["fee", "charge", "commission"]),
             ("buy", ["buy", "purchase", "bought"]), ("sell", ["sell", "sale", "sold"])]


def classify_txn(text: str) -> str:
    t = text.lower()
    for kind, kws in TXN_TYPES:
        if any(k in t for k in kws):
            return kind
    return "other"


def parse_transactions_table(table: Table, page: int, base_conf: float) -> list[Item] | None:
    hi = None
    for ri, row in enumerate(table.rows[:3]):
        hdr = [_cell_text(c).lower() for c in row]
        if any("date" in h for h in hdr) and any(h in ("amount", "net amount", "value", "amount (base)") or "amount" in h for h in hdr) \
                and any(h in ("type", "transaction type", "description", "activity", "transaction") for h in hdr):
            hi = ri
            break
    if hi is None:
        return None
    hdr = [_cell_text(c).lower() for c in table.rows[hi]]
    dcol = next(i for i, h in enumerate(hdr) if "date" in h)
    acol = next(i for i, h in enumerate(hdr) if "amount" in h or h == "value")
    tcol = next((i for i, h in enumerate(hdr) if h in ("type", "transaction type", "activity", "transaction")), None)
    desc = next((i for i, h in enumerate(hdr) if "description" in h or "security" in h), None)
    qcol = next((i for i, h in enumerate(hdr) if "quantity" in h or "units" in h), None)
    items = []
    for row in table.rows[hi + 1:]:
        if len(row) <= max(dcol, acol):
            continue
        d = parse_date(row[dcol].value)
        if not d:
            continue
        typ_txt = " ".join(_cell_text(row[i]) for i in (tcol, desc) if i is not None and i < len(row))
        amt = parse_number(row[acol].value)
        payload = {"date": d.isoformat(), "type": classify_txn(typ_txt), "type_raw": _cell_text(row[tcol]) if tcol is not None else None,
                   "description": _cell_text(row[desc]) if desc is not None else typ_txt,
                   "quantity": str(parse_number(row[qcol].value)) if qcol is not None and parse_number(row[qcol].value) is not None else None,
                   "amount": str(amt) if amt is not None else None}
        it = Item("transaction", typ_txt or "transaction", _cell_text(row[acol]), amt, "amount", page, row[acol].ref,
                  payload=payload, as_of_date=d, confidence=base_conf)
        if amt is None:
            it.issues.append({"code": "unreadable", "severity": "warning", "message": "Transaction amount unreadable"})
        items.append(it)
    return items or None


def parse_kv_table(table: Table, page: int, base_conf: float) -> list[Item]:
    items = []
    hdr = [_cell_text(c).lower() for c in table.rows[0]] if table.rows else []
    for row in table.rows:
        label, li = _row_label(row)
        if not label or len(re.findall(r"[A-Za-z]", label)) < 3 or SKIP_LABEL.match(label) or ISIN_RE.search(label):
            continue
        nums = [(ci, c) for ci, c in enumerate(row) if ci > li and _is_numeric_cell(c)]
        if not nums:
            # label with non-numeric value: possible unreadable figure (dates / identifiers are not figures)
            rest = [c for c in row[li + 1:] if _cell_text(c)]
            rt = _cell_text(rest[0]) if rest else ""
            is_error = bool(re.fullmatch(r"#(REF!|VALUE!|DIV/0!|N/A|NAME\?|NUM!|NULL!|ERROR!?)", rt.strip(), re.I))
            if rest and (is_error or (re.search(r"\d", rt) and not parse_date(rt) and not re.search(r"[A-Za-z]{2,}", rt.replace("O", "0")))):
                items.append(Item("metric", label, _cell_text(rest[0]), None, "amount", page, rest[0].ref, confidence=base_conf * 0.5,
                                  issues=[{"code": "unreadable", "severity": "warning", "message": f"Value '{_cell_text(rest[0])}' could not be parsed"}]))
            continue
        ci, c = nums[0]
        pref = [i for i, h in enumerate(hdr) if any(k in h for k in ("this period", "current", "period", "quarter", "month"))]
        for i, cc in nums:
            if i in pref:
                ci, c = i, cc
                break
        s = _cell_text(c)
        is_pct = _is_pct_cell(c) or (ci < len(hdr) and "%" in hdr[ci])
        val = _to_fraction(c.value if not isinstance(c.value, str) else s, hdr[ci] if ci < len(hdr) else "") if is_pct else parse_number(c.value)
        it = Item("metric", label, s, val, "percent" if is_pct else "amount", page, c.ref, confidence=base_conf)
        if len(nums) > 1:
            it.payload["other_columns"] = {hdr[i] if i < len(hdr) else f"col{i + 1}": _cell_text(cc) for i, cc in nums if cc is not c}
            it.payload["column_used"] = hdr[ci] if ci < len(hdr) else f"col{ci + 1}"
        items.append(it)
    return items


# ------------------------------------------------------------------ text (PDF text layer / OCR) parsing
def parse_text(page: Page, base_conf: float, currency: str | None, known_labels: set[str]) -> list[Item]:
    items: list[Item] = []
    section = None
    holding_header: list[str] | None = None
    for ln, raw_line in enumerate(page.text.splitlines(), 1):
        line = re.sub(r"[|]", " ", raw_line).strip()
        line = re.sub(r"\s{2,}", "  ", line)
        if not line:
            continue
        low = line.lower()
        if not re.search(r"\d", line):
            if "allocation" in low:
                section = "allocation"
            elif "holding" in low or "position" in low:
                section = "holdings"
            elif "monthly" in low and ("performance" in low or "return" in low):
                section = "returns"
            elif "summary" in low or "overview" in low or "activity" in low:
                section = "summary"
            if "isin" in low:
                holding_header = [h for h in re.split(r"\s{2,}", line)]
            continue
        ref = f"page {page.number}, line {ln}"
        m_isin = ISIN_RE.search(line)
        if m_isin:
            name = line[:m_isin.start()].strip(" -:")
            nums = re.findall(NUM_TOKEN, line[m_isin.end():])
            vals = [parse_number(n.replace("%", "")) for n in nums]
            payload = {"name": name or m_isin.group(1), "isin": m_isin.group(1), "currency": currency,
                       "parsed_from": "text line", "numbers_in_order": nums}
            issues = [{"code": "text_layout", "severity": "info",
                       "message": "Holding parsed from text layout; column assignment inferred from header order — verify"}]
            if not isin_is_valid(m_isin.group(1)):
                issues.append({"code": "invalid_isin", "severity": "warning", "message": f"ISIN {m_isin.group(1)} fails checksum"})
            # infer columns from header order when available
            numeric_fields = []
            if holding_header:
                for h in holding_header:
                    f = _match_header(h, HOLDING_COLUMNS)
                    if f in ("quantity", "price", "market_value", "cost_basis", "unrealized_gain", "realized_gain", "income", "weight", "period_return"):
                        numeric_fields.append(f)
            # trailing non-numeric fields (asset class) after numbers
            tail = re.sub(NUM_TOKEN, " ", line[m_isin.end():]).strip()
            if tail:
                payload["asset_class_raw"] = tail
                payload["asset_class"] = classify_asset_class(tail)
            mv = None
            if numeric_fields and len(numeric_fields) == len(vals):
                for f, v, rawn in zip(numeric_fields, vals, nums):
                    if f in ("weight", "period_return"):
                        fr = _to_fraction(rawn)
                        payload[f] = str(fr) if fr is not None else None
                    else:
                        payload[f] = str(v) if v is not None else None
                mv = parse_number(payload.get("market_value"))
            else:
                issues.append({"code": "column_ambiguity", "severity": "warning",
                               "message": "Could not align numbers with columns; market value not assigned"})
            if mv is None:
                issues.append({"code": "missing_value", "severity": "warning", "message": "Market value not identified"})
            items.append(Item("holding", payload["name"], " ".join(nums), mv, "amount", page.number, ref, payload=payload,
                              confidence=base_conf * 0.85, issues=issues))
            continue
        if section == "returns":
            m = re.match(r"^([A-Za-z]{3,9}[\s\-']+\d{2,4})\s+(" + NUM_TOKEN + r")(?:\s+(" + NUM_TOKEN + r"))?", line)
            if m and parse_month(m.group(1)):
                d = parse_month(m.group(1))
                for g, code in ((2, "monthly_return"), (3, "monthly_benchmark_return")):
                    if m.group(g):
                        items.append(Item("return_series", f"{code} {m.group(1)}", m.group(g), _to_fraction(m.group(g)), "percent",
                                          page.number, ref, as_of_date=d, confidence=base_conf * 0.95, metric_code=code))
                continue
        m = KV_LINE.match(line)
        if not m:
            continue
        label = m.group("label").strip(" .:-")
        if SKIP_LABEL.match(label) or len(re.findall(r"[A-Za-z]", label)) < 3 or label.lower().startswith("total") and section == "holdings":
            if label.lower().startswith("total") and section == "holdings":
                v = parse_number(m.group("value"))
                items.append(Item("metric", "Total of holdings", m.group("value"), v, "amount", page.number, ref,
                                  confidence=base_conf, metric_code="holdings_total"))
            continue
        if normalize_label(label) in known_labels:
            continue  # already captured from a table on this page
        rawv = m.group("value")
        rest = m.group("rest").split()
        if section == "allocation" and classify_asset_class(label):
            ac = classify_asset_class(label)
            for tok in [rawv] + rest:
                if "%" in tok:
                    items.append(Item("allocation", label, tok, _to_fraction(tok), "percent", page.number, ref, dimension=ac,
                                      confidence=base_conf, metric_code="allocation_weight"))
                else:
                    items.append(Item("allocation", label, tok, parse_number(tok), "amount", page.number, ref, dimension=ac,
                                      confidence=base_conf, metric_code="allocation_value"))
            continue
        is_pct = "%" in rawv
        val = _to_fraction(rawv) if is_pct else parse_number(rawv)
        it = Item("metric", label, rawv, val, "percent" if is_pct else "amount", page.number, ref, confidence=base_conf)
        if rest:
            it.payload["other_columns"] = rest
            it.payload["column_used"] = "first numeric column"
        items.append(it)
    return items


# ------------------------------------------------------------------ orchestrator
def parse_document(content: DocumentContent, filename: str = "") -> ParsedDocument:
    ident = identify(content, filename)
    items: list[Item] = []
    issues: list[dict] = []
    base_by_type = {"xlsx": 0.99, "xls": 0.98, "csv": 0.99, "pdf": 0.95, "scanned_pdf": 0.8, "image": 0.8}
    for page in content.pages:
        base = base_by_type.get(content.file_type, 0.9)
        if page.ocr:
            base = round(0.95 * (page.ocr_confidence or 0.5), 3)
        page_labels: set[str] = set()
        for table in page.tables:
            got = None
            for parser in (parse_holdings_table, parse_returns_table, parse_transactions_table, parse_allocation_table):
                got = parser(table, page.number, base, ident.currency) if parser is parse_holdings_table else parser(table, page.number, base)
                if got:
                    break
            if got is None and table.source in ("sheet", "csv"):
                # a sheet may contain several blocks; split on blank rows and retry
                got = _parse_sheet_blocks(table, page.number, base, ident.currency)
            if got is None:
                got = parse_kv_table(table, page.number, base)
            items.extend(got)
            page_labels |= {normalize_label(i.raw_label) for i in got if i.kind == "metric"}
        if not any(t.source in ("sheet", "csv") for t in page.tables):
            text_items = parse_text(page, base if not page.ocr else base, ident.currency, page_labels)
            if page.tables:  # tables already captured holdings/allocations on this page
                kinds_from_tables = {i.kind for i in items if i.page == page.number}
                text_items = [i for i in text_items if i.kind not in kinds_from_tables]
            items.extend(text_items)
    # missing pages
    seen, total = set(), None
    for p in content.pages:
        for a, b in PAGE_OF.findall(p.text):
            seen.add(int(a))
            total = int(b)
    if total:
        missing = sorted(set(range(1, total + 1)) - seen)
        if missing or len(content.pages) < total:
            issues.append({"code": "missing_pages", "severity": "critical",
                           "message": f"Document indicates {total} pages; pages not found: {missing or 'unknown'} (file has {len(content.pages)})"})
    for p in content.pages:
        if p.ocr and (p.ocr_confidence or 0) < 0.6:
            issues.append({"code": "low_ocr_confidence", "severity": "warning",
                           "message": f"Page {p.number} OCR confidence {p.ocr_confidence:.0%}; values need manual verification"})
    for w in content.warnings:
        issues.append({"code": "reader_warning", "severity": "warning", "message": w})
    return ParsedDocument(ident, items, issues)


def _parse_sheet_blocks(table: Table, page: int, base: float, currency: str | None) -> list[Item] | None:
    blocks, cur = [], []
    for row in table.rows:
        if any(_cell_text(c) for c in row):
            cur.append(row)
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)
    if len(blocks) <= 1:
        return None
    out: list[Item] = []
    for bi, b in enumerate(blocks, 1):
        sub = Table(b, f"{table.ref} block {bi}", table.source)
        got = None
        for parser in (parse_holdings_table, parse_returns_table, parse_transactions_table, parse_allocation_table):
            got = parser(sub, page, base, currency) if parser is parse_holdings_table else parser(sub, page, base)
            if got:
                break
        out.extend(got or parse_kv_table(sub, page, base))
    return out
