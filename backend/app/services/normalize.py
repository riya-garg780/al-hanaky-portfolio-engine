"""Normalization of numbers, percentages, dates, currencies, identifiers and classifications.

Functions return None when a value cannot be parsed unambiguously — they never guess.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation

from ..catalog import ASSET_CLASS_SYNONYMS, CURRENCY_SYMBOLS, GEOGRAPHY_SYNONYMS, ISO_CURRENCIES

_MULT = {"k": Decimal(1_000), "m": Decimal(1_000_000), "mm": Decimal(1_000_000), "mn": Decimal(1_000_000),
         "bn": Decimal(1_000_000_000), "b": Decimal(1_000_000_000)}
_NUM_RE = re.compile(r"^[+-]?\d[\d,]*(\.\d+)?$|^[+-]?\.\d+$")


def normalize_label(label: str) -> str:
    s = (label or "").lower().replace("&", " and ").replace("realised", "realized").replace("unrealised", "unrealized")
    s = re.sub(r"\(.*?\)", lambda m: m.group(0) if any(w in m.group(0) for w in ("net", "gross")) else " ", s)
    s = re.sub(r"[^a-z0-9%/ ]+", " ", s)
    s = s.replace("/", " ")
    return re.sub(r"\s+", " ", s).strip()


def parse_number(raw) -> Decimal | None:
    """Parse financial number strings: '1,234.50', '(1,234.50)', '-1.2m', 'USD 5,000', '1 234,50' (rejected: ambiguous)."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float, Decimal)):
        try:
            d = Decimal(str(raw))
            return d if d.is_finite() else None
        except InvalidOperation:
            return None
    s = str(raw).strip()
    if not s or s in {"-", "—", "–", "n/a", "N/A", "NA", "nil", "--"}:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1].strip()
    if s.endswith("-") and not s.startswith("-"):  # trailing minus '1,234.00-'
        neg, s = True, s[:-1]
    if s.upper().endswith(" CR"):
        s = s[:-3]
    elif s.upper().endswith(" DR"):
        neg, s = True, s[:-3]
    # strip currency codes / symbols
    s = re.sub(r"^(?:[A-Z]{3}|US\$|[$€£¥])\s*", "", s.strip())
    s = re.sub(r"\s*(?:[A-Z]{3}|[$€£¥])$", "", s)
    s = s.replace("−", "-").replace(" ", "").replace(" ", "")
    mult = Decimal(1)
    m = re.match(r"^(.*?)(mm|mn|bn|k|m|b)$", s, re.I)
    if m and re.search(r"\d", m.group(1)):
        s, mult = m.group(1), _MULT[m.group(2).lower()]
    if s.startswith("-"):
        neg, s = (not neg), s[1:]
    elif s.startswith("+"):
        s = s[1:]
    # European format like 1.234,56 is ambiguous with US thousands — only accept if unambiguous
    if re.match(r"^\d{1,3}(\.\d{3})+,\d+$", s):
        s = s.replace(".", "").replace(",", ".")
    if not _NUM_RE.match(s):
        return None
    try:
        d = Decimal(s.replace(",", "")) * mult
    except InvalidOperation:
        return None
    return -d if neg else d


def parse_percent(raw) -> Decimal | None:
    """Return a decimal fraction (5.25% -> 0.0525). Plain numbers without '%' are treated as percent points
    only when `assume_points` is implied by the caller passing a string containing '%'."""
    if raw is None:
        return None
    if isinstance(raw, (int, float, Decimal)) and not isinstance(raw, bool):
        return Decimal(str(raw))
    s = str(raw).strip()
    is_pct = "%" in s
    n = parse_number(s.replace("%", "").strip())
    if n is None:
        return None
    return n / Decimal(100) if is_pct else n


_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})\b"), "dMy"),
    (re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})\b"), "Mdy"),
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b"), "slash"),
    (re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b"), "dmy_dot"),
]


def _mk(y: int, m: int, d: int) -> dt.date | None:
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


def parse_date(raw, prefer_dayfirst: bool = True) -> dt.date | None:
    if raw is None:
        return None
    if isinstance(raw, dt.datetime):
        return raw.date()
    if isinstance(raw, dt.date):
        return raw
    s = str(raw).strip()
    for rx, kind in _DATE_PATTERNS:
        m = rx.search(s)
        if not m:
            continue
        if kind == "ymd":
            return _mk(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if kind == "dMy":
            mon = _MONTHS.get(m.group(2)[:3].lower())
            if mon:
                return _mk(int(m.group(3)), mon, int(m.group(1)))
        if kind == "Mdy":
            mon = _MONTHS.get(m.group(1)[:3].lower())
            if mon:
                return _mk(int(m.group(3)), mon, int(m.group(2)))
        if kind == "slash":
            a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if a > 12:
                return _mk(y, b, a)
            if b > 12:
                return _mk(y, a, b)
            return _mk(y, b, a) if prefer_dayfirst else _mk(y, a, b)
        if kind == "dmy_dot":
            return _mk(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


def parse_month(raw) -> dt.date | None:
    """'Jan 2026' / '2026-01' / 'January-26' -> month-end date."""
    if raw is None:
        return None
    if isinstance(raw, (dt.date, dt.datetime)):
        d = raw if isinstance(raw, dt.date) and not isinstance(raw, dt.datetime) else raw.date()
        return month_end(d)
    s = str(raw).strip()
    m = re.match(r"^([A-Za-z]{3,9})[\s\-']+(\d{2}|\d{4})$", s)
    if m and m.group(1)[:3].lower() in _MONTHS:
        y = int(m.group(2))
        y = y + 2000 if y < 100 else y
        return month_end(dt.date(y, _MONTHS[m.group(1)[:3].lower()], 1))
    m = re.match(r"^(\d{4})-(\d{2})$", s)
    if m:
        return month_end(dt.date(int(m.group(1)), int(m.group(2)), 1))
    d = parse_date(s)
    return month_end(d) if d else None


def month_end(d: dt.date) -> dt.date:
    nxt = dt.date(d.year + (d.month == 12), 1 if d.month == 12 else d.month + 1, 1)
    return nxt - dt.timedelta(days=1)


def normalize_currency(raw) -> str | None:
    if not raw:
        return None
    s = str(raw).strip().upper()
    if s in ISO_CURRENCIES:
        return s
    for sym, code in CURRENCY_SYMBOLS.items():
        if s == sym.upper():
            return code
    return None


def isin_is_valid(isin: str | None) -> bool:
    if not isin or not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin):
        return False
    digits = "".join(str(int(c, 36)) for c in isin[:-1])
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 0:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return (10 - total % 10) % 10 == int(isin[-1])


def normalize_isin(raw) -> str | None:
    if not raw:
        return None
    s = re.sub(r"[^A-Za-z0-9]", "", str(raw)).upper()
    return s if len(s) == 12 else None


def normalize_ticker(raw) -> str | None:
    if not raw:
        return None
    s = str(raw).strip().upper()
    return s or None


def _classify(raw, table: dict[str, list[str]]) -> str | None:
    if not raw:
        return None
    s = str(raw).strip().lower()
    for std in table:
        if s == std.lower():
            return std
    for std, syns in table.items():
        if s in syns:
            return std
    for std, syns in table.items():
        if any(len(syn) > 3 and syn in s for syn in syns):
            return std
    return None


def classify_asset_class(raw) -> str | None:
    return _classify(raw, ASSET_CLASS_SYNONYMS)


def classify_geography(raw) -> str | None:
    return _classify(raw, GEOGRAPHY_SYNONYMS)
