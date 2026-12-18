"""Extraction across formats (all inputs are SYNTHETIC fixtures or synthetic bytes built in the test)."""
import datetime as dt
from collections import Counter
from decimal import Decimal

import pytest

from app.services.extraction.parse import parse_document
from app.services.extraction.readers import UnsupportedDocument, detect_file_type, read_document

from .conftest import FIXTURES, fixture_bytes

Q3 = (dt.date(2026, 7, 1), dt.date(2026, 9, 30))


def parse(name: str, data: bytes | None = None):
    content = read_document(name, data if data is not None else fixture_bytes(name))
    return parse_document(content, name)


@pytest.mark.parametrize("name,manager,account,currency,min_holdings", [
    ("SYNTHETIC_JPM_Statement_Q3_2026.pdf", "JPM", "JPM-100245", "USD", 10),
    ("SYNTHETIC_Citi_Account_Overview_Q3_2026.xlsx", "CITI", "CITI-778812", "USD", 9),
    ("SYNTHETIC_Barclays_Valuation_Q3_2026.csv", "BARC", "BARC-55120", "SAR", 9),
])
def test_native_formats(name, manager, account, currency, min_holdings):
    p = parse(name)
    i = p.identification
    assert (i.manager_code, i.account_number, i.currency) == (manager, account, currency)
    assert (i.period_start, i.period_end) == Q3
    assert i.client_name and "Alpha" in i.client_name
    assert i.is_synthetic
    kinds = Counter(x.kind for x in p.items)
    assert kinds["holding"] >= min_holdings and kinds["metric"] >= 8
    for x in p.items:
        assert x.source_ref, f"every value must carry a source reference: {x}"
        assert x.raw_value is not None or x.payload, "original value must be preserved"
    assert not [d for d in p.document_issues if d.get("severity") == "critical"]


def test_holdings_sum_to_reported_total():
    p = parse("SYNTHETIC_Barclays_Valuation_Q3_2026.csv")
    mv = sum(Decimal(str(x.payload.get("market_value"))) for x in p.items if x.kind == "holding" and x.payload.get("market_value") is not None)
    total = next(x.value for x in p.items if x.kind == "metric" and (x.metric_code == "holdings_total"))
    assert abs(mv - total) < 1


def test_excel_percent_cells_are_fractions():
    p = parse("SYNTHETIC_Citi_Account_Overview_Q3_2026.xlsx")
    pct = [x for x in p.items if x.kind == "metric" and x.unit == "percent"]
    assert pct and all(abs(x.value) < 1 for x in pct)


@pytest.mark.parametrize("name", ["SYNTHETIC_JPM_Scanned_Summary_Q3_2026.pdf", "SYNTHETIC_JPM_Summary_Screenshot.png"])
def test_ocr_inputs(name):
    content = read_document(name, fixture_bytes(name))
    assert any(pg.ocr for pg in content.pages), "OCR should have been used"
    p = parse_document(content, name)
    assert p.identification.manager_code == "JPM"
    assert p.identification.account_number == "JPM-100245"
    metrics = [x for x in p.items if x.kind == "metric"]
    assert len(metrics) >= 6
    assert all(x.confidence < 0.95 for x in metrics), "OCR values must carry reduced confidence"


def test_missing_page_detected():
    p = parse("SYNTHETIC_JPM_Statement_MISSING_PAGE.pdf")
    codes = {d["code"]: d for d in p.document_issues}
    assert "missing_pages" in codes and codes["missing_pages"]["severity"] == "critical"


def test_unsupported_and_corrupt_files():
    with pytest.raises(UnsupportedDocument):
        detect_file_type("malware.exe", b"MZ\x90\x00")
    with pytest.raises(UnsupportedDocument):
        detect_file_type("notes.docx", b"PK\x03\x04")
    with pytest.raises(Exception):
        read_document("broken.pdf", b"%PDF-1.4 truncated")


def test_unreadable_values_and_missing_fields_flagged():
    csv = ("SYNTHETIC TEST FILE\nBarclays Valuation Report\nClient,Synthetic Family Office Alpha\nPortfolio,BARC-55120\n"
           "Valuation Date,30/09/2026\nCurrency,SAR\n\nSummary\nOpening Market Value,\"1,0O0,000\"\nClosing Market Value,#REF!\n")
    p = parse("synthetic_bad.csv", csv.encode())
    issues = [i for x in p.items for i in x.issues] + p.document_issues
    assert sum("unreadable" in (i.get("code") or "") for i in issues) >= 2, issues  # OCR-style letter and spreadsheet #REF!
    vals = [x for x in p.items if x.kind == "metric" and x.value is not None]
    assert not any(x.value == Decimal("1000000") for x in vals), "value with OCR-style letter must not be silently repaired"


def test_european_number_format_is_not_guessed():
    csv = ("SYNTHETIC TEST FILE\nBarclays\nPortfolio,BARC-55120\nValuation Date,30/09/2026\nCurrency,EUR\n\n"
           "Closing Market Value,\"1.234.567,89\"\n")
    p = parse("synthetic_eu.csv", csv.encode())
    cm = [x for x in p.items if x.kind == "metric" and "closing" in x.raw_label.lower()]
    assert cm and (cm[0].value is None or cm[0].value == Decimal("1234567.89"))
