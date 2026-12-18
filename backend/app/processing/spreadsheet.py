"""Spreadsheet processing: XLSX and XLS (via the Rust-based calamine reader) and CSV, every sheet.

Each sheet becomes one PageContent with:
- `rows`: the cleaned cell grid (used later for PDF-vs-Excel cross verification), and
- `text`: a pipe-separated rendering the AI extractor can read.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import math
import zipfile

import pandas as pd

from ..config import processing_settings as cfg
from .types import DocumentProcessingError, FileType, PageContent, ProcessingErrorCode


def _cell_to_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        if value.is_integer():
            return str(int(value))
        return f"{value:.10g}"
    if isinstance(value, (pd.Timestamp, dt.datetime)):
        return value.date().isoformat() if value.time() == dt.time(0) else value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value).strip()


def _clean_grid(rows: list[list]) -> list[list[str]]:
    grid = [[_cell_to_str(c) for c in row] for row in rows]
    grid = [row for row in grid if any(c for c in row)]  # drop blank rows
    if not grid:
        return []
    width = max(len(r) for r in grid)
    grid = [r + [""] * (width - len(r)) for r in grid]
    keep = [j for j in range(width) if any(r[j] for r in grid)]  # drop blank columns
    return [[r[j] for j in keep] for r in grid]


def _grid_to_text(grid: list[list[str]], limit: int) -> tuple[str, bool]:
    truncated = len(grid) > limit
    lines = [" | ".join(row).rstrip(" |") for row in grid[:limit]]
    return "\n".join(lines), truncated


def _sheet_page(index: int, name: str, raw_rows: list[list], total_sheets: int) -> PageContent:
    grid = _clean_grid(raw_rows)
    text, truncated = _grid_to_text(grid, cfg.max_sheet_rows_as_text)
    warnings = []
    if not grid:
        warnings.append("Sheet is empty.")
    if truncated:
        warnings.append(
            f"Sheet has {len(grid)} rows; first {cfg.max_sheet_rows_as_text} included in text, all rows kept as data."
        )
    label = f"sheet: {name}" if total_sheets > 1 or name != "csv" else "csv"
    return PageContent(index=index, label=label, text=text, method="spreadsheet", rows=grid, warnings=warnings)


def _read_excel(data: bytes, filename: str, file_type: FileType) -> list[PageContent]:
    try:
        # calamine reads both .xlsx and legacy .xls, is several times faster than openpyxl/xlrd on big
        # workbooks, and returns the cached result of formulas (what a person sees in Excel).
        # header=None keeps every row: invoice sheets rarely have a clean header on row 1.
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, header=None, dtype=object, engine="calamine")
    except (zipfile.BadZipFile, KeyError, ValueError, OSError, EOFError) as exc:
        raise DocumentProcessingError(
            ProcessingErrorCode.CORRUPTED_FILE, f"'{filename}' is a damaged spreadsheet and could not be opened."
        ) from exc
    except Exception as exc:  # noqa: BLE001 - xlrd raises its own error classes
        msg = str(exc).lower()
        code = ProcessingErrorCode.PASSWORD_PROTECTED if "encrypt" in msg or "password" in msg else ProcessingErrorCode.CORRUPTED_FILE
        raise DocumentProcessingError(code, f"'{filename}' could not be opened: {exc}") from exc

    total = len(sheets)
    return [
        _sheet_page(i + 1, str(name), df.where(pd.notna(df), None).values.tolist(), total)
        for i, (name, df) in enumerate(sheets.items())
    ]


def _decode_text(data: bytes) -> tuple[str, list[str]]:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc), ([] if enc == "utf-8-sig" else [f"CSV is not UTF-8; decoded as {enc}."])
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace"), ["CSV has invalid characters; some may be shown as '?'."]


def _read_csv(data: bytes) -> tuple[list[PageContent], list[str]]:
    text, warnings = _decode_text(data)
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))  # ragged rows are normal; _clean_grid pads them
    return [_sheet_page(1, "csv", rows, 1)], warnings


def process_spreadsheet(data: bytes, filename: str, file_type: FileType) -> tuple[list[PageContent], list[str]]:
    if file_type == FileType.CSV:
        return _read_csv(data)
    return _read_excel(data, filename, file_type), []
