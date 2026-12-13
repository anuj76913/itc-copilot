"""Request and response models for the import API (arch 9)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class RunCreate(BaseModel):
    return_period: str = Field(examples=["2026-11"])
    buyer_gstin: str = Field(max_length=40)


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    buyer_gstin: str
    return_period: str
    version: int
    previous_run_id: int | None
    status: str
    created_at: datetime
    locked_at: datetime | None = None
    unlocked_at: datetime | None = None
    unlock_reason: str | None = None


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    original_name: str
    file_format: str
    size_bytes: int
    status: str
    sheet_name: str | None
    header_row: int | None
    encoding: str | None
    delimiter: str | None
    mapping: dict[str, str]
    options: dict[str, Any]
    mapping_confirmed: bool
    replaced_by_id: int | None
    uploaded_at: datetime
    report: dict[str, Any] = Field(validation_alias="import_report")


class ReplacedFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    original_name: str
    replaced_by_id: int | None
    uploaded_at: datetime


class ImportTotals(BaseModel):
    books_invoices: int
    portal_invoices: int
    invalid_rows: int
    files_needing_mapping: list[int]
    unconfirmed_mappings: list[int]


class ImportReport(BaseModel):
    run: RunOut
    files: list[FileOut]
    replaced_files: list[ReplacedFileOut]
    totals: ImportTotals
    ready_for_matching: bool


class MappingOptions(BaseModel):
    tax_mode: Literal["HEADS", "COMBINED", "TOTAL", "RATE"] | None = None
    group_lines: bool = False


class ColumnMappingIn(BaseModel):
    file_id: int
    mapping: dict[str, str]
    sheet: str | None = None
    header_row: int | None = Field(default=None, ge=1)
    options: MappingOptions = MappingOptions()
    save_template: bool = False
    template_name: str | None = Field(default=None, max_length=200)


class FieldInfo(BaseModel):
    name: str
    label: str
    required: bool


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    source_file_id: int
    supplier_gstin: str | None
    supplier_name: str | None
    invoice_no_raw: str
    invoice_date: date
    financial_year: str
    doc_type: str
    portal_section: str | None
    amends_invoice_no: str | None
    amends_invoice_date: date | None
    reverse_charge: bool
    itc_available: bool
    itc_unavailable_reason: str | None
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal
    total_tax: Decimal
    invoice_value: Decimal
    tax_computed: bool
    tax_heads_known: bool
    not_applicable_reason: str | None
    source_row_ref: str
    validation_warnings: list[str]


class InvoicePage(BaseModel):
    total: int
    items: list[InvoiceOut]
