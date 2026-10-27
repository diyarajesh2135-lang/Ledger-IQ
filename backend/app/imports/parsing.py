"""Reading uploaded transaction files into header + string rows.

Nothing here interprets financial meaning; it only turns bytes into a table of
strings while recording how it did so (encoding, delimiter, header row), so the
mapping and validation steps can be explained and repeated exactly.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from app.imports.fields import SYNONYMS, normalise_header

TEXT_EXTENSIONS = {".csv", ".txt", ".tsv"}
EXCEL_EXTENSIONS = {".xlsx"}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | EXCEL_EXTENSIONS
_ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "latin-1")


class ParseError(Exception):
    """The file cannot be read as a table; the message is safe to show."""


@dataclass
class ParsedTable:
    headers: List[str]
    rows: List[List[str]]              # data rows only, padded to len(headers)
    source_rows: List[int]             # 1-based line/row number in the original file
    encoding: Optional[str]
    delimiter: Optional[str]
    header_row: int                    # 0-based index of the header within the file
    notes: List[str] = field(default_factory=list)


def _decode(content: bytes) -> Tuple[str, str, List[str]]:
    if b"\x00" in content[:4096]:
        raise ParseError("This file looks binary, not a text CSV. Export the statement as CSV (or XLSX) and try again.")
    notes: List[str] = []
    for encoding in _ENCODINGS:
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if encoding in ("cp1252", "latin-1"):
            notes.append(f"The file is not UTF-8; it was read as {encoding.upper()}. Check that names with special characters look right.")
        return text, encoding, notes
    raise ParseError("The file's text encoding could not be read.")  # pragma: no cover - latin-1 always decodes


def _sniff_delimiter(text: str) -> str:
    sample = "\n".join(text.splitlines()[:50])
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        counts = {d: sample.count(d) for d in (",", ";", "\t", "|")}
        best = max(counts, key=counts.get)
        return best if counts[best] else ","


def _header_score(cells: List[str]) -> int:
    known = {syn for syns in SYNONYMS.values() for syn in syns}
    return sum(1 for c in cells if normalise_header(c) in known)


def detect_header_row(raw_rows: List[List[str]], limit: int = 25) -> int:
    """First row (within `limit`) that looks like a header; preamble lines above it are skipped."""
    best, best_score = None, 0
    for index, row in enumerate(raw_rows[:limit]):
        cells = [c for c in row if c.strip()]
        if len(cells) < 2:
            continue
        score = _header_score(row)
        if score >= 2 and score > best_score:
            best, best_score = index, score
            if score >= 3:
                break
    if best is not None:
        return best
    for index, row in enumerate(raw_rows):
        if sum(1 for c in row if c.strip()) >= 2:
            return index
    raise ParseError("No header row was found. The first row of the table should name the columns.")


def _dedupe_headers(headers: List[str]) -> List[str]:
    seen: dict = {}
    out = []
    for i, h in enumerate(headers):
        name = " ".join(str(h).split()) or f"Column {i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name} ({seen[name]})"
        else:
            seen[name] = 1
        out.append(name)
    return out


def _table(raw_rows: List[List[str]], header_row: Optional[int], encoding, delimiter, notes, row_offset: int = 1) -> ParsedTable:
    if not raw_rows:
        raise ParseError("The file is empty.")
    header_index = detect_header_row(raw_rows) if header_row is None else header_row
    if header_index >= len(raw_rows):
        raise ParseError("The chosen header row is beyond the end of the file.")
    headers = _dedupe_headers(raw_rows[header_index])
    width = len(headers)
    rows, source_rows = [], []
    for offset, row in enumerate(raw_rows[header_index + 1:], start=header_index + 1):
        cells = [str(c) if c is not None else "" for c in row]
        if not any(c.strip() for c in cells):
            continue  # blank line
        if len(cells) > width and any(c.strip() for c in cells[width:]):
            notes.append(f"Row {offset + row_offset} has more cells than the header; the extra cells were ignored.")
        cells = (cells + [""] * width)[:width]
        rows.append([c.strip() for c in cells])
        source_rows.append(offset + row_offset)
    if header_index:
        notes.append(f"{header_index} line(s) above the header were skipped.")
    return ParsedTable(headers, rows, source_rows, encoding, delimiter, header_index, notes)


def parse_file(content: bytes, extension: str, header_row: Optional[int] = None, max_rows: Optional[int] = None) -> ParsedTable:
    extension = extension.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ParseError(f"Unsupported file type {extension or '(none)'}. Upload a CSV, TSV or XLSX file.")
    if extension in EXCEL_EXTENSIONS:
        try:
            from openpyxl import load_workbook
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            sheet = workbook.worksheets[0]
            raw_rows = [["" if v is None else (v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else str(v)) for v in row]
                        for row in sheet.iter_rows(values_only=True)]
        except Exception as exc:  # noqa: BLE001 - any openpyxl failure means "cannot read"
            raise ParseError("The Excel file could not be read. Save it again as .xlsx or export it as CSV.") from exc
        notes = ["Only the first worksheet was read."] if len(workbook.worksheets) > 1 else []
        table = _table(raw_rows, header_row, None, None, notes)
    else:
        text, encoding, notes = _decode(content)
        delimiter = "\t" if extension == ".tsv" else _sniff_delimiter(text)
        try:
            raw_rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        except csv.Error as exc:
            raise ParseError(f"The file is not valid CSV: {exc}.") from exc
        table = _table(raw_rows, header_row, encoding, delimiter, notes)
    if not table.rows:
        raise ParseError("The file has a header but no data rows.")
    if max_rows and len(table.rows) > max_rows:
        raise ParseError(f"The file has {len(table.rows):,} rows; the limit is {max_rows:,}. Split it into smaller files.")
    return table


_WS = re.compile(r"\s+")


def norm_text(value: str) -> str:
    return _WS.sub(" ", (value or "").strip().lower())
