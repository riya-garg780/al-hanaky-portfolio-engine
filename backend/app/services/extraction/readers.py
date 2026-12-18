"""File readers: turn PDF / scanned PDF / image / Excel / CSV bytes into pages of text and tables.

Each table cell keeps a reference (page/table/row/col or sheet!cell) so every value is traceable.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

from ...config import get_settings

SUPPORTED_EXTENSIONS = {".pdf": "pdf", ".xlsx": "xlsx", ".xlsm": "xlsx", ".xls": "xls", ".csv": "csv", ".txt": "csv",
                        ".png": "image", ".jpg": "image", ".jpeg": "image", ".tif": "image", ".tiff": "image",
                        ".bmp": "image", ".gif": "image", ".webp": "image"}


class UnsupportedDocument(Exception):
    pass


@dataclass
class Cell:
    value: object
    ref: str
    fmt: str | None = None  # spreadsheet number format (e.g. '0.00%')


@dataclass
class Table:
    rows: list[list[Cell]]
    ref: str  # e.g. "p2 table 1" or "Sheet 'Holdings'"
    source: str = "table"  # table | sheet | csv


@dataclass
class Page:
    number: int
    text: str
    tables: list[Table] = field(default_factory=list)
    ocr: bool = False
    ocr_confidence: float | None = None
    name: str | None = None


@dataclass
class DocumentContent:
    file_type: str
    pages: list[Page]
    warnings: list[str] = field(default_factory=list)

    @property
    def full_text(self) -> str:
        return "\n".join(p.text for p in self.pages)

    @property
    def used_ocr(self) -> bool:
        return any(p.ocr for p in self.pages)


def detect_file_type(filename: str, data: bytes) -> str:
    ext = "." + filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if data[:4] == b"%PDF":
        return "pdf"
    if data[:2] == b"PK" and ext in (".xlsx", ".xlsm"):
        return "xlsx"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "xls"
    if data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff" or data[:4] in (b"II*\x00", b"MM\x00*"):
        return "image"
    if ext in SUPPORTED_EXTENSIONS:
        return SUPPORTED_EXTENSIONS[ext]
    raise UnsupportedDocument(f"Unsupported file format: {filename}")


# ------------------------------------------------------------------ OCR
def ocr_image(img) -> tuple[str, float]:
    import pytesseract

    pytesseract.pytesseract.tesseract_cmd = get_settings().tesseract_cmd
    cfg = "--psm 6"
    data = pytesseract.image_to_data(img, lang=get_settings().ocr_lang, config=cfg, output_type=pytesseract.Output.DICT)
    confs = [float(c) for c, t in zip(data["conf"], data["text"]) if str(t).strip() and float(c) >= 0]
    lines: dict[tuple, list[tuple[int, int, int, str]]] = {}
    for i, t in enumerate(data["text"]):
        if not str(t).strip():
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append((data["left"][i], data["width"][i], data["height"][i], t))
    out_lines = []
    for _, ws in sorted(lines.items()):
        ws.sort()
        parts, prev_end = [], None
        for left, width, height, t in ws:
            if prev_end is not None:
                # wide horizontal gap = column separator
                parts.append("  " if left - prev_end > max(2.5 * height, 30) else " ")
            parts.append(t)
            prev_end = left + width
        out_lines.append("".join(parts))
    text = "\n".join(out_lines)
    return text, (sum(confs) / len(confs) / 100.0) if confs else 0.0


def _prep_for_ocr(img):
    from PIL import ImageOps

    g = ImageOps.grayscale(img)
    if g.width < 1600:
        scale = 1600 / g.width
        g = g.resize((int(g.width * scale), int(g.height * scale)))
    return g


# ------------------------------------------------------------------ readers
def read_pdf(data: bytes) -> DocumentContent:
    import pdfplumber
    import pypdfium2 as pdfium

    pages: list[Page] = []
    warnings: list[str] = []
    scanned_pages = 0
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for i, p in enumerate(pdf.pages, 1):
            text = p.extract_text() or ""
            tables = []
            for ti, raw in enumerate(p.extract_tables() or [], 1):
                rows = [[Cell((c or "").strip() if isinstance(c, str) else c, f"p{i} t{ti} r{ri} c{ci}")
                         for ci, c in enumerate(r, 1)] for ri, r in enumerate(raw, 1)]
                tables.append(Table(rows, f"page {i}, table {ti}"))
            pages.append(Page(i, text, tables))
    for page in pages:
        if len(re.sub(r"\s", "", page.text)) < 25:
            scanned_pages += 1
            try:
                doc = pdfium.PdfDocument(data)
                img = doc[page.number - 1].render(scale=300 / 72).to_pil()
                page.text, page.ocr_confidence = ocr_image(_prep_for_ocr(img))
                page.ocr = True
                page.tables = []
            except Exception as exc:  # pragma: no cover - environment dependent
                warnings.append(f"OCR failed on page {page.number}: {exc}")
    ft = "scanned_pdf" if scanned_pages and scanned_pages == len(pages) else "pdf"
    return DocumentContent(ft, pages, warnings)


def read_image(data: bytes) -> DocumentContent:
    from PIL import Image

    img = Image.open(io.BytesIO(data))
    frames = []
    try:
        while True:
            frames.append(img.copy().convert("RGB"))
            img.seek(img.tell() + 1)
    except EOFError:
        pass
    pages = []
    for i, f in enumerate(frames, 1):
        text, conf = ocr_image(_prep_for_ocr(f))
        pages.append(Page(i, text, [], True, conf))
    return DocumentContent("image", pages)


def _sheet_rows_to_table(name: str, rows: list[list[Cell]]) -> Table:
    return Table(rows, f"sheet '{name}'", "sheet")


def read_xlsx(data: bytes) -> DocumentContent:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    pages = []
    for i, ws in enumerate(wb.worksheets, 1):
        rows: list[list[Cell]] = []
        lines = []
        for r in ws.iter_rows():
            cells = [Cell(c.value, f"{ws.title}!{c.coordinate}", getattr(c, "number_format", None))
                     for c in r if hasattr(c, "coordinate")]
            if not cells:
                continue
            rows.append(cells)
            vals = [str(c.value) for c in cells if c.value not in (None, "")]
            if vals:
                lines.append("  ".join(vals))
        pages.append(Page(i, "\n".join(lines), [_sheet_rows_to_table(ws.title, rows)], name=ws.title))
    wb.close()
    return DocumentContent("xlsx", pages)


def read_xls(data: bytes) -> DocumentContent:
    import xlrd

    book = xlrd.open_workbook(file_contents=data)
    pages = []
    for i, sh in enumerate(book.sheets(), 1):
        rows, lines = [], []
        for r in range(sh.nrows):
            cells = []
            for c in range(sh.ncols):
                v = sh.cell_value(r, c)
                if sh.cell_type(r, c) == xlrd.XL_CELL_DATE:
                    v = xlrd.xldate.xldate_as_datetime(v, book.datemode)
                cells.append(Cell(v, f"{sh.name}!{xlrd.formula.colname(c)}{r + 1}"))
            rows.append(cells)
            vals = [str(c.value) for c in cells if c.value not in (None, "")]
            if vals:
                lines.append("  ".join(vals))
        pages.append(Page(i, "\n".join(lines), [_sheet_rows_to_table(sh.name, rows)], name=sh.name))
    return DocumentContent("xls", pages)


def read_csv(data: bytes) -> DocumentContent:
    text = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise UnsupportedDocument("Could not decode CSV")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = []
    lines = []
    for ri, r in enumerate(csv.reader(io.StringIO(text), dialect), 1):
        rows.append([Cell(v.strip(), f"row {ri} col {ci}") for ci, v in enumerate(r, 1)])
        if any(v.strip() for v in r):
            lines.append("  ".join(v.strip() for v in r if v.strip()))
    return DocumentContent("csv", [Page(1, "\n".join(lines), [Table(rows, "csv", "csv")])])


def read_document(filename: str, data: bytes) -> DocumentContent:
    ft = detect_file_type(filename, data)
    if ft == "pdf":
        return read_pdf(data)
    if ft == "xlsx":
        return read_xlsx(data)
    if ft == "xls":
        return read_xls(data)
    if ft == "csv":
        return read_csv(data)
    if ft == "image":
        return read_image(data)
    raise UnsupportedDocument(f"Unsupported file type {ft}")
