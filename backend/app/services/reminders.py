"""Supplier reminders (arch 6.9, 8.9; Phase 5; edge cases MSG-01 to MSG-09, PER-03, DEC-08).

A reminder covers the open issues of ONE supplier GSTIN. The system drafts it (AI when
enabled, otherwise a rule template), the user edits it and sends it themselves through
WhatsApp or email. Reminders close themselves ("no longer needed") when every issue in
them is resolved.
"""

import io
import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import openpyxl
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.client import AiUnavailable, DailyLimitReached
from app.ai.facts import looks_like_instruction, safe_text
from app.ai.reminders import (
    REMINDER_PROMPT_VERSION,
    RESPONSE_SCHEMA,
    SYSTEM_MESSAGE,
    check_reminder,
)
from app.api.deps import DEFAULT_ORG_NAME
from app.api.errors import ApiError
from app.common.gstin import clean_gstin, is_valid_gstin
from app.common.xlsx import safe_cell
from app.importers.values import clean_text
from app.models import (
    Invoice,
    MatchResult,
    Organisation,
    ReconRun,
    SupplierMessage,
    SupplierProfile,
    User,
)
from app.services import audit
from app.services.events import broker
from app.services.matching import MatchingService
from app.services.reminder_status import (
    REMINDER_TYPES,
    refresh_messages,
    row_states,
)
from app.services.templates import indian_money
from app.settings import Settings

log = logging.getLogger(__name__)

USER_STATUSES = ("DRAFTED", "COPIED", "RESOLVED")  # NOT_NEEDED is set by the system
QUARTER_END_MONTHS = (3, 6, 9, 12)  # Indian quarters end in June, September, December, March
BOOKS_ONLY_TYPES = ("MISSING_ON_PORTAL", "CN_MISSING_ON_PORTAL")
WHATSAPP_LINES = 5
XLSX_HEADERS = [
    "Issue",
    "Fix needed",
    "Invoice no.",
    "Date",
    "Our taxable value",
    "Our tax",
    "Reported taxable value",
    "Reported tax",
    "Reported GSTIN",
]
EMAIL_LINES = 10  # MSG-02: longer lists go to the downloadable file

ISSUES: dict[str, tuple[str, str]] = {
    "AMOUNT_DIFF_SMALL": (
        "Amounts differ from our books",
        "please amend these invoices in your GSTR-1 to the amounts in our books",
    ),
    "AMOUNT_DIFF_BIG": (
        "Amounts differ from our books",
        "please amend these invoices in your GSTR-1 to the amounts in our books",
    ),
    "TAX_HEAD_MISMATCH": (
        "Wrong tax type",
        "please correct the tax type (IGST or CGST and SGST) in your GSTR-1",
    ),
    "MISSING_ON_PORTAL": ("Not yet reported", "please report these invoices in your GSTR-1"),
    "CN_MISSING_ON_PORTAL": (
        "Credit notes not yet reported",
        "please report these credit notes in your GSTR-1",
    ),
    "GSTIN_MISMATCH": (
        "Reported under a different GSTIN",
        "please re-issue these invoices under the GSTIN shown in our books",
    ),
    "DUPLICATE_ON_PORTAL": (
        "Reported twice",
        "please remove the duplicate entries from your GSTR-1",
    ),
}


def pick_name(names: list[str | None]) -> str | None:
    """First usable supplier name. The buyer's own books come first; a name that reads like
    an instruction (AI-05) is never used in a message."""
    for name in names:
        text = clean_text(name)[:120] if name else ""
        if text and not looks_like_instruction(text):
            return text
    return None


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def _period_label(period: str) -> str:
    year, month = (int(x) for x in period.split("-"))
    return datetime(year, month, 1).strftime("%B %Y")


def _date(value: Any) -> str:
    text = str(value)[:10]
    year, month, day = text.split("-")
    return f"{day}-{month}-{year}"


def _sum(invoices: list[dict[str, Any]], key: str) -> Decimal:
    return sum((Decimal(str(i[key])) for i in invoices), Decimal(0))


def _item(row: dict[str, Any]) -> dict[str, Any]:
    """One invoice line of a reminder, from a serialised row."""
    books, portal = row["books"], row["portal"]
    first = (books or portal)[0]
    item: dict[str, Any] = {
        "row_id": row["id"],
        "identity_key": row["identity_key"],
        "type": row["type"],
        "invoice_no": safe_text(first["invoice_no_raw"], 40) or "(no number)",
        "date": _date(first["invoice_date"]),
        "open": True,
    }
    if books:
        item["books_taxable"] = _money(_sum(books, "taxable_value"))
        item["books_tax"] = _money(_sum(books, "total_tax"))
        item["books_gstin"] = books[0]["supplier_gstin"]
    if portal:
        item["portal_taxable"] = _money(_sum(portal, "taxable_value"))
        item["portal_tax"] = _money(_sum(portal, "total_tax"))
        item["portal_gstin"] = portal[0]["supplier_gstin"]
    item["tax"] = item.get("portal_tax") or item.get("books_tax") or "0.00"
    if row["type"] == "TAX_HEAD_MISMATCH" and books and portal:
        item["books_tax_type"] = _tax_type(books)
        item["portal_tax_type"] = _tax_type(portal)
    return item


def _tax_type(invoices: list[dict[str, Any]]) -> str:
    return "IGST" if _sum(invoices, "igst") != 0 else "CGST and SGST"


def _line(item: dict[str, Any], full: bool) -> str:
    head = f"{item['invoice_no']} dated {item['date']}"
    if not full:
        return f"{head}, tax {indian_money(item['tax'])}"
    if item["type"] == "GSTIN_MISMATCH":
        return (
            f"{head}: reported under GSTIN {item.get('portal_gstin')}, "
            f"our books show GSTIN {item.get('books_gstin')}"
        )
    if item.get("books_tax_type"):
        return (
            f"{head}: our books show {item['books_tax_type']}, reported as "
            f"{item['portal_tax_type']} (tax {indian_money(item['tax'])})"
        )
    if "books_tax" in item and "portal_tax" in item:
        return (
            f"{head}: our books taxable {indian_money(item['books_taxable'])}, tax "
            f"{indian_money(item['books_tax'])}; reported taxable "
            f"{indian_money(item['portal_taxable'])}, tax {indian_money(item['portal_tax'])}"
        )
    taxable = item.get("books_taxable") or item.get("portal_taxable")
    return f"{head}: taxable {indian_money(taxable)}, tax {indian_money(item['tax'])}"


def build_facts(
    org_name: str | None,
    run: ReconRun,
    supplier_gstin: str,
    supplier_name: str | None,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    """The fact sheet for the AI and the template: one supplier only (MSG-07)."""
    ordered = sorted(items, key=lambda i: abs(Decimal(i["tax"])), reverse=True)
    shown = ordered[:EMAIL_LINES]
    rest = ordered[EMAIL_LINES:]
    issues = []
    for label, fix in dict.fromkeys(ISSUES[i["type"]] for i in shown):
        types = sorted({i["type"] for i in shown if ISSUES[i["type"]][0] == label})
        issues.append(
            {
                "types": types,
                "label": label,
                "fix": fix,
                "invoices": [_line(i, full=True) for i in shown if i["type"] in types],
            }
        )
    gstins = {supplier_gstin, run.buyer_gstin}
    gstins |= {i[k] for i in items for k in ("books_gstin", "portal_gstin") if i.get(k)}
    return {
        "buyer_name": org_name or "Accounts team",
        "buyer_intro": org_name or "the accounts team",
        "buyer_gstin": run.buyer_gstin,
        "supplier_name": supplier_name or "Supplier",
        "supplier_gstin": supplier_gstin,
        "period": _period_label(run.return_period),
        "gstins": sorted(gstins),
        "invoice_count": len(items),
        "issues": issues,
        "invoices": [
            {k: v for k, v in i.items() if k not in ("row_id", "identity_key", "open")}
            for i in shown
        ],
        "whatsapp_not_listed_count": len(items) - min(WHATSAPP_LINES, len(shown)),
        "not_listed": {
            "count": len(rest),
            "total_tax": _money(sum((Decimal(i["tax"]) for i in rest), Decimal(0))),
        },
    }


def build_template(facts: dict[str, Any]) -> tuple[str, str, str]:
    """Rule-based reminder (no AI): WhatsApp text, email subject, email body."""
    supplier = facts["supplier_name"]
    buyer = facts["buyer_name"]
    count = facts["invoice_count"]
    rest = facts["not_listed"]
    lines_left = WHATSAPP_LINES
    wa = [
        f"Hello {supplier},",
        "",
        f"This is {facts['buyer_intro']} (GSTIN {facts['buyer_gstin']}). While checking our "
        f"GSTR-2B for {facts['period']}, we found {count} invoice(s) that need your help:",
    ]
    for issue in facts["issues"]:
        wa += ["", f"*{issue['label']}*: {issue['fix']}."]
        for invoice in facts["invoices"]:
            if invoice["type"] in issue["types"] and lines_left > 0:
                wa.append(f"- {_line(invoice, full=False)}")
                lines_left -= 1
    if facts["whatsapp_not_listed_count"]:
        more = facts["whatsapp_not_listed_count"]
        wa += ["", f"...and {more} more; we will email you the full list."]
    wa += ["", "Thank you!"]

    subject = f"GST invoices needing your action - {facts['period']}"
    body = [
        f"Dear {supplier},",
        "",
        f"We are reconciling our GST Input Tax Credit for {facts['period']} and found the "
        f"following invoices from you (GSTIN {facts['supplier_gstin']}) that need your action.",
    ]
    for issue in facts["issues"]:
        body += ["", f"{issue['label']}: {issue['fix']}."]
        body += [f"- {line}" for line in issue["invoices"]]
    if rest["count"]:
        body += [
            "",
            f"{rest['count']} more invoice(s) with total tax {indian_money(rest['total_tax'])} "
            "also need attention; the full list is attached.",
        ]
    body += ["", "Please let us know once this is done.", "", "Thank you,", buyer,
             f"GSTIN {facts['buyer_gstin']}"]  # fmt: skip
    return "\n".join(wa), subject, "\n".join(body)


# --- the service -----------------------------------------------------------------------------


class ReminderService:
    def __init__(self, session: Session, settings: Settings, org: Organisation, user: User) -> None:
        self.session = session
        self.settings = settings
        self.org = org
        self.user = user
        self.matching = MatchingService(session, settings, org, user)

    def _ai_enabled(self) -> bool:
        key = self.settings.groq_api_key.get_secret_value() if self.settings.groq_api_key else ""
        return self.settings.ai_enabled and bool(key)

    def profile(self, gstin: str, create: bool = True) -> SupplierProfile:
        gstin = clean_gstin(gstin)
        if not is_valid_gstin(gstin):
            raise ApiError(422, "GSTIN_INVALID", "That is not a valid GSTIN.")
        profile = self.session.scalars(
            select(SupplierProfile).where(
                SupplierProfile.org_id == self.org.id, SupplierProfile.supplier_gstin == gstin
            )
        ).first()
        if profile is None:
            names = self.session.execute(
                select(Invoice.source, Invoice.supplier_name)
                .join(ReconRun, ReconRun.id == Invoice.run_id)
                .where(
                    ReconRun.org_id == self.org.id,
                    Invoice.supplier_gstin == gstin,
                    Invoice.supplier_name.is_not(None),
                )
                .order_by(Invoice.id.desc())
                .limit(200)
            ).all()
            name = pick_name([n for src, n in names if src == "BOOKS"] + [n for _, n in names])
            profile = SupplierProfile(
                org_id=self.org.id,
                supplier_gstin=gstin,
                name=name,
                files_quarterly=False,
                confirmed_prefixes=[],
            )
            if create:
                self.session.add(profile)
                self.session.flush()
        return profile

    def history(self, gstin: str, exclude_id: int | None = None) -> list[dict[str, Any]]:
        rows = self.session.execute(
            select(SupplierMessage, ReconRun.return_period)
            .join(ReconRun, ReconRun.id == SupplierMessage.run_id)
            .where(
                SupplierMessage.org_id == self.org.id,
                SupplierMessage.supplier_gstin == gstin,
                SupplierMessage.id != (exclude_id or 0),
            )
            .order_by(SupplierMessage.created_at.desc())
            .limit(20)
        ).all()
        return [
            {
                "id": m.id,
                "period": period,
                "created_at": m.created_at,
                "sent_at": m.sent_at,
                "status": m.status,
                "invoice_numbers": [i["invoice_no"] for i in m.items],
            }
            for m, period in rows
        ]

    def _rows(
        self, run: ReconRun, row_ids: list[int] | None, supplier_gstin: str | None
    ) -> list[MatchResult]:
        if run.status != "MATCHED":
            raise ApiError(409, "NOT_MATCHED", "Run matching before drafting reminders.")
        query = select(MatchResult).where(MatchResult.run_id == run.id)
        if row_ids:
            rows = list(self.session.scalars(query.where(MatchResult.id.in_(row_ids))))
            if len(rows) != len(set(row_ids)):
                raise ApiError(404, "not_found", "Some rows were not found.")
            not_needed = [r.id for r in rows if r.primary_mismatch_type not in REMINDER_TYPES]
            if not_needed:
                raise ApiError(
                    422,
                    "NO_REMINDER_NEEDED",
                    "These rows do not need anything from the supplier.",
                    {"rows": not_needed},
                )
            suppliers = {r.supplier_gstin for r in rows}
            if len(suppliers) != 1:
                raise ApiError(
                    422,
                    "MIXED_SUPPLIERS",
                    "A reminder goes to one supplier. Pick rows of one supplier.",
                )
            return rows
        if not supplier_gstin:
            raise ApiError(422, "NO_ROWS", "Choose rows or a supplier.")
        gstin = clean_gstin(supplier_gstin)
        states = row_states(self.session, run)
        return [
            row
            for _, action, row in states.values()
            if row.supplier_gstin == gstin
            and row.primary_mismatch_type in REMINDER_TYPES
            and action != "ACCEPT"
        ]

    def draft(
        self,
        run: ReconRun,
        row_ids: list[int] | None = None,
        supplier_gstin: str | None = None,
        include_quarterly: bool = False,
    ) -> SupplierMessage:
        rows = self._rows(run, row_ids, supplier_gstin)
        if not rows:
            raise ApiError(
                409, "NOTHING_TO_REMIND", "This supplier has no open issues to remind about."
            )
        gstin = rows[0].supplier_gstin or ""
        profile = self.profile(gstin)
        month = int(run.return_period[5:7])
        if profile.files_quarterly and month not in QUARTER_END_MONTHS and not include_quarterly:
            kept = [r for r in rows if r.primary_mismatch_type not in BOOKS_ONLY_TYPES]
            if not kept:
                raise ApiError(
                    409,
                    "QUARTERLY_SUPPLIER",
                    "This supplier files quarterly, so these invoices usually appear at quarter "
                    "end. Send a reminder anyway only if you are sure.",
                )
            rows = kept  # PER-03: books-only rows wait for the quarter-end return

        serialised = self.matching.serialise_ids([r.id for r in rows])
        identity = {r.id: r.identity_key for r in rows}
        items = [_item({**row, "identity_key": identity[row["id"]]}) for row in serialised]
        supplier_name = pick_name(
            [profile.name]
            + [i["supplier_name"] for r in serialised for i in r["books"]]
            + [r["supplier_name"] for r in serialised]
            + [i["supplier_name"] for r in serialised for i in r["portal"]]
        )
        org_name = self.org.name if self.org.name != DEFAULT_ORG_NAME else None
        facts = build_facts(org_name, run, gstin, supplier_name, items)
        whatsapp, subject, body = build_template(facts)
        source, model, fallback = "TEMPLATE", None, None
        if self._ai_enabled():
            source, model, fallback, drafted = self._ai_draft(run, gstin, facts)
            if drafted is not None:
                whatsapp, subject, body = drafted

        message = SupplierMessage(
            run_id=run.id,
            org_id=self.org.id,
            supplier_gstin=gstin,
            supplier_name=supplier_name,
            items=items,
            invoice_count=len(items),
            total_tax=sum((Decimal(i["tax"]) for i in items), Decimal(0)),
            whatsapp_text=whatsapp[:2000],
            email_subject=subject[:200],
            email_body=body[:8000],
            status="DRAFTED",
            source=source,
            fallback_reason=fallback,
            model=model,
            prompt_version=REMINDER_PROMPT_VERSION if source == "AI" else None,
            created_by=self.user.id,
        )
        self.session.add(message)
        self.session.flush()
        audit.record(
            self.session, "MESSAGE_DRAFTED", org_id=self.org.id, actor=self.user, run=run,
            message_id=message.id, supplier_gstin=gstin, invoices=len(items), source=source,
            model=model, fallback_reason=fallback,
        )  # fmt: skip
        self.session.commit()
        broker.publish(
            run.id, {"type": "changed", "kind": "reminder", "row_ids": [r.id for r in rows]}
        )
        return message

    def _ai_draft(
        self, run: ReconRun, gstin: str, facts: dict[str, Any]
    ) -> tuple[str, str | None, str | None, tuple[str, str, str] | None]:
        from app.services.ai_suggestions import make_explainer

        pan = gstin[2:12]
        foreign = {
            n.upper()
            for n in self.session.scalars(
                select(Invoice.invoice_no_raw).where(
                    Invoice.run_id == run.id,
                    (Invoice.supplier_pan != pan) | Invoice.supplier_pan.is_(None),
                )
            )
            if n and len(n) >= 3
        }
        try:
            explainer = make_explainer(self.settings)
            result = explainer.run_chain(
                SYSTEM_MESSAGE,
                facts,
                "supplier_reminder",
                RESPONSE_SCHEMA,
                lambda content, finish: check_reminder(content, finish, facts, foreign),
                prompt_version=REMINDER_PROMPT_VERSION,
            )
        except DailyLimitReached:
            return "TEMPLATE", None, "DAILY_LIMIT", None
        except AiUnavailable as exc:
            return "TEMPLATE", None, f"AI_UNAVAILABLE: {exc}"[:200], None
        if result.value is None:
            return "TEMPLATE", None, result.fallback_reason, None
        draft = result.value
        return (
            "AI",
            result.model,
            None,
            (draft.whatsapp_text, draft.email_subject, draft.email_body),
        )

    def get(self, message_id: int) -> SupplierMessage:
        message = self.session.get(SupplierMessage, message_id)
        if message is None or message.org_id != self.org.id:
            raise ApiError(404, "not_found", "Reminder not found.")
        return message

    def list(self, run: ReconRun, supplier: str | None = None) -> list[SupplierMessage]:
        # Between a re-import and the next match there are no rows to judge by.
        if run.status == "MATCHED" and refresh_messages(self.session, run):
            self.session.commit()
        query = select(SupplierMessage).where(SupplierMessage.run_id == run.id)
        if supplier:
            query = query.where(SupplierMessage.supplier_gstin == clean_gstin(supplier))
        return list(self.session.scalars(query.order_by(SupplierMessage.created_at.desc())))

    def update(self, message_id: int, changes: dict[str, Any]) -> SupplierMessage:
        message = self.get(message_id)
        for field in ("whatsapp_text", "email_subject", "email_body"):
            if changes.get(field) is not None:
                setattr(message, f"final_{field}", str(changes[field]).strip())
        if changes.get("channel") is not None:
            message.channel = changes["channel"]
        status = changes.get("status")
        if status is not None:
            if status not in USER_STATUSES:
                raise ApiError(
                    422, "STATUS_INVALID", f"Status must be one of {', '.join(USER_STATUSES)}."
                )
            if message.status == "NOT_NEEDED" and status != "RESOLVED":
                raise ApiError(409, "REMINDER_CLOSED", "Every issue in this reminder is resolved.")
            message.status = status
            if status == "COPIED":
                now = datetime.now(UTC)
                message.sent_at = now
                self.profile(message.supplier_gstin).last_reminder_at = now
        audit.record(
            self.session, "MESSAGE_UPDATED", org_id=self.org.id, actor=self.user,
            run_id=message.run_id, message_id=message.id, status=message.status,
            channel=message.channel, edited=bool(message.final_whatsapp_text
                                                 or message.final_email_body) or None,
        )  # fmt: skip
        self.session.commit()
        broker.publish(message.run_id, {"type": "changed", "kind": "reminder", "row_ids": []})
        return message

    def invoices_xlsx(self, message_id: int) -> tuple[str, bytes]:
        """Full invoice list to attach to the email (MSG-02). Text cells that could run
        as spreadsheet formulas are escaped (SEC-02)."""
        message = self.get(message_id)
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        if sheet is None:  # pragma: no cover - openpyxl always creates one
            raise RuntimeError("no sheet")
        sheet.title = "Invoices"
        sheet.append(XLSX_HEADERS)
        for item in message.items:
            label, fix = ISSUES.get(item["type"], (item["type"], ""))
            values: list[Any] = [
                label,
                fix,
                item["invoice_no"],
                item["date"],
                float(item["books_taxable"]) if "books_taxable" in item else None,
                float(item["books_tax"]) if "books_tax" in item else None,
                float(item["portal_taxable"]) if "portal_taxable" in item else None,
                float(item["portal_tax"]) if "portal_tax" in item else None,
                item.get("portal_gstin"),
            ]
            sheet.append([_safe_cell(v) for v in values])
        buffer = io.BytesIO()
        workbook.save(buffer)
        name = f"invoices-{message.supplier_gstin}-{message.id}.xlsx"
        return name, buffer.getvalue()


_safe_cell = safe_cell  # kept name for callers and tests


def serialise_message(message: SupplierMessage, history: list[dict[str, Any]]) -> dict[str, Any]:
    shown = min(message.invoice_count, EMAIL_LINES)
    return {
        "id": message.id,
        "run_id": message.run_id,
        "supplier_gstin": message.supplier_gstin,
        "supplier_name": message.supplier_name,
        "status": message.status,
        "source": message.source,
        "fallback_reason": message.fallback_reason,
        "model": message.model,
        "channel": message.channel,
        "invoice_count": message.invoice_count,
        "open_count": sum(1 for i in message.items if i.get("open")),
        "listed_count": shown,
        "total_tax": message.total_tax,
        "whatsapp_text": message.final_whatsapp_text or message.whatsapp_text,
        "email_subject": message.final_email_subject or message.email_subject,
        "email_body": message.final_email_body or message.email_body,
        "edited": bool(
            message.final_whatsapp_text or message.final_email_subject or message.final_email_body
        ),
        "items": [{k: v for k, v in i.items() if k != "identity_key"} for i in message.items],
        "has_full_list": message.invoice_count > shown,
        "created_at": message.created_at,
        "sent_at": message.sent_at,
        "previous_reminders": history,
    }
