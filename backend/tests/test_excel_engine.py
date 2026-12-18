"""Excel template engine: inputs updated, formulas/charts/names/formatting preserved (synthetic workbooks)."""
import datetime as dt
import io
import zipfile
from decimal import Decimal

import openpyxl
import pytest
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font, PatternFill
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation

from app.services.excel_engine import (CellWrite, TemplateError, analyze_workbook, compare_structure, find_check_cells, recalculate,
                                       write_cells)

from .conftest import fixture_bytes


def make_wb() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = "SYNTHETIC template"
    ws["A2"], ws["B2"] = "Opening", 100
    ws["A3"], ws["B3"] = "Flows", 10
    ws["A4"], ws["B4"] = "Closing (calc)", "=B2+B3"
    ws["A5"], ws["B5"] = "Closing (reported)", 110
    ws["A6"], ws["B6"] = "Check difference", "=B4-B5"
    ws["B2"].number_format = "#,##0.00"
    ws["B2"].font = Font(bold=True, color="FF0000")
    ws["B2"].fill = PatternFill("solid", fgColor="FFFF00")
    ws.merge_cells("D1:F1")
    ws["D1"] = "Merged title"
    dv = DataValidation(type="list", formula1='"Yes,No"')
    ws.add_data_validation(dv)
    dv.add("C2")
    ch = BarChart()
    ch.add_data(Reference(ws, min_col=2, min_row=2, max_row=5))
    ws.add_chart(ch, "H2")
    wb.defined_names["Opening"] = DefinedName("Opening", attr_text="Summary!$B$2")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_analyze_identifies_structure():
    a = analyze_workbook(make_wb(), "t.xlsx")
    s = a["sheets"][0]
    assert s["formula_count"] == 2 and {f["cell"] for f in s["formulas"]} == {"B4", "B6"}
    assert a["features"]["charts"] == 1 and "Opening" in a["defined_names"]
    assert "D1:F1" in s["merged_ranges"]


def test_inputs_written_formulas_preserved():
    src = make_wb()
    res = write_cells(src, [CellWrite("Summary", "B2", Decimal("200")), CellWrite("Summary", "B3", Decimal("5")),
                            CellWrite("Summary", "B4", Decimal("999"))])
    assert {a["cell"] for a in res.applied} == {"B2", "B3"}
    assert res.skipped[0]["cell"] == "B4" and "formula" in res.skipped[0]["reason"]
    wb = openpyxl.load_workbook(io.BytesIO(res.data))
    ws = wb["Summary"]
    assert ws["B2"].value == 200 and ws["B4"].value == "=B2+B3" and ws["B6"].value == "=B4-B5"
    # formatting, validation, merged cells, names and chart survive
    assert ws["B2"].font.bold and ws["B2"].number_format == "#,##0.00" and ws["B2"].fill.fgColor.rgb.endswith("FFFF00")
    assert "D1:F1" in [str(r) for r in ws.merged_cells.ranges]
    assert ws.data_validations.dataValidation
    assert "Opening" in wb.defined_names
    z = zipfile.ZipFile(io.BytesIO(res.data))
    assert any(n.startswith("xl/charts/chart") for n in z.namelist())
    # the original bytes are untouched
    assert openpyxl.load_workbook(io.BytesIO(src))["Summary"]["B2"].value == 100


def test_formula_override_only_when_approved_and_recorded():
    res = write_cells(make_wb(), [CellWrite("Summary", "B4", Decimal("123"), allow_formula_override=True)])
    assert res.applied[0]["formula_overridden"] and res.applied[0]["formula"] == "B2+B3"
    assert openpyxl.load_workbook(io.BytesIO(res.data))["Summary"]["B4"].value == 123


def test_merged_and_missing_sheet_skipped():
    res = write_cells(make_wb(), [CellWrite("Summary", "E1", "x"), CellWrite("Nope", "A1", 1)])
    reasons = {s["reason"] for s in res.skipped}
    assert any("merged" in r for r in reasons) and any("sheet not found" in r for r in reasons)
    assert not res.applied


def test_types_dates_text_and_blank():
    res = write_cells(make_wb(), [CellWrite("Summary", "C10", dt.date(2026, 9, 30)), CellWrite("Summary", "C11", "Synthetic <&> text"),
                                  CellWrite("Summary", "B3", None)])
    ws = openpyxl.load_workbook(io.BytesIO(res.data))["Summary"]
    assert ws["C11"].value == "Synthetic <&> text"
    assert ws["B3"].value in (None, "")


def test_recalculation_and_check_cells():
    res = write_cells(make_wb(), [CellWrite("Summary", "B2", Decimal("200"))])
    data, meta = recalculate(res.data)
    assert meta["failed"] == 0 and meta["evaluated"] == 2
    wbv = openpyxl.load_workbook(io.BytesIO(data), data_only=True)["Summary"]
    assert wbv["B4"].value == 210 and wbv["B6"].value == 100
    failing = find_check_cells(meta["values"], data)
    assert [c["cell"] for c in failing] == ["Summary!B6"] and failing[0]["value"] == 100
    # formulas still present after recalculation
    assert openpyxl.load_workbook(io.BytesIO(data))["Summary"]["B4"].value == "=B2+B3"


def test_compare_structure_detects_no_formula_loss():
    src = make_wb()
    res = write_cells(src, [CellWrite("Summary", "B2", Decimal("1"))])
    cmp = compare_structure(src, res.data, set())
    assert cmp.get("ok", not cmp.get("issues")), cmp


def test_unsupported_workbooks():
    with pytest.raises(TemplateError):
        analyze_workbook(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100, "legacy.xls")
    with pytest.raises(TemplateError):
        analyze_workbook(b"not a zip", "x.xlsx")


def test_macro_workbook_flagged_and_vba_preserved():
    src = make_wb()
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(src)) as zin, zipfile.ZipFile(buf, "w") as zout:
        for n in zin.namelist():
            zout.writestr(n, zin.read(n))
        zout.writestr("xl/vbaProject.bin", b"SYNTHETIC-VBA-PLACEHOLDER")
    a = analyze_workbook(buf.getvalue(), "t.xlsm")
    assert a["features"]["macros"] and any("macro" in w.lower() for w in a["warnings"])
    res = write_cells(buf.getvalue(), [CellWrite("Summary", "B2", Decimal("1"))])
    assert zipfile.ZipFile(io.BytesIO(res.data)).read("xl/vbaProject.bin") == b"SYNTHETIC-VBA-PLACEHOLDER"


def test_fixture_template_analysis():
    a = analyze_workbook(fixture_bytes("SYNTHETIC_Alpha_Quarterly_Template.xlsx"), "t.xlsx")
    assert {"ReportDate", "ClientName"} <= set(a["defined_names"])
    assert a["features"]["charts"] >= 1 and a["formula_total"] > 30
