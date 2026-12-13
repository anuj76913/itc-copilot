"""Supplier reminder endpoints (arch 9; Phase 5): draft, list, edit/mark, invoice list,
supplier profile."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.api.deps import RequestContext, get_context, get_import_service
from app.services import audit
from app.services.imports import ImportService
from app.services.periods import quarterly_suggestion
from app.services.reminders import ReminderService, serialise_message
from app.settings import get_settings

router = APIRouter(tags=["reminders"])


def get_reminder_service(ctx: RequestContext = Depends(get_context)) -> ReminderService:  # noqa: B008
    return ReminderService(ctx.session, get_settings(), ctx.org, ctx.user)


Reminders = Depends(get_reminder_service)
Imports = Depends(get_import_service)


class DraftIn(BaseModel):
    row_ids: list[int] | None = Field(default=None, max_length=5000)
    supplier_gstin: str | None = Field(default=None, max_length=20)
    include_quarterly: bool = False


class MessageItem(BaseModel):
    row_id: int
    type: str
    invoice_no: str
    date: str
    tax: Decimal
    open: bool
    books_taxable: Decimal | None = None
    books_tax: Decimal | None = None
    portal_taxable: Decimal | None = None
    portal_tax: Decimal | None = None
    books_gstin: str | None = None
    portal_gstin: str | None = None


class PreviousReminder(BaseModel):
    id: int
    period: str
    created_at: datetime
    sent_at: datetime | None
    status: str
    invoice_numbers: list[str]


class MessageOut(BaseModel):
    id: int
    run_id: int
    supplier_gstin: str
    supplier_name: str | None
    status: str
    source: str
    fallback_reason: str | None
    model: str | None
    channel: str | None
    invoice_count: int
    open_count: int
    listed_count: int
    total_tax: Decimal
    whatsapp_text: str
    email_subject: str
    email_body: str
    edited: bool
    items: list[MessageItem]
    has_full_list: bool
    created_at: datetime
    sent_at: datetime | None
    previous_reminders: list[PreviousReminder]


class MessageUpdate(BaseModel):
    whatsapp_text: str | None = Field(default=None, max_length=2000)
    email_subject: str | None = Field(default=None, max_length=200)
    email_body: str | None = Field(default=None, max_length=8000)
    channel: Literal["WHATSAPP", "EMAIL"] | None = None
    status: Literal["DRAFTED", "COPIED", "RESOLVED"] | None = None


class QuarterlySuggestion(BaseModel):
    portal_months: list[str]
    books_only_months: list[str]


class SupplierOut(BaseModel):
    supplier_gstin: str
    name: str | None
    files_quarterly: bool
    files_quarterly_source: str | None = None
    # Suggested from history when not yet set (PER-03, D8); the user confirms.
    quarterly_suggestion: QuarterlySuggestion | None = None
    last_reminder_at: datetime | None
    previous_reminders: list[PreviousReminder]


class SupplierUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=300)
    files_quarterly: bool | None = None


def _out(service: ReminderService, message_id: int) -> MessageOut:
    message = service.get(message_id)
    history = service.history(message.supplier_gstin, exclude_id=message.id)
    return MessageOut(**serialise_message(message, history))


@router.post("/runs/{run_id}/supplier-messages", response_model=MessageOut, status_code=201)
def draft(
    run_id: int,
    body: DraftIn,
    imports: ImportService = Imports,
    reminders: ReminderService = Reminders,
) -> MessageOut:
    """Draft a reminder for some rows, or for every open issue of one supplier."""
    message = reminders.draft(
        imports.get_run(run_id), body.row_ids, body.supplier_gstin, body.include_quarterly
    )
    return _out(reminders, message.id)


@router.get("/runs/{run_id}/supplier-messages", response_model=list[MessageOut])
def list_messages(
    run_id: int,
    supplier: str | None = None,
    imports: ImportService = Imports,
    reminders: ReminderService = Reminders,
) -> list[MessageOut]:
    messages = reminders.list(imports.get_run(run_id), supplier)
    return [
        MessageOut(**serialise_message(m, reminders.history(m.supplier_gstin, exclude_id=m.id)))
        for m in messages
    ]


@router.get("/supplier-messages/{message_id}", response_model=MessageOut)
def get_message(message_id: int, reminders: ReminderService = Reminders) -> MessageOut:
    return _out(reminders, message_id)


@router.patch("/supplier-messages/{message_id}", response_model=MessageOut)
def update_message(
    message_id: int, body: MessageUpdate, reminders: ReminderService = Reminders
) -> MessageOut:
    """Save edited text, the channel used, or mark it copied/sent or resolved."""
    reminders.update(message_id, body.model_dump(exclude_none=True))
    return _out(reminders, message_id)


@router.get("/supplier-messages/{message_id}/invoices.xlsx")
def invoice_list(message_id: int, reminders: ReminderService = Reminders) -> Response:
    """Full invoice list to attach to the email (MSG-02)."""
    name, content = reminders.invoices_xlsx(message_id)
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def _supplier(reminders: ReminderService, gstin: str) -> SupplierOut:
    profile = reminders.profile(gstin)
    return SupplierOut(
        supplier_gstin=profile.supplier_gstin,
        name=profile.name,
        files_quarterly=profile.files_quarterly,
        files_quarterly_source=profile.files_quarterly_source,
        quarterly_suggestion=(
            None
            if profile.files_quarterly
            else quarterly_suggestion(reminders.session, reminders.org.id, profile.supplier_gstin)
        ),
        last_reminder_at=profile.last_reminder_at,
        previous_reminders=[
            PreviousReminder(**h) for h in reminders.history(profile.supplier_gstin)
        ],
    )


@router.get("/suppliers/{gstin}", response_model=SupplierOut)
def get_supplier(gstin: str, reminders: ReminderService = Reminders) -> SupplierOut:
    out = _supplier(reminders, gstin)
    reminders.session.commit()
    return out


@router.patch("/suppliers/{gstin}", response_model=SupplierOut)
def update_supplier(
    gstin: str, body: SupplierUpdate, reminders: ReminderService = Reminders
) -> SupplierOut:
    """Supplier settings: "files quarterly" (PER-03) and display name."""
    profile = reminders.profile(gstin)
    if body.files_quarterly is not None:
        profile.files_quarterly = body.files_quarterly
        profile.files_quarterly_source = "USER"
    if body.name is not None:
        profile.name = body.name.strip() or None
    audit.record(
        reminders.session, "SUPPLIER_UPDATED", org_id=reminders.org.id, actor=reminders.user,
        supplier_gstin=profile.supplier_gstin, files_quarterly=body.files_quarterly,
    )  # fmt: skip
    reminders.session.commit()
    return _supplier(reminders, gstin)
