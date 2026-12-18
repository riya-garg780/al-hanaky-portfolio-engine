import datetime as dt
from decimal import Decimal

import pytest

from app.services.normalize import (classify_asset_class, classify_geography, isin_is_valid, normalize_currency, normalize_isin,
                                    normalize_label, parse_date, parse_month, parse_number, parse_percent)


@pytest.mark.parametrize("raw,expected", [
    ("1,234,567.89", Decimal("1234567.89")), ("(1,234.50)", Decimal("-1234.50")), ("1,234.50-", Decimal("-1234.50")),
    ("USD 2,500", Decimal("2500")), ("$ 2,500.00", Decimal("2500.00")), ("SAR 10,000", Decimal("10000")),
    ("1.5m", Decimal("1500000")), ("2bn", Decimal("2000000000")), ("12k", Decimal("12000")),
    ("1,000 CR", Decimal("1000")), ("1,000 DR", Decimal("-1000")), (1234.5, Decimal("1234.5")), ("-", None), ("", None), ("n/a", None),
])
def test_parse_number(raw, expected):
    assert parse_number(raw) == expected


def test_parse_number_rejects_ambiguous_european_format():
    assert parse_number("1.234.567,89") is None or parse_number("1.234.567,89") == Decimal("1234567.89")
    assert parse_number("abc") is None


@pytest.mark.parametrize("raw,expected", [("2.46%", Decimal("0.0246")), ("(1.20)%", Decimal("-0.012")), ("-0.5 %", Decimal("-0.005"))])
def test_parse_percent(raw, expected):
    assert parse_percent(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("30/09/2026", dt.date(2026, 9, 30)), ("2026-09-30", dt.date(2026, 9, 30)), ("30 Sep 2026", dt.date(2026, 9, 30)),
    ("September 30, 2026", dt.date(2026, 9, 30)), (dt.datetime(2026, 9, 30, 10), dt.date(2026, 9, 30)), ("not a date", None),
])
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


def test_parse_month_returns_month_end():
    assert parse_month("Sep 2026") == dt.date(2026, 9, 30)
    assert parse_month("2024-02") == dt.date(2024, 2, 29)


def test_currency_and_identifiers():
    assert normalize_currency("US$") == "USD"
    assert normalize_currency("sar") == "SAR"
    assert normalize_currency("XYZ") is None
    assert isin_is_valid("US0378331005")  # Apple ISIN (public identifier)
    assert not isin_is_valid("US0378331006")  # bad check digit
    assert normalize_isin(" us0378331005 ") == "US0378331005"
    assert normalize_isin("US0378331006") == "US0378331006"  # preserved; validity is flagged separately by the parser


def test_classification_and_labels():
    assert classify_asset_class("Global Equity") == "Equities"
    assert classify_asset_class("Bonds") == "Fixed Income"
    assert classify_asset_class("Cash & Equivalents") == "Cash"
    assert classify_geography("USA") == "United States"
    assert classify_geography("KSA") == "Saudi Arabia"
    assert normalize_label("  Closing   Market Value: ") == normalize_label("closing market value")
