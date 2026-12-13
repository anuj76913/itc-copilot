"""Month export (arch 9; Phase 6; IMS-01, SEC-02).

One workbook: a read-me with the IMS banner and the checks this app does not do, every row
with its suggestion, decision and the action to take on IMS, the summary, and entries
carried from earlier months. Every text cell is escaped against formula injection.
"""

import io
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import openpyxl
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.xlsx import ist, safe_cell
from app.models import MatchResult, Organisation, ReconRun, User
from app.services import audit
from app.services.decisions import DecisionService
from app.services.matching import MatchingService
from app.services.periods import PeriodService
from app.settings import Settings

BANNER = (
    "Decisions here are not sent to the GST portal. Take the same actions on IMS. "
    "Records you do not act on in IMS are treated as accepted."
)
DISCLAIMERS = (
    "Matching does not check blocked credits (Section 17(5)), e.g. food or motor vehicles.",
    "Matching does not check whether a supplier's GSTIN was cancelled.",
    "Matching does not check the 180-day rule for paying suppliers.",
    "Import of goods (IMPG) and ISD credits are listed but not reconciled.",
)
ACTION_TEXT = {
    "ACCEPT": "Accept",
    "REJECT": "Reject",
    "PENDING": "Keep pending",
    "DEFER": "Don't claim this month",
}
ROW_HEADERS = [
    "Status",
    "Type",
    "Supplier name",
    "Supplier GSTIN",
    "Books invoice no.",
    "Books date",
    "Portal invoice no.",
    "Portal date",
    "Books taxable value",
    "Books tax",
    "Portal taxable value",
    "Portal tax",
    "Tax difference",
    "Other issues",
    "Notes",
    "Suggested action",
    "Explanation",
    "Explained by",
    "Decision",
    "Decided by",
    "Decided at",
    "Decision note",
    "Action to take on IMS",
    "Claim deadline",
]


def ims_action(row: dict[str, Any]) -> str:
    """The IMS action matching the user's decision (D6 draft wording)."""
    if row["status"] == "GREY":
        return "No IMS action (not applicable)"
    if not row["portal"]:
        return "No IMS action (not on the portal)"
    decision = row["decision"]
    if decision is None:
        return "Not decided (IMS treats it as accepted if left)"
    action = str(decision["action"])
    return {"ACCEPT": "Accept", "REJECT": "Reject", "PENDING": "Pending", "DEFER": "Pending"}.get(
        action, action
    )


def _sum(invoices: list[dict[str, Any]], key: str) -> float | None:
    if not invoices:
        return None
    return float(sum((Decimal(str(i[key])) for i in invoices), Decimal(0)))


def _join(values: Iterable[Any]) -> str:
    return ", ".join(str(v) for v in values)


def _dates(invoices: list[dict[str, Any]]) -> str:
    return _join(i["invoice_date"].strftime("%d-%m-%Y") for i in invoices)


class ExportService:
    def __init__(self, session: Session, settings: Settings, org: Organisation, user: User) -> None:
        self.session = session
        self.settings = settings
        self.org = org
        self.user = user

    def rows(self, run: ReconRun) -> list[dict[str, Any]]:
        ids = list(
            self.session.scalars(
                select(MatchResult.id)
                .where(MatchResult.run_id == run.id)
                .order_by(MatchResult.sort_key, MatchResult.id)
            )
        )
        matching = MatchingService(self.session, self.settings, self.org, self.user)
        out: list[dict[str, Any]] = []
        for start in range(0, len(ids), 2000):
            out += matching.serialise_ids(ids[start : start + 2000])
        return out

    def row_values(self, row: dict[str, Any]) -> list[Any]:
        books, portal = row["books"], row["portal"] or row["candidates"]
        suggestion = row["suggestion"] or {}
        decision = row["decision"] or {}
        books_tax, portal_tax = _sum(row["books"], "total_tax"), _sum(row["portal"], "total_tax")
        diff = books_tax - portal_tax if books_tax is not None and portal_tax is not None else None
        source = suggestion.get("source")
        explained_by = (
            f"AI ({suggestion.get('model')})" if source == "AI" else "Rules" if source else None
        )
        return [
            row["status"],
            row["type"],
            row["supplier_name"],
            row["supplier_gstin"],
            _join(i["invoice_no_raw"] for i in books),
            _dates(books),
            _join(i["invoice_no_raw"] for i in portal),
            _dates(portal),
            _sum(books, "taxable_value"),
            books_tax,
            _sum(row["portal"], "taxable_value"),
            portal_tax,
            round(diff, 2) if diff is not None else None,
            _join(t for t in row["issues"] if t != row["type"]),
            _join(row["info"]),
            ACTION_TEXT.get(
                suggestion.get("suggested_action", ""), suggestion.get("suggested_action")
            ),
            suggestion.get("explanation"),
            explained_by,
            ACTION_TEXT.get(decision.get("action", ""), decision.get("action")),
            decision.get("decided_by"),
            ist(decision.get("decided_at")),
            decision.get("note"),
            ims_action(row),
            (row.get("deadline") or {}).get("deadline"),
        ]

    def export(self, run: ReconRun) -> tuple[str, bytes]:
        rows = self.rows(run)
        summary = DecisionService(self.session, self.org, self.user).summary(run)
        open_items = PeriodService(self.session, self.settings, self.org, self.user).open_items(run)

        book = openpyxl.Workbook(write_only=True)
        readme = book.create_sheet("Read me")
        lines: list[list[Any]] = [
            ["ITC reconciliation export"],
            ["Buyer GSTIN", run.buyer_gstin],
            ["Return period", run.return_period],
            ["Version", run.version],
            ["Status", run.status],
            ["Locked at", ist(run.locked_at)],
            ["Exported at", ist(datetime.now(UTC))],
            ["Rule table version", run.rule_table_version],
            [],
            ["Important", BANNER],
            *[["Not checked", text] for text in DISCLAIMERS],
            [],
            ["Summary figures use draft definitions (decision D2) pending CA sign-off."],
        ]
        for line in lines:
            readme.append([safe_cell(v) for v in line])

        sheet = book.create_sheet("Rows")
        sheet.append(ROW_HEADERS)
        for row in rows:
            sheet.append([safe_cell(v) for v in self.row_values(row)])

        totals = book.create_sheet("Summary")
        for label, key in (
            ("Total ITC", "total_itc"),
            ("Safe to claim", "safe_to_claim"),
            ("At risk", "at_risk"),
            ("Needs action", "needs_action"),
            ("Awaiting supplier", "awaiting_supplier"),
            ("Claim deadline near", "deadline_near"),
            ("Not applicable", "not_applicable"),
            ("Rows", "rows"),
            ("Decided", "decided"),
        ):
            value = summary[key]
            totals.append([label, float(value) if isinstance(value, str) else value])

        carried = book.create_sheet("Carried from earlier months")
        carried.append(["From month", "Supplier", "GSTIN", "Invoice no.", "Date", "Tax",
                        "Issue then", "Decision then", "This month"])  # fmt: skip
        for item in open_items:
            carried.append(
                [
                    safe_cell(v)
                    for v in (
                        item["from_period"],
                        item["supplier_name"],
                        item["supplier_gstin"],
                        item["invoice_no"],
                        item["invoice_date"].strftime("%d-%m-%Y"),
                        float(item["total_tax"]),
                        item["mismatch_type"],
                        item["decision"],
                        "Matched" if item["matched_row_id"] else "Still open",
                    )
                ]
            )

        buffer = io.BytesIO()
        book.save(buffer)
        audit.record(self.session, "EXPORTED", org_id=self.org.id, actor=self.user, run=run,
                     rows=len(rows))  # fmt: skip
        self.session.commit()
        name = f"itc-{run.buyer_gstin}-{run.return_period}-v{run.version}.xlsx"
        return name, buffer.getvalue()
