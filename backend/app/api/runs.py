"""Runs, file uploads, column mapping and the import report (arch 9)."""

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status

from app.api.deps import get_import_service
from app.api.errors import ApiError
from app.api.schemas import (
    ColumnMappingIn,
    FieldInfo,
    FileOut,
    ImportReport,
    InvoiceOut,
    InvoicePage,
    ReplacedFileOut,
    RunCreate,
    RunOut,
)
from app.importers.mapping import FIELDS
from app.services.imports import ImportService, MappingRequest
from app.settings import get_settings

router = APIRouter(tags=["import"])

Service = Depends(get_import_service)


async def _read_limited(upload: UploadFile) -> bytes:
    """Read the upload without holding more than the size limit in memory."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    chunks: list[bytes] = []
    size = 0
    while chunk := await upload.read(1024 * 1024):
        size += len(chunk)
        if size > limit:
            raise ApiError(
                413, "FILE_TOO_LARGE", f"The file is larger than {get_settings().max_upload_mb} MB."
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.get("/import/fields", response_model=list[FieldInfo])
def mapping_fields() -> list[FieldInfo]:
    """Fields a Purchase Register column can be mapped to."""
    return [FieldInfo(name=n, label=s.label, required=s.required) for n, s in FIELDS.items()]


@router.post("/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
def create_run(body: RunCreate, service: ImportService = Service) -> RunOut:
    return RunOut.model_validate(service.create_run(body.return_period, body.buyer_gstin))


@router.get("/runs", response_model=list[RunOut])
def list_runs(service: ImportService = Service) -> list[RunOut]:
    return [RunOut.model_validate(r) for r in service.list_runs()]


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run_id: int, service: ImportService = Service) -> RunOut:
    return RunOut.model_validate(service.get_run(run_id))


@router.post("/runs/{run_id}/files", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def upload_file(
    run_id: int,
    kind: Literal["PURCHASE_REGISTER", "GSTR2B"] = Form(),  # noqa: B008
    file: UploadFile = File(),  # noqa: B008
    service: ImportService = Service,
) -> FileOut:
    run = service.get_run(run_id)
    data = await _read_limited(file)
    return FileOut.model_validate(service.upload(run, kind, file.filename or "upload", data))


@router.put("/runs/{run_id}/files/{file_id}", response_model=FileOut)
async def replace_file(
    run_id: int,
    file_id: int,
    file: UploadFile = File(),  # noqa: B008
    service: ImportService = Service,
) -> FileOut:
    run = service.get_run(run_id)
    data = await _read_limited(file)
    return FileOut.model_validate(service.replace(run, file_id, file.filename or "upload", data))


@router.put("/runs/{run_id}/column-mapping", response_model=FileOut)
def column_mapping(run_id: int, body: ColumnMappingIn, service: ImportService = Service) -> FileOut:
    run = service.get_run(run_id)
    request = MappingRequest(
        file_id=body.file_id,
        mapping=body.mapping,
        sheet=body.sheet,
        header_row=body.header_row,
        options=body.options.model_dump(exclude_none=True),
        save_template=body.save_template,
        template_name=body.template_name,
    )
    return FileOut.model_validate(service.apply_mapping(run, request))


@router.get("/runs/{run_id}/import-report", response_model=ImportReport)
def import_report(run_id: int, service: ImportService = Service) -> ImportReport:
    run = service.get_run(run_id)
    report = service.report(run)
    return ImportReport(
        run=RunOut.model_validate(run),
        files=[FileOut.model_validate(f) for f in report["files"]],
        replaced_files=[ReplacedFileOut.model_validate(f) for f in report["replaced_files"]],
        totals=report["totals"],
        ready_for_matching=report["ready_for_matching"],
    )


@router.get("/runs/{run_id}/invoices", response_model=InvoicePage)
def list_invoices(
    run_id: int,
    source: Literal["BOOKS", "PORTAL"] | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    service: ImportService = Service,
) -> InvoicePage:
    run = service.get_run(run_id)
    items, total = service.list_invoices(run, source, limit, offset)
    return InvoicePage(total=total, items=[InvoiceOut.model_validate(i) for i in items])
