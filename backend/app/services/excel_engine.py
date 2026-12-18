"""Excel template automation.

Design
------
* Analysis uses openpyxl (read-only, never saved).
* Population edits worksheet XML *in place* inside the .xlsx zip. Every other part (charts, drawings,
  styles, named ranges, data validation, conditional formats, VBA, pivot caches) is copied byte-for-byte,
  so formatting, charts and structure are preserved. openpyxl is deliberately NOT used to save, because
  it drops charts/images and other unsupported parts.
* Formula cells are never overwritten unless the mapping has allow_formula_override=True (explicit approval).
* After writing, formulas are evaluated (pycel) to refresh cached results and to validate the workbook;
  fullCalcOnLoad is also set so Excel recalculates on open.
"""
from __future__ import annotations

import datetime as dt
import io
import re
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import SequenceMatcher

from lxml import etree

from ..catalog import HOLDING_COLUMNS, METRICS
from .normalize import classify_asset_class, normalize_label, parse_date

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_RNS = "http://schemas.openxmlformats.org/package/2006/relationships"
N = {"m": NS}
META_FIELDS = {"meta:report_date": "Report date", "meta:client_name": "Client name", "meta:period_label": "Reporting period",
               "meta:period_start": "Period start date"}


class TemplateError(Exception):
    pass


# ------------------------------------------------------------------ cell reference helpers
def col_to_idx(col: str) -> int:
    n = 0
    for ch in col.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def idx_to_col(i: int) -> str:
    s = ""
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def split_ref(ref: str) -> tuple[str, int]:
    m = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?(\d+)", ref.strip())
    if not m:
        raise TemplateError(f"Invalid cell reference '{ref}'")
    return m.group(1).upper(), int(m.group(2))


def excel_serial(d: dt.date) -> float:
    return float((d - dt.date(1899, 12, 30)).days)


# ------------------------------------------------------------------ analysis
def analyze_workbook(data: bytes, filename: str = "") -> dict:
    from openpyxl import load_workbook

    if filename.lower().endswith(".xls") or data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise TemplateError("Legacy .xls templates are not supported for automated population: save the template as .xlsx "
                            "(formulas, charts and formatting are kept by Excel's conversion).")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise TemplateError("File is not a valid .xlsx workbook") from exc
    names = zf.namelist()
    zf.close()
    wb = load_workbook(io.BytesIO(data), data_only=False, keep_vba=True, keep_links=True)
    if getattr(wb, "vba_archive", None) is not None:
        wb.vba_archive.close()
    sheets = []
    for ws in wb.worksheets:
        formulas, inputs, labels, merged = [], [], [], [str(r) for r in ws.merged_cells.ranges]
        for row in ws.iter_rows():
            for c in row:
                v = c.value
                if v is None:
                    continue
                if isinstance(v, str) and v.startswith("=") or type(v).__name__ in ("ArrayFormula", "DataTableFormula"):
                    formulas.append({"cell": c.coordinate, "formula": str(v) if isinstance(v, str) else getattr(v, "text", str(v))})
                elif isinstance(v, str):
                    labels.append({"cell": c.coordinate, "text": v[:200]})
                else:
                    inputs.append({"cell": c.coordinate, "value": v if isinstance(v, (int, float)) else str(v)})
        sheets.append({"name": ws.title, "dimensions": ws.dimensions, "max_row": ws.max_row, "max_column": ws.max_column,
                       "formula_count": len(formulas), "formulas": formulas[:2000], "labels": labels[:2000],
                       "constant_cells": inputs[:2000], "merged_ranges": merged, "protected": bool(ws.protection.sheet),
                       "charts": len(getattr(ws, "_charts", []))})
    defined = {}
    for name, dn in wb.defined_names.items():
        defined[name] = dn.attr_text
    for ws in wb.worksheets:
        for name, dn in ws.defined_names.items():
            defined[f"{ws.title}!{name}"] = dn.attr_text
    features = {
        "charts": sum(1 for n in names if n.startswith("xl/charts/chart")),
        "drawings": sum(1 for n in names if n.startswith("xl/drawings/") and n.endswith(".xml")),
        "tables": sum(1 for n in names if n.startswith("xl/tables/")),
        "pivot_tables": sum(1 for n in names if n.startswith("xl/pivotTables/")),
        "external_links": sum(1 for n in names if n.startswith("xl/externalLinks/")),
        "macros": "xl/vbaProject.bin" in names,
        "calc_chain": "xl/calcChain.xml" in names,
    }
    warnings = []
    if features["external_links"]:
        warnings.append("Workbook has external links; linked values will not be refreshed by the platform.")
    if features["pivot_tables"]:
        warnings.append("Workbook has pivot tables; they are preserved but must be refreshed in Excel after population.")
    if features["macros"]:
        warnings.append("Workbook contains macros (preserved, never executed by the platform).")
    return {"sheets": sheets, "defined_names": defined, "features": features, "warnings": warnings,
            "formula_total": sum(s["formula_count"] for s in sheets)}


# ------------------------------------------------------------------ mapping suggestions
@dataclass
class Suggestion:
    mapping_type: str
    sheet: str
    cell: str
    metric_code: str | None
    label: str
    confidence: float
    portfolio_id: int | None = None
    dimension: str | None = None
    config: dict = field(default_factory=dict)
    note: str | None = None


def _match_portfolio(text: str, portfolios: list[dict]) -> tuple[int | None, float]:
    t = normalize_label(text)
    best, score = None, 0.0
    for p in portfolios:
        for cand in filter(None, [p["name"], p.get("account_number"), p.get("manager_code"), p.get("manager_name")]):
            c = normalize_label(cand)
            if not c:
                continue
            s = 1.0 if c == t else 0.95 if (len(c) >= 3 and re.search(rf"\b{re.escape(c)}\b", t)) else SequenceMatcher(None, c, t).ratio()
            if s > score:
                best, score = p["id"], s
    return (best, score) if score >= 0.75 else (None, score)


def suggest_mappings(data: bytes, portfolios: list[dict], resolve_label) -> list[Suggestion]:
    """`resolve_label(label) -> (metric_code|None, confidence)`. portfolios: [{id,name,account_number,manager_code}]"""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=False)
    out: list[Suggestion] = []
    taken: set[tuple[str, str]] = set()

    def is_formula(v) -> bool:
        return isinstance(v, str) and v.startswith("=") or type(v).__name__ == "ArrayFormula"

    # 1. defined names: AH_<metric>[__<account>] and well-known meta names
    for name, dn in wb.defined_names.items():
        dests = list(dn.destinations)
        if len(dests) != 1:
            continue
        sheet, ref = dests[0]
        ref = ref.replace("$", "")
        if ":" in ref:
            continue
        low = name.lower()
        code, pid = None, None
        if low in ("reportdate", "report_date", "valuationdate"):
            code = "meta:report_date"
        elif low in ("clientname", "client_name"):
            code = "meta:client_name"
        elif low in ("periodlabel", "reportingperiod"):
            code = "meta:period_label"
        elif low.startswith("ah_"):
            body = name[3:]
            metric, _, acct = body.partition("__")
            if metric in METRICS:
                code = metric
                pid, _ = _match_portfolio(acct, portfolios) if acct else (None, 0)
        if code:
            out.append(Suggestion("cell", sheet, ref, code, f"Named range {name}", 0.99, pid, note="defined name"))
            taken.add((sheet, ref))

    for ws in wb.worksheets:
        grid = {(c.row, c.column): c.value for row in ws.iter_rows() for c in row if c.value is not None}
        # 2. holdings tables
        for r in range(1, min(ws.max_row, 60) + 1):
            cols = {}
            for c in range(1, ws.max_column + 1):
                v = grid.get((r, c))
                if isinstance(v, str):
                    hn = normalize_label(v)
                    for fld, syns in HOLDING_COLUMNS.items():
                        if hn in [normalize_label(s) for s in syns] and fld not in cols.values():
                            cols[c] = fld
                            break
            if len(cols) >= 3 and "market_value" in cols.values() and ({"name", "isin"} & set(cols.values())):
                last = r
                for rr in range(r + 1, ws.max_row + 1):
                    first = next((grid.get((rr, c)) for c in sorted(cols)), None)
                    if isinstance(first, str) and first.lower().startswith("total"):
                        break
                    if any(isinstance(grid.get((rr, c)), str) and str(grid.get((rr, c))).lower().startswith("total") for c in range(1, ws.max_column + 1)):
                        break
                    last = rr
                formula_cols = sorted({idx_to_col(c) for c in cols for rr in range(r + 1, last + 1) if is_formula(grid.get((rr, c)))})
                title = " ".join(str(grid.get((rr, cc), "")) for rr in range(1, r) for cc in range(1, 4)) + " " + ws.title
                pid, ps = _match_portfolio(title, portfolios)
                out.append(Suggestion("holdings_table", ws.title, f"{idx_to_col(min(cols))}{r}", None, f"Holdings table in '{ws.title}'",
                                      0.9 if pid else 0.6, pid,
                                      config={"header_row": r, "first_row": r + 1, "last_row": last,
                                              "columns": {idx_to_col(c): f for c, f in cols.items()},
                                              "formula_columns": formula_cols, "sort": "market_value_desc"},
                                      note=("Formula columns are preserved and not written: " + ", ".join(formula_cols)) if formula_cols else None))
                break
        # 3. label x portfolio grids (header row of portfolio names) and label x period grids (header row of dates)
        for r in range(1, min(ws.max_row, 40) + 1):
            port_cols, date_cols = {}, {}
            for c in range(2, ws.max_column + 1):
                v = grid.get((r, c))
                if isinstance(v, (dt.date, dt.datetime)) or (isinstance(v, str) and parse_date(v) and len(v) < 20):
                    date_cols[c] = v if isinstance(v, (dt.date, dt.datetime)) else parse_date(v)
                elif isinstance(v, str):
                    pid, _ = _match_portfolio(v, portfolios)
                    if pid:
                        port_cols[c] = pid
            if not port_cols and len(date_cols) < 2:
                continue
            label_col = 1
            for rr in range(r + 1, ws.max_row + 1):
                lab = grid.get((rr, label_col))
                if not isinstance(lab, str) or not lab.strip():
                    continue
                ac = classify_asset_class(lab)
                code, conf = resolve_label(lab)
                dimension = None
                if ac and normalize_label(lab) == normalize_label(ac) or (ac and not code):
                    code, conf, dimension = "allocation_value", 0.9, ac
                if not code:
                    continue
                if port_cols:
                    for c, pid in port_cols.items():
                        ref = f"{idx_to_col(c)}{rr}"
                        if (ws.title, ref) in taken:
                            continue
                        v = grid.get((rr, c))
                        formula = is_formula(v)
                        out.append(Suggestion("cell", ws.title, ref, code, lab.strip(), round(conf * (0.5 if formula else 1), 3), pid,
                                              dimension, note="Target is a formula cell — will NOT be overwritten unless explicitly approved" if formula else None))
                        taken.add((ws.title, ref))
                else:
                    out.append(Suggestion("period_row", ws.title, f"{idx_to_col(label_col)}{rr}", code, lab.strip(), round(conf, 3), None,
                                          dimension, config={"header_row": r, "date_columns": {idx_to_col(c): d.isoformat() for c, d in date_cols.items()}},
                                          note="Column chosen at run time by matching the report date to the header row"))
            break
        # 4. single label -> adjacent value cell (cover sheets)
        for (r, c), v in grid.items():
            if isinstance(v, str) and normalize_label(v) in ("report date", "valuation date", "as of date", "as at"):
                ref = f"{idx_to_col(c + 1)}{r}"
                if (ws.title, ref) not in taken:
                    out.append(Suggestion("cell", ws.title, ref, "meta:report_date", v, 0.85))
                    taken.add((ws.title, ref))
            if isinstance(v, str) and normalize_label(v) in ("reporting period", "period"):
                ref = f"{idx_to_col(c + 1)}{r}"
                if (ws.title, ref) not in taken:
                    out.append(Suggestion("cell", ws.title, ref, "meta:period_label", v, 0.8))
                    taken.add((ws.title, ref))
    return out


# ------------------------------------------------------------------ XML-level workbook writer
@dataclass
class CellWrite:
    sheet: str
    ref: str
    value: object  # Decimal | float | int | str | date | None
    allow_formula_override: bool = False
    meta: dict = field(default_factory=dict)


@dataclass
class WriteResult:
    data: bytes
    applied: list[dict]
    skipped: list[dict]


def _sheet_paths(zf: zipfile.ZipFile) -> dict[str, str]:
    wbx = etree.fromstring(zf.read("xl/workbook.xml"))
    rels = etree.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rmap = {r.get("Id"): r.get("Target") for r in rels}
    out = {}
    for s in wbx.find("m:sheets", N):
        target = rmap[s.get(f"{{{RNS}}}id")]
        target = target.lstrip("/")
        out[s.get("name")] = target if target.startswith("xl/") else f"xl/{target}"
    return out


def _cell_value_repr(c) -> object:
    if c is None:
        return None
    t = c.get("t")
    v = c.find("m:v", N)
    if t == "inlineStr":
        return "".join(c.itertext())
    if v is None:
        return None
    return f"<shared string #{v.text}>" if t == "s" else v.text


def _get_or_create_cell(sheet_data, ref: str):
    col, rown = split_ref(ref)
    row = None
    rows = sheet_data.findall("m:row", N)
    for r in rows:
        rn = int(r.get("r"))
        if rn == rown:
            row = r
            break
        if rn > rown:
            row = etree.Element(f"{{{NS}}}row", r=str(rown))
            r.addprevious(row)
            break
    if row is None:
        row = etree.SubElement(sheet_data, f"{{{NS}}}row", r=str(rown))
    target_idx = col_to_idx(col)
    for c in row.findall("m:c", N):
        ccol, _ = split_ref(c.get("r"))
        if ccol == col:
            return c, False
        if col_to_idx(ccol) > target_idx:
            new = etree.Element(f"{{{NS}}}c", r=f"{col}{rown}")
            c.addprevious(new)
            return new, True
    new = etree.SubElement(row, f"{{{NS}}}c", r=f"{col}{rown}")
    # inherit row style if the row has one
    if row.get("s") and row.get("customFormat") == "1":
        new.set("s", row.get("s"))
    return new, True


def _merged_non_anchor(root, ref: str) -> bool:
    col, rown = split_ref(ref)
    ci = col_to_idx(col)
    mc = root.find("m:mergeCells", N)
    if mc is None:
        return False
    for m in mc.findall("m:mergeCell", N):
        a, _, b = m.get("ref").partition(":")
        if not b:
            continue
        (ac, ar), (bc, br) = split_ref(a), split_ref(b)
        if col_to_idx(ac) <= ci <= col_to_idx(bc) and ar <= rown <= br and (ci, rown) != (col_to_idx(ac), ar):
            return True
    return False


def _set_value(c, value) -> None:
    for child in list(c):
        if child.tag in (f"{{{NS}}}v", f"{{{NS}}}is"):
            c.remove(child)
    if value is None:
        c.attrib.pop("t", None)
        return
    if isinstance(value, str):
        c.set("t", "inlineStr")
        is_ = etree.SubElement(c, f"{{{NS}}}is")
        t = etree.SubElement(is_, f"{{{NS}}}t")
        t.text = value
        if value != value.strip():
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        return
    c.attrib.pop("t", None)
    if isinstance(value, (dt.datetime, dt.date)):
        num = excel_serial(value if isinstance(value, dt.date) else value.date())
    elif isinstance(value, bool):
        c.set("t", "b")
        num = int(value)
    else:
        num = Decimal(str(value))
    v = etree.SubElement(c, f"{{{NS}}}v")
    v.text = format(num.normalize(), "f") if isinstance(num, Decimal) else (str(int(num)) if float(num).is_integer() else repr(num))


def write_cells(data: bytes, writes: list[CellWrite]) -> WriteResult:
    zin = zipfile.ZipFile(io.BytesIO(data))
    paths = _sheet_paths(zin)
    by_sheet: dict[str, list[CellWrite]] = {}
    skipped, applied = [], []
    for w in writes:
        if w.sheet not in paths:
            skipped.append({"sheet": w.sheet, "cell": w.ref, "reason": "sheet not found", **w.meta})
            continue
        by_sheet.setdefault(w.sheet, []).append(w)
    modified: dict[str, bytes] = {}
    removed_formula = False
    for sheet, ws_writes in by_sheet.items():
        path = paths[sheet]
        root = etree.fromstring(zin.read(path))
        sd = root.find("m:sheetData", N)
        for w in ws_writes:
            ref = w.ref.replace("$", "").upper()
            if _merged_non_anchor(root, ref):
                skipped.append({"sheet": sheet, "cell": ref, "reason": "inside a merged range (not the anchor cell)", **w.meta})
                continue
            c, created = _get_or_create_cell(sd, ref)
            f = c.find("m:f", N)
            old = _cell_value_repr(c)
            if f is not None:
                if not w.allow_formula_override:
                    skipped.append({"sheet": sheet, "cell": ref, "reason": "formula cell preserved (override not approved)",
                                    "formula": f.text, "would_write": str(w.value), **w.meta})
                    continue
                c.remove(f)
                removed_formula = True
            _set_value(c, w.value)
            applied.append({"sheet": sheet, "cell": ref, "old_value": old, "new_value": None if w.value is None else str(w.value),
                            "formula_overridden": f is not None, "formula": f.text if f is not None else None, **w.meta})
        modified[path] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    # force full recalculation on open; drop calcChain if formulas were removed (Excel rebuilds it)
    wbx = etree.fromstring(zin.read("xl/workbook.xml"))
    calc = wbx.find("m:calcPr", N)
    if calc is None:
        calc = etree.SubElement(wbx, f"{{{NS}}}calcPr")
    calc.set("fullCalcOnLoad", "1")
    modified["xl/workbook.xml"] = etree.tostring(wbx, xml_declaration=True, encoding="UTF-8", standalone=True)
    drop = set()
    if removed_formula and "xl/calcChain.xml" in zin.namelist():
        drop.add("xl/calcChain.xml")
        rels = etree.fromstring(zin.read("xl/_rels/workbook.xml.rels"))
        for r in list(rels):
            if r.get("Target", "").endswith("calcChain.xml"):
                rels.remove(r)
        modified["xl/_rels/workbook.xml.rels"] = etree.tostring(rels, xml_declaration=True, encoding="UTF-8", standalone=True)
        ct = etree.fromstring(zin.read("[Content_Types].xml"))
        for o in list(ct):
            if o.get("PartName") == "/xl/calcChain.xml":
                ct.remove(o)
        modified["[Content_Types].xml"] = etree.tostring(ct, xml_declaration=True, encoding="UTF-8", standalone=True)
    out = _rezip(zin, modified, drop)
    zin.close()
    return WriteResult(out, applied, skipped)


def _rezip(zin: zipfile.ZipFile, modified: dict[str, bytes], drop: set[str] = frozenset()) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename in drop:
                continue
            zout.writestr(item, modified.get(item.filename, zin.read(item.filename)))
    return out.getvalue()


# ------------------------------------------------------------------ recalculation & validation
def recalculate(data: bytes) -> tuple[bytes, dict]:
    """Evaluate every formula with pycel and store results as cached values (formulas untouched)."""
    from openpyxl import load_workbook
    from pycel import ExcelCompiler

    wb = load_workbook(io.BytesIO(data), data_only=False)
    targets = [(ws.title, c.coordinate) for ws in wb.worksheets for row in ws.iter_rows() for c in row
               if isinstance(c.value, str) and c.value.startswith("=")]
    try:
        xl = ExcelCompiler(excel=wb)
    except Exception as exc:  # pragma: no cover
        return data, {"evaluated": 0, "failed": len(targets), "errors": [f"evaluator init failed: {exc}"], "values": {}}
    values, errors = {}, []
    for sheet, ref in targets:
        try:
            v = xl.evaluate(f"'{sheet}'!{ref}")
            values[(sheet, ref)] = v
        except Exception as exc:
            errors.append(f"{sheet}!{ref}: {exc}")
    zin = zipfile.ZipFile(io.BytesIO(data))
    paths = _sheet_paths(zin)
    modified = {}
    for sheet, path in paths.items():
        root = etree.fromstring(zin.read(path))
        changed = False
        for c in root.iter(f"{{{NS}}}c"):
            key = (sheet, c.get("r"))
            if c.find("m:f", N) is None:
                continue
            v_el = c.find("m:v", N)
            if key not in values:
                if v_el is not None:  # stale cache: remove so viewers recalculate
                    c.remove(v_el)
                    changed = True
                continue
            val = values[key]
            if v_el is None:
                v_el = etree.SubElement(c, f"{{{NS}}}v")
            if isinstance(val, bool):
                c.set("t", "b")
                v_el.text = str(int(val))
            elif isinstance(val, (int, float)):
                c.attrib.pop("t", None)
                v_el.text = repr(float(val)) if not float(val).is_integer() else str(int(val))
            elif val is None or val == "":
                c.set("t", "str")
                v_el.text = ""
            elif isinstance(val, str) and val.startswith("#"):
                c.set("t", "e")
                v_el.text = val
            else:
                c.set("t", "str")
                v_el.text = str(val)
            changed = True
        if changed:
            modified[path] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    out = _rezip(zin, modified) if modified else data
    zin.close()
    errs_in_values = [f"{s}!{r} = {v}" for (s, r), v in values.items() if isinstance(v, str) and v.startswith("#")]
    return out, {"evaluated": len(values), "failed": len(errors), "errors": errors[:50], "error_values": errs_in_values[:50],
                 "values": {f"{s}!{r}": (v if isinstance(v, (int, float, str)) or v is None else str(v)) for (s, r), v in values.items()}}


def compare_structure(original: bytes, updated: bytes, overridden: set[tuple[str, str]]) -> dict:
    """Formula integrity and structure preservation checks between original and populated workbook."""
    from openpyxl import load_workbook

    a = load_workbook(io.BytesIO(original), data_only=False)
    b = load_workbook(io.BytesIO(updated), data_only=False)
    issues = []
    if a.sheetnames != b.sheetnames:
        issues.append({"check": "sheet_names", "message": f"Sheet names changed: {a.sheetnames} -> {b.sheetnames}"})
    if set(a.defined_names.keys()) != set(b.defined_names.keys()):
        issues.append({"check": "named_ranges", "message": "Named ranges changed"})
    for n in a.defined_names:
        if n in b.defined_names and a.defined_names[n].attr_text != b.defined_names[n].attr_text:
            issues.append({"check": "named_ranges", "message": f"Named range {n} target changed"})
    formulas_checked = 0
    for ws in a.worksheets:
        wb2 = b[ws.title] if ws.title in b.sheetnames else None
        if wb2 is None:
            continue
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    formulas_checked += 1
                    if (ws.title, c.coordinate) in overridden:
                        continue
                    v2 = wb2[c.coordinate].value
                    if v2 != c.value:
                        issues.append({"check": "formula_integrity", "message": f"{ws.title}!{c.coordinate}: '{c.value}' -> '{v2}'"})
                if c.style_id != wb2[c.coordinate].style_id and c.value is not None:
                    issues.append({"check": "formatting", "message": f"{ws.title}!{c.coordinate} style changed"})
        if len(ws.merged_cells.ranges) != len(wb2.merged_cells.ranges):
            issues.append({"check": "merged_cells", "message": f"Merged ranges changed on {ws.title}"})
    za, zb = zipfile.ZipFile(io.BytesIO(original)), zipfile.ZipFile(io.BytesIO(updated))
    for prefix in ("xl/charts/", "xl/drawings/", "xl/tables/", "xl/pivotTables/", "xl/media/", "xl/vbaProject.bin", "xl/styles.xml"):
        pa = {n: za.read(n) for n in za.namelist() if n.startswith(prefix)}
        pb = {n: zb.read(n) for n in zb.namelist() if n.startswith(prefix)}
        if pa != pb:
            issues.append({"check": "parts_preserved", "message": f"Package parts under {prefix} differ"})
    za.close()
    zb.close()
    return {"formulas_checked": formulas_checked, "issues": issues, "passed": not issues}


def find_check_cells(recalc_values: dict, data: bytes, tolerance: float = 1.0) -> list[dict]:
    """Template self-checks: rows labelled 'difference'/'check'/'variance' must evaluate to ~0."""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=False)
    out = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            lab = row[0].value if row else None
            if not (isinstance(lab, str) and re.search(r"\b(difference|check|variance|unreconciled)\b", lab, re.I)):
                continue
            for c in row[1:]:
                key = f"{ws.title}!{c.coordinate}"
                v = recalc_values.get(key)
                if isinstance(c.value, str) and c.value.startswith("=") and isinstance(v, (int, float)) and abs(v) > tolerance:
                    out.append({"cell": key, "label": lab, "value": v})
    return out
