"""Load CSV, XLSX and XLS files into a simple table of raw cell values.

Edge cases: IMP-05 (several sheets), IMP-06 (merged cells, hidden rows), IMP-08 (CSV
encoding and delimiter), IMP-12 (Excel error cells), IMP-27 (unsafe XML).
"""

import csv
import io
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import openpyxl
import xlrd
from xlrd.biffh import XLRDError

from app.importers.files import FileRejected
from app.importers.values import ErrorCell

DELIMITERS = (",", ";", "\t", "|")


@dataclass
class Table:
    rows: list[list[Any]]
    numbers: list[int]  # physical line / row number of each row (1-based)
    ref_prefix: str  # "line:" for CSV, "<sheet>!" for workbooks
    hidden: frozenset[int] = frozenset()

    def ref(self, index: int) -> str:
        return f"{self.ref_prefix}{self.numbers[index]}"

    def index_of_number(self, number: int) -> int | None:
        try:
            return self.numbers.index(number)
        except ValueError:
            return None


@dataclass
class Source:
    """An opened file: its sheets (one for CSV) and a loader per sheet."""

    file_format: str
    sheets: list[str]
    load: Callable[[str], Table]
    encoding: str | None = None
    delimiter: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def _too_many_rows(count: int, max_rows: int) -> None:
    # Header and title rows get some headroom; data-row limit is checked again after parsing.
    if count > max_rows + 100:
        raise FileRejected(
            "TOO_MANY_ROWS", f"The file has more than {max_rows:,} rows. Split it and upload again."
        )


def _decode(data: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding), "utf-8" if encoding == "utf-8-sig" else encoding
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), "latin-1"


def _open_csv(data: bytes, max_rows: int) -> Source:
    text, encoding = _decode(data)
    first_line = text.split("\n", 1)[0]
    delimiter = max(DELIMITERS, key=first_line.count)
    if first_line.count(delimiter) == 0:
        delimiter = ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    rows: list[list[Any]] = []
    numbers: list[int] = []
    start_line = 1
    for row in reader:
        rows.append(list(row))
        numbers.append(start_line)
        start_line = reader.line_num + 1
        _too_many_rows(len(rows), max_rows)
    table = Table(rows, numbers, "line:")
    return Source("CSV", ["(CSV)"], lambda _sheet: table, encoding=encoding, delimiter=delimiter)


def _is_unsafe_xml(exc: BaseException | None) -> bool:
    """defusedxml refusals (DTDs, entities, external references), possibly wrapped."""
    seen = 0
    while exc is not None and seen < 10:
        if type(exc).__module__.startswith("defusedxml"):
            return True
        exc = exc.__cause__ or exc.__context__
        seen += 1
    return False


def _open_xlsx(data: bytes, max_rows: int) -> Source:
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception as exc:
        if _is_unsafe_xml(exc):
            raise FileRejected("UNSAFE_FILE", "The file contains unsafe content.") from exc
        raise FileRejected("FILE_DAMAGED", "The workbook could not be read.") from exc

    def load(sheet: str) -> Table:
        ws = workbook[sheet]
        _too_many_rows(ws.max_row, max_rows)
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        for merged in ws.merged_cells.ranges:  # unmerge: copy the top-left value
            top_left = rows[merged.min_row - 1][merged.min_col - 1]
            for r in range(merged.min_row - 1, min(merged.max_row, len(rows))):
                for c in range(merged.min_col - 1, min(merged.max_col, len(rows[r]))):
                    rows[r][c] = top_left
        hidden = frozenset(n for n, dim in ws.row_dimensions.items() if dim.hidden)
        return Table(rows, list(range(1, len(rows) + 1)), f"{sheet}!", hidden)

    return Source("XLSX", list(workbook.sheetnames), load)


def _open_xls(data: bytes, max_rows: int) -> Source:
    try:
        book = xlrd.open_workbook(file_contents=data, on_demand=True)
    except XLRDError as exc:
        if "encrypt" in str(exc).lower():
            raise FileRejected(
                "PASSWORD_PROTECTED",
                "The workbook is password-protected. Remove the password and upload again.",
            ) from exc
        raise FileRejected("FILE_DAMAGED", "The workbook could not be read.") from exc
    except Exception as exc:
        raise FileRejected("FILE_DAMAGED", "The workbook could not be read.") from exc

    def cell_value(cell: Any) -> Any:
        if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
            return None
        if cell.ctype == xlrd.XL_CELL_DATE:
            return xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)
        if cell.ctype == xlrd.XL_CELL_ERROR:
            return ErrorCell(xlrd.error_text_from_code.get(cell.value, "#ERROR"))
        if cell.ctype == xlrd.XL_CELL_BOOLEAN:
            return bool(cell.value)
        return cell.value

    def load(sheet: str) -> Table:
        ws = book.sheet_by_name(sheet)
        _too_many_rows(ws.nrows, max_rows)
        rows = [[cell_value(c) for c in ws.row(r)] for r in range(ws.nrows)]
        return Table(rows, list(range(1, len(rows) + 1)), f"{sheet}!")

    return Source("XLS", list(book.sheet_names()), load)


def open_source(file_format: str, data: bytes, max_rows: int) -> Source:
    if file_format == "CSV":
        return _open_csv(data, max_rows)
    if file_format == "XLSX":
        return _open_xlsx(data, max_rows)
    if file_format == "XLS":
        return _open_xls(data, max_rows)
    if file_format == "XML":
        from app.importers.tally import open_tally_xml

        return open_tally_xml(data, max_rows)
    raise FileRejected("INVALID_FILE_TYPE", f"{file_format} is not a Purchase Register format.")
