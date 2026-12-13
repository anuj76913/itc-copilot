"""Import service: runs, uploads, column mapping and the import report (arch 6.1, 9)."""

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.common.gstin import clean_gstin, is_valid_gstin
from app.importers.canonical import CanonicalInvoice, RunContext
from app.importers.files import FileRejected, FileStorage, check_upload, sha256_of
from app.importers.mapping import (
    FIELDS,
    auto_map,
    detect_header,
    header_score,
    header_signature,
    headers_of,
    missing_required,
    resolve_tax_mode,
)
from app.importers.portal import GSTR2BJsonParser, PortalParser
from app.importers.register import RegisterResult, RowIssue, parse_register
from app.importers.table import Source, Table, open_source
from app.importers.values import clean_text, is_blank
from app.models import Invoice, MappingTemplate, Organisation, ReconRun, SourceFile, User
from app.services import audit
from app.services.match_store import reset_after_import_change
from app.services.periods import ensure_writable, release_invoices
from app.settings import Settings

KINDS = ("PURCHASE_REGISTER", "GSTR2B")
REPORT_LIST_LIMIT = 1_000
PREVIEW_ROWS = 5
_PERIOD = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_GSTR2B_EXCEL_SHEETS = {"B2B", "B2BA", "B2B-CDNR", "B2B (ITC REVERSAL)"}


@dataclass
class MappingRequest:
    file_id: int
    mapping: dict[str, str]
    sheet: str | None = None
    header_row: int | None = None
    options: dict[str, Any] | None = None
    save_template: bool = False
    template_name: str | None = None


def _today() -> date:
    """Today's date; a function so tests can pin it."""
    return date.today()


def _rejected(exc: FileRejected) -> ApiError:
    return ApiError(exc.status_code, exc.code, exc.message)


def _cell_text(value: Any) -> str:
    if isinstance(value, date):
        return value.isoformat()
    return clean_text(value)[:200]


def _capped(items: list[Any]) -> list[Any]:
    return items[:REPORT_LIST_LIMIT]


def _issue_dict(issue: RowIssue) -> dict[str, Any]:
    return {
        "ref": issue.ref,
        "reason": issue.reason,
        "reasons": issue.reasons,
        "values": issue.values,
    }


class ImportService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        org: Organisation,
        user: User,
        today: date | None = None,
        portal_parser: PortalParser | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.org = org
        self.user = user
        self.today = today or _today()
        self.storage = FileStorage(Path(settings.upload_dir))
        self.portal_parser = portal_parser or GSTR2BJsonParser()

    # --- Runs ------------------------------------------------------------------------

    def create_run(self, return_period: str, buyer_gstin: str) -> ReconRun:
        match = _PERIOD.match(return_period.strip())
        if not match:
            raise ApiError(422, "PERIOD_INVALID", "Return period must look like 2026-11.")
        period = (int(match.group(1)), int(match.group(2)))
        if period > (self.today.year, self.today.month):
            raise ApiError(
                422, "PERIOD_IN_FUTURE", "You cannot reconcile a month that has not started yet."
            )
        gstin = clean_gstin(buyer_gstin)
        if not is_valid_gstin(gstin):
            raise ApiError(422, "GSTIN_INVALID", "The buyer GSTIN is not valid.")
        period_text = f"{period[0]}-{period[1]:02d}"
        previous = self.session.scalars(
            select(ReconRun)
            .where(
                ReconRun.org_id == self.org.id,
                ReconRun.buyer_gstin == gstin,
                ReconRun.return_period == period_text,
            )
            .order_by(ReconRun.version.desc())
        ).first()
        if previous is not None and previous.status == "LOCKED":
            raise ApiError(
                409,
                "PERIOD_LOCKED",
                f"{period_text} is locked. An admin must unlock it before it can be redone.",
                {"run_id": previous.id},
            )
        run = ReconRun(
            org_id=self.org.id,
            buyer_gstin=gstin,
            return_period=period_text,
            version=previous.version + 1 if previous else 1,
            previous_run_id=previous.id if previous else None,
            status="IMPORTED",
            created_by=self.user.id,
        )
        if gstin not in self.org.buyer_gstins:
            self.org.buyer_gstins = [*self.org.buyer_gstins, gstin]
        self.session.add(run)
        self.session.flush()
        audit.record(
            self.session, "RUN_VERSION_CREATED" if previous else "RUN_CREATED",
            org_id=self.org.id, actor=self.user, run=run, period=period_text,
            version=run.version, previous_run_id=run.previous_run_id,
        )  # fmt: skip
        self.session.commit()
        return run

    def list_runs(self) -> list[ReconRun]:
        return list(
            self.session.scalars(
                select(ReconRun)
                .where(ReconRun.org_id == self.org.id)
                .order_by(ReconRun.return_period.desc(), ReconRun.version.desc())
            )
        )

    def get_run(self, run_id: int) -> ReconRun:
        run = self.session.get(ReconRun, run_id)
        if run is None or run.org_id != self.org.id:
            raise ApiError(404, "not_found", "Run not found.")
        return run

    def _ctx(self, run: ReconRun) -> RunContext:
        year, month = run.return_period.split("-")
        return RunContext(run.buyer_gstin, (int(year), int(month)), self.today)

    # --- Files -----------------------------------------------------------------------

    def _active_files(self, run: ReconRun) -> list[SourceFile]:
        return list(
            self.session.scalars(
                select(SourceFile)
                .where(SourceFile.run_id == run.id, SourceFile.replaced_by_id.is_(None))
                .order_by(SourceFile.id)
            )
        )

    def get_file(self, run: ReconRun, file_id: int) -> SourceFile:
        source_file = self.session.get(SourceFile, file_id)
        if source_file is None or source_file.run_id != run.id:
            raise ApiError(404, "not_found", "File not found in this run.")
        return source_file

    def upload(
        self,
        run: ReconRun,
        kind: str,
        filename: str,
        data: bytes,
        previous: SourceFile | None = None,
    ) -> SourceFile:
        ensure_writable(run)
        if kind not in KINDS:
            raise ApiError(422, "KIND_INVALID", f"kind must be one of {', '.join(KINDS)}.")
        safe_name = Path(filename or "upload").name[:255] or "upload"
        try:
            file_format = check_upload(safe_name, data, kind, self.settings.max_upload_mb)
        except FileRejected as exc:
            raise _rejected(exc) from exc
        digest = sha256_of(data)
        active = self._active_files(run)
        if any(f.sha256 == digest for f in active):
            raise ApiError(409, "DUPLICATE_FILE", "This file is already in this run.")
        # A month holds one Purchase Register and one GSTR-2B: a new file of a kind replaces
        # the current one (and any extra copies left from before this rule).
        same_kind = [f for f in active if f.kind == kind]
        if previous is None and same_kind:
            previous = same_kind[-1]
        retired = [f for f in same_kind if previous is not None and f.id != previous.id]

        source_file = SourceFile(
            run_id=run.id,
            kind=kind,
            original_name=safe_name,
            sha256=digest,
            size_bytes=len(data),
            file_format=file_format,
            uploaded_by=self.user.id,
            mapping={},
            options={},
        )
        ctx = self._ctx(run)
        try:
            if kind == "GSTR2B":
                invoices = self._process_portal(source_file, data, ctx)
            else:
                prefer = None
                if previous is not None:
                    prefer = (previous.mapping, previous.options, previous.sheet_name)
                invoices = self._process_register(source_file, data, ctx, prefer=prefer)
        except FileRejected as exc:
            raise _rejected(exc) from exc

        release_invoices(self.session, run, removing=previous is not None)
        source_file.storage_id = self.storage.save(data)
        reset_after_import_change(self.session, run)
        self.session.add(source_file)
        self.session.flush()
        self._store_invoices(run, source_file, invoices)
        for old in [previous, *retired] if previous is not None else []:
            old.replaced_by_id = source_file.id
            self.session.execute(delete(Invoice).where(Invoice.source_file_id == old.id))
        audit.record(
            self.session, "FILE_REPLACED" if previous else "FILE_UPLOADED", org_id=self.org.id,
            actor=self.user, run=run, file_id=source_file.id, kind=kind,
            sha256=digest, rows=len(invoices),
            replaced_file_id=previous.id if previous else None,
        )  # fmt: skip
        self.session.commit()
        return source_file

    def replace(self, run: ReconRun, file_id: int, filename: str, data: bytes) -> SourceFile:
        previous = self.get_file(run, file_id)
        if previous.replaced_by_id is not None:
            raise ApiError(409, "FILE_ALREADY_REPLACED", "This file was already replaced.")
        return self.upload(run, previous.kind, filename, data, previous=previous)

    def apply_mapping(self, run: ReconRun, request: MappingRequest) -> SourceFile:
        ensure_writable(run)
        source_file = self.get_file(run, request.file_id)
        if source_file.kind != "PURCHASE_REGISTER":
            raise ApiError(422, "NOT_A_REGISTER", "Column mapping applies to Purchase Registers.")
        if source_file.replaced_by_id is not None:
            raise ApiError(409, "FILE_ALREADY_REPLACED", "This file was replaced; map the new one.")
        unknown = sorted(set(request.mapping) - set(FIELDS))
        if unknown:
            raise ApiError(
                422, "MAPPING_INVALID", "Unknown fields in mapping.", {"fields": unknown}
            )
        try:
            data = self.storage.load(source_file.storage_id)
        except FileNotFoundError as exc:
            # On hosts without a persistent disk (Render Free) stored files vanish on restart.
            raise ApiError(
                409,
                "FILE_NOT_STORED",
                "The original file is no longer stored on this server. Upload it again with "
                "Replace with corrected file.",
            ) from exc
        try:
            invoices = self._process_register(
                source_file,
                data,
                self._ctx(run),
                sheet=request.sheet,
                header_row=request.header_row,
                mapping=request.mapping,
                options=request.options or {},
                confirm=True,
            )
        except FileRejected as exc:
            raise _rejected(exc) from exc
        release_invoices(self.session, run, removing=True)
        reset_after_import_change(self.session, run)
        self._store_invoices(run, source_file, invoices)
        if request.save_template:
            self._save_template(source_file, request.template_name)
        audit.record(self.session, "MAPPING_CHANGED", org_id=self.org.id, actor=self.user,
                     run=run, file_id=source_file.id, rows=len(invoices))  # fmt: skip
        self.session.commit()
        return source_file

    # --- Register / portal processing ------------------------------------------------

    def _choose_sheet(self, source: Source, requested: str | None) -> tuple[str, Table]:
        if requested is not None:
            if requested not in source.sheets:
                raise ApiError(422, "SHEET_NOT_FOUND", f"Sheet '{requested}' not found.")
            return requested, source.load(requested)
        best: tuple[int, str, Table] | None = None
        for sheet in source.sheets:
            table = source.load(sheet)
            index = detect_header(table)
            score = header_score(table.rows[index]) if index is not None else 0
            if best is None or score > best[0]:
                best = (score, sheet, table)
        if best is None:
            raise FileRejected("EMPTY_FILE", "The workbook has no sheets.")
        return best[1], best[2]

    def _process_register(
        self,
        source_file: SourceFile,
        data: bytes,
        ctx: RunContext,
        *,
        sheet: str | None = None,
        header_row: int | None = None,
        mapping: dict[str, str] | None = None,
        options: dict[str, Any] | None = None,
        confirm: bool = False,
        prefer: tuple[dict[str, str], dict[str, Any], str | None] | None = None,
    ) -> list[CanonicalInvoice]:
        source = open_source(source_file.file_format, data, self.settings.max_rows_per_file)
        upper_sheets = {s.strip().upper() for s in source.sheets}
        if len(upper_sheets & _GSTR2B_EXCEL_SHEETS) >= 2:
            raise FileRejected(
                "WRONG_SLOT",
                "This looks like a GSTR-2B Excel download. Upload the GSTR-2B JSON file "
                "in the GSTR-2B / IMS box instead.",
            )
        if sheet is None and prefer is not None and prefer[2] in source.sheets:
            sheet = prefer[2]
        sheet_name, table = self._choose_sheet(source, sheet)
        if all(all(is_blank(c) for c in row) for row in table.rows):
            raise FileRejected("EMPTY_FILE", "No invoices found: the file has no data.")

        header_guessed = False
        if header_row is not None:
            header_index = table.index_of_number(header_row)
            if header_index is None:
                raise ApiError(422, "HEADER_ROW_INVALID", f"Row {header_row} does not exist.")
        else:
            detected = detect_header(table)
            if detected is None:
                # No known column names: assume the first non-blank row is the header and
                # let the user map the columns (or pick another header row).
                detected = next(i for i, r in enumerate(table.rows) if not all(map(is_blank, r)))
                header_guessed = True
            header_index = detected

        source_file.sheet_name = sheet_name if source_file.file_format != "CSV" else None
        source_file.encoding = source.encoding
        source_file.delimiter = source.delimiter
        report: dict[str, Any] = {
            "sheets": source.sheets if source_file.file_format != "CSV" else [],
            "sheet": source_file.sheet_name,
            "encoding": source.encoding,
            "delimiter": source.delimiter,
            "header_guessed": header_guessed,
            "notes": [],
            **source.extra,  # e.g. Tally XML: vouchers read, skipped, ledger classification
        }

        headers = headers_of(table, header_index)
        signature = header_signature(headers)
        template = None
        if mapping is None:
            if prefer is not None and set(prefer[0].values()) <= set(headers):
                mapping, options = dict(prefer[0]), dict(prefer[1])
            else:
                template = self.session.scalars(
                    select(MappingTemplate).where(
                        MappingTemplate.org_id == self.org.id,
                        MappingTemplate.header_signature == signature,
                    )
                ).first()
                if template is not None:
                    mapping, options = dict(template.mapping), dict(template.options)
                else:
                    mapping = auto_map(headers)
        options = dict(options or {})
        missing_headers = sorted({h for h in mapping.values() if h not in headers})
        if missing_headers:
            raise ApiError(
                422,
                "MAPPING_INVALID",
                "Some mapped columns are not in the header row.",
                {"headers": missing_headers},
            )
        tax_mode = resolve_tax_mode(mapping, options.get("tax_mode"))
        missing = missing_required(mapping, tax_mode)

        source_file.header_row = table.numbers[header_index]
        source_file.mapping = mapping
        source_file.options = options
        source_file.mapping_template_id = template.id if template else None
        report |= {
            "header_row": table.numbers[header_index],
            "headers": headers,
            "header_signature": signature,
            "preview": self._preview(table, header_index + 1, PREVIEW_ROWS),
            "tax_mode": tax_mode,
            "template": {"id": template.id, "name": template.name} if template else None,
            "missing_required": missing,
        }
        if missing:
            if confirm:
                raise ApiError(
                    422,
                    "MAPPING_INCOMPLETE",
                    "Map every required column before confirming.",
                    {"missing": missing},
                )
            source_file.status = "NEEDS_MAPPING"
            source_file.mapping_confirmed = False
            report["counts"] = {}
            source_file.import_report = report
            return []

        result = parse_register(
            table, header_index, mapping, options, ctx, self.settings.max_rows_per_file
        )
        if result.data_rows == 0:
            if confirm:
                raise ApiError(
                    422, "NO_DATA_ROWS", "No invoice rows were found below the header row."
                )
            raise FileRejected("EMPTY_FILE", "No invoices found: the file has headers only.")
        source_file.status = "PARSED"
        source_file.mapping_confirmed = confirm or bool(template)
        report |= self._register_report(result)
        source_file.import_report = report
        return result.invoices

    def _register_report(self, result: RegisterResult) -> dict[str, Any]:
        return {
            "notes": result.notes,
            "counts": {
                "data_rows": result.data_rows,
                "invoices": len(result.invoices),
                "invalid": len(result.invalid),
                "skipped": len(result.skipped),
                "left_out": len(result.left_out),
                "warnings": len(result.warnings),
                "not_applicable": sum(1 for i in result.invoices if i.not_applicable_reason),
            },
            "skipped_rows": _capped(result.skipped),
            "invalid_rows": _capped([_issue_dict(i) for i in result.invalid]),
            "left_out_rows": _capped(result.left_out),
            "warnings": _capped(result.warnings),
        }

    def _preview(self, table: Table, start: int, count: int) -> list[dict[str, Any]]:
        return [
            {"row": table.numbers[i], "cells": [_cell_text(c) for c in table.rows[i]]}
            for i in range(start, min(start + count, len(table.rows)))
        ]

    def _process_portal(
        self, source_file: SourceFile, data: bytes, ctx: RunContext
    ) -> list[CanonicalInvoice]:
        result = self.portal_parser.parse(data, ctx)
        source_file.status = "PARSED"
        source_file.mapping_confirmed = True
        not_applicable = sum(1 for i in result.invoices if i.not_applicable_reason)
        source_file.import_report = {
            "portal": {
                "period": result.period,
                "buyer_gstin": result.buyer_gstin,
                "sections": result.sections,
                "not_reconciled": result.not_reconciled,
            },
            "notes": [
                f"{count} {section.upper()} record(s) are not reconciled in this version."
                for section, count in result.not_reconciled.items()
            ],
            "counts": {
                "invoices": len(result.invoices),
                "invalid": 0,
                "not_applicable": not_applicable,
            },
            "invalid_rows": [],
            "skipped_rows": [],
            "left_out_rows": [],
            "warnings": [],
        }
        return result.invoices

    def _store_invoices(
        self, run: ReconRun, source_file: SourceFile, invoices: list[CanonicalInvoice]
    ) -> None:
        self.session.execute(delete(Invoice).where(Invoice.source_file_id == source_file.id))
        self.session.add_all(
            Invoice(
                run_id=run.id,
                source_file_id=source_file.id,
                source=c.source,
                buyer_gstin=c.buyer_gstin,
                supplier_gstin=c.supplier_gstin,
                supplier_pan=c.supplier_pan,
                supplier_name=c.supplier_name,
                invoice_no_raw=c.invoice_no_raw,
                invoice_date=c.invoice_date,
                financial_year=c.financial_year,
                doc_type=c.doc_type,
                portal_section=c.portal_section,
                amends_invoice_no=c.amends_invoice_no,
                amends_invoice_date=c.amends_invoice_date,
                reverse_charge=c.reverse_charge,
                itc_available=c.itc_available,
                itc_unavailable_reason=c.itc_unavailable_reason,
                taxable_value=c.taxable_value,
                igst=c.igst,
                cgst=c.cgst,
                sgst=c.sgst,
                cess=c.cess,
                total_tax=c.total_tax,
                invoice_value=c.value,
                tax_computed=c.tax_computed,
                tax_heads_known=c.tax_heads_known,
                not_applicable_reason=c.not_applicable_reason,
                source_row_ref=c.source_row_ref[:300],
                validation_warnings=c.warnings,
            )
            for c in invoices
        )

    def _save_template(self, source_file: SourceFile, name: str | None) -> None:
        signature = source_file.import_report.get("header_signature")
        if not signature:
            return
        template = self.session.scalars(
            select(MappingTemplate).where(
                MappingTemplate.org_id == self.org.id,
                MappingTemplate.header_signature == signature,
            )
        ).first()
        if template is None:
            template = MappingTemplate(org_id=self.org.id, header_signature=signature)
            self.session.add(template)
        template.name = (name or f"Mapping from {source_file.original_name}")[:200]
        template.sheet_name = source_file.sheet_name
        template.mapping = dict(source_file.mapping)
        template.options = dict(source_file.options)
        self.session.flush()
        source_file.mapping_template_id = template.id
        source_file.import_report = {
            **source_file.import_report,
            "template": {"id": template.id, "name": template.name},
        }

    # --- Reports ---------------------------------------------------------------------

    def report(self, run: ReconRun) -> dict[str, Any]:
        active = self._active_files(run)
        replaced = list(
            self.session.scalars(
                select(SourceFile).where(
                    SourceFile.run_id == run.id, SourceFile.replaced_by_id.is_not(None)
                )
            )
        )
        counts = dict(
            self.session.execute(
                select(Invoice.source, func.count())
                .where(Invoice.run_id == run.id)
                .group_by(Invoice.source)
            ).all()
        )
        books = [f for f in active if f.kind == "PURCHASE_REGISTER"]
        portal = [f for f in active if f.kind == "GSTR2B"]
        needs_mapping = [f.id for f in books if f.status == "NEEDS_MAPPING"]
        ready = bool(books) and bool(portal) and not needs_mapping
        return {
            "files": active,
            "replaced_files": replaced,
            "totals": {
                "books_invoices": counts.get("BOOKS", 0),
                "portal_invoices": counts.get("PORTAL", 0),
                "invalid_rows": sum(
                    f.import_report.get("counts", {}).get("invalid", 0) for f in active
                ),
                "files_needing_mapping": needs_mapping,
                "unconfirmed_mappings": [f.id for f in books if not f.mapping_confirmed],
            },
            "ready_for_matching": ready,
        }

    def list_invoices(
        self, run: ReconRun, source: str | None, limit: int, offset: int
    ) -> tuple[list[Invoice], int]:
        query = select(Invoice).where(Invoice.run_id == run.id)
        if source:
            query = query.where(Invoice.source == source)
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self.session.scalars(query.order_by(Invoice.id).limit(limit).offset(offset))
        return list(rows), total
