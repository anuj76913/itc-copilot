"""Cross-period service (arch 6.11; Phase 6): lock / unlock, carry-forward of open items,
earlier-period books and amendment originals, run versions, quarterly suppliers and the ITC
claim deadline.

Rules in force (draft, pending CA sign-off D8, D9):
- Locking a month stores its still-open books entries as open items (PER-01): books-only
  rows (missing on the portal) and Pending / Deferred / undecided rows with books entries.
  Duplicates and not-applicable rows are never carried.
- Later months offer open items (marked CARRIED_FORWARD) and other unmatched books entries
  of earlier months (marked BOOKED_EARLIER_PERIOD, PER-02) to matching pass 5.
- An open item is MATCHED when the month that matched it is locked with that row settled.
- Unlocking needs an admin and a reason (PER-08); decisions made afterwards are marked.
"""

import calendar
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, aliased

from app.api.errors import ApiError
from app.matching.normaliser import raw_key
from app.models import (
    Decision,
    Invoice,
    MatchResult,
    MatchResultInvoice,
    OpenItem,
    Organisation,
    ReconRun,
    SourceFile,
    SupplierProfile,
    User,
)
from app.services import audit
from app.services.events import broker
from app.services.match_store import reset_after_import_change
from app.services.reminder_status import refresh_messages
from app.settings import Settings

BOOKS_ONLY = ("MISSING_ON_PORTAL", "CN_MISSING_ON_PORTAL")
NEVER_CARRIED = ("DUPLICATE_IN_BOOKS", "DUPLICATE_ON_PORTAL", "NOT_APPLICABLE")
OPEN_ACTIONS = (None, "PENDING", "DEFER")
QUARTER_END_MONTHS = (3, 6, 9, 12)
EARLIER = "EARLIER_PERIOD"


def today() -> date:
    """Today's date (pinned in tests through the import service)."""
    from app.services import imports

    return imports._today()


def ensure_writable(run: ReconRun) -> None:
    if run.status == "LOCKED":
        raise ApiError(
            409, "RUN_LOCKED", "This month is locked. An admin can unlock it with a reason."
        )


def is_quarter_end(period: str) -> bool:
    return int(period[5:7]) in QUARTER_END_MONTHS


# --- Earlier runs ----------------------------------------------------------------------------


def latest_earlier_runs(session: Session, run: ReconRun) -> list[ReconRun]:
    """The latest version of every earlier month for the same buyer GSTIN."""
    latest = (
        select(ReconRun.return_period, func.max(ReconRun.version).label("version"))
        .where(
            ReconRun.org_id == run.org_id,
            ReconRun.buyer_gstin == run.buyer_gstin,
            ReconRun.return_period < run.return_period,
        )
        .group_by(ReconRun.return_period)
        .subquery()
    )
    return list(
        session.scalars(
            select(ReconRun)
            .join(
                latest,
                (latest.c.return_period == ReconRun.return_period)
                & (latest.c.version == ReconRun.version),
            )
            .where(ReconRun.org_id == run.org_id, ReconRun.buyer_gstin == run.buyer_gstin)
            .order_by(ReconRun.return_period)
        )
    )


def earlier_books(session: Session, run: ReconRun) -> dict[int, tuple[Invoice, str, str]]:
    """invoice id -> (invoice, info type, period) for books entries of earlier months that
    pass 5 may match: open items first (CARRIED_FORWARD), then books-only rows of earlier
    months (BOOKED_EARLIER_PERIOD). Entries already matched by another month are left out."""
    runs = latest_earlier_runs(session, run)
    if not runs:
        return {}
    period_of = {r.id: r.return_period for r in runs}
    out: dict[int, tuple[Invoice, str, str]] = {}
    items = session.execute(
        select(OpenItem, Invoice)
        .join(Invoice, Invoice.id == OpenItem.invoice_id)
        .where(
            OpenItem.org_id == run.org_id,
            OpenItem.buyer_gstin == run.buyer_gstin,
            OpenItem.status == "OPEN",
            OpenItem.from_period < run.return_period,
        )
    ).all()
    for item, invoice in items:
        out[invoice.id] = (invoice, "CARRIED_FORWARD", item.from_period)
    leftovers = session.execute(
        select(Invoice, MatchResult.run_id)
        .join(MatchResultInvoice, MatchResultInvoice.invoice_id == Invoice.id)
        .join(MatchResult, MatchResult.id == MatchResultInvoice.match_result_id)
        .where(
            MatchResult.run_id.in_(list(period_of)),
            MatchResult.primary_mismatch_type.in_(BOOKS_ONLY),
            MatchResultInvoice.side == "BOOKS",
            MatchResultInvoice.role == "MATCH",
        )
    ).all()
    for invoice, run_id in leftovers:
        out.setdefault(invoice.id, (invoice, "BOOKED_EARLIER_PERIOD", period_of[run_id]))
    if out:
        # Already matched in another month's latest version (not this one).
        other = aliased(ReconRun)
        consumed = set(
            session.scalars(
                select(MatchResultInvoice.invoice_id)
                .join(MatchResult, MatchResult.id == MatchResultInvoice.match_result_id)
                .join(other, other.id == MatchResult.run_id)
                .where(
                    MatchResultInvoice.invoice_id.in_(list(out)),
                    MatchResult.matched_via == EARLIER,
                    MatchResult.run_id != run.id,
                    other.return_period != run.return_period,
                )
            )
        )
        for invoice_id in consumed:
            out.pop(invoice_id, None)
    return out


def earlier_originals(
    session: Session, run: ReconRun, amendments: list[Invoice]
) -> dict[int, tuple[Invoice, str]]:
    """Amendment invoice id -> (original portal invoice, its period) found in earlier
    months (DOC-06)."""
    if not amendments:
        return {}
    runs = latest_earlier_runs(session, run)
    if not runs:
        return {}
    period_of = {r.id: r.return_period for r in runs}
    gstins = {a.supplier_gstin for a in amendments}
    originals = session.scalars(
        select(Invoice).where(
            Invoice.run_id.in_(list(period_of)),
            Invoice.source == "PORTAL",
            Invoice.supplier_gstin.in_(gstins),
            Invoice.amends_invoice_no.is_(None),
        )
    )
    index: dict[tuple[Any, ...], Invoice] = {}
    for original in originals:
        key = (original.supplier_gstin, raw_key(original.invoice_no_raw), original.doc_type,
               original.invoice_date)  # fmt: skip
        index[key] = original  # the latest month wins
    out: dict[int, tuple[Invoice, str]] = {}
    for amendment in amendments:
        wanted: tuple[Any, ...] = (amendment.supplier_gstin,
                                   raw_key(amendment.amends_invoice_no or ""),
                                   amendment.doc_type, amendment.amends_invoice_date)  # fmt: skip
        found = index.get(wanted)
        if found is not None:
            out[amendment.id] = (found, period_of[found.run_id])
    return out


def release_invoices(session: Session, run: ReconRun, removing: bool) -> None:
    """This month's imported data is about to change. Its open items are dropped (rebuilt at
    the next lock). When invoices are removed (file replaced or re-mapped), later months that
    matched them must match again; a locked later month blocks the change."""
    ensure_writable(run)
    if removing:
        used = session.execute(
            select(MatchResult.run_id, ReconRun.status, ReconRun.return_period)
            .join(MatchResultInvoice, MatchResultInvoice.match_result_id == MatchResult.id)
            .join(Invoice, Invoice.id == MatchResultInvoice.invoice_id)
            .join(ReconRun, ReconRun.id == MatchResult.run_id)
            .where(Invoice.run_id == run.id, MatchResult.run_id != run.id)
            .distinct()
        ).all()
        locked = sorted({period for _, status, period in used if status == "LOCKED"})
        if locked:
            raise ApiError(
                409,
                "USED_BY_LOCKED_MONTH",
                "A later locked month matched invoices from this file. Unlock "
                f"{', '.join(locked)} first.",
                {"periods": locked},
            )
        for later_id in {run_id for run_id, _, _ in used}:
            later = session.get(ReconRun, later_id)
            if later is not None:
                reset_after_import_change(session, later)
                broker.publish(later.id, {"type": "changed", "kind": "earlier_month_changed"})
    session.execute(delete(OpenItem).where(OpenItem.from_run_id == run.id))


# --- Claim deadline (PER-05, D9) -------------------------------------------------------------


def claim_deadline(invoice_date: date, settings: Settings) -> date:
    """Last date to claim ITC for an invoice: the configured day after the end of its
    financial year (draft: 30 November, D9)."""
    fy_end_year = invoice_date.year + (1 if invoice_date.month >= 4 else 0)
    last_day = calendar.monthrange(fy_end_year, settings.itc_deadline_month)[1]
    day = min(settings.itc_deadline_day, last_day)
    return date(fy_end_year, settings.itc_deadline_month, day)


def deadline_info(
    books_dates: list[date], action: str | None, status: str, settings: Settings, today: date
) -> dict[str, Any] | None:
    """DEADLINE_NEAR details for an open row with books entries, else None."""
    if not books_dates or status == "GREY" or action not in OPEN_ACTIONS:
        return None
    deadline = min(claim_deadline(d, settings) for d in books_dates)
    if today < deadline - timedelta(days=settings.itc_deadline_warn_days):
        return None
    return {"deadline": deadline.isoformat(), "days_left": (deadline - today).days}


# --- Quarterly suppliers (PER-03, D8) --------------------------------------------------------


def quarterly_suggestion(session: Session, org_id: int, gstin: str) -> dict[str, Any] | None:
    """Suggest "files quarterly" when the supplier's invoices reached GSTR-2B only in
    quarter-end months (at least two of them) while the buyer booked its invoices in other
    months too."""
    portal_periods = set(
        session.scalars(
            select(ReconRun.return_period)
            .join(Invoice, Invoice.run_id == ReconRun.id)
            .where(
                ReconRun.org_id == org_id,
                Invoice.supplier_gstin == gstin,
                Invoice.source == "PORTAL",
            )
        )
    )
    books_periods = set(
        session.scalars(
            select(ReconRun.return_period)
            .join(Invoice, Invoice.run_id == ReconRun.id)
            .where(
                ReconRun.org_id == org_id,
                Invoice.supplier_gstin == gstin,
                Invoice.source == "BOOKS",
            )
        )
    )
    off_quarter_books = sorted(p for p in books_periods - portal_periods if not is_quarter_end(p))
    if (
        len(portal_periods) >= 2
        and all(is_quarter_end(p) for p in portal_periods)
        and off_quarter_books
    ):
        return {"portal_months": sorted(portal_periods), "books_only_months": off_quarter_books}
    return None


def quarterly_suppliers(session: Session, org_id: int) -> set[str]:
    return set(
        session.scalars(
            select(SupplierProfile.supplier_gstin).where(
                SupplierProfile.org_id == org_id, SupplierProfile.files_quarterly.is_(True)
            )
        )
    )


# --- Lock / unlock (PER-08, DEC-07) ----------------------------------------------------------


class PeriodService:
    def __init__(self, session: Session, settings: Settings, org: Organisation, user: User) -> None:
        self.session = session
        self.settings = settings
        self.org = org
        self.user = user

    def _rows(self, run: ReconRun) -> list[tuple[MatchResult, str | None]]:
        return [
            (row, None if action == "CLEARED" else action)
            for row, action in self.session.execute(
                select(MatchResult, Decision.action)
                .outerjoin(Decision, Decision.id == MatchResult.current_decision_id)
                .where(MatchResult.run_id == run.id)
            ).all()
        ]

    def _books_links(self, row_ids: list[int]) -> dict[int, list[Invoice]]:
        out: dict[int, list[Invoice]] = defaultdict(list)
        for link, invoice in self.session.execute(
            select(MatchResultInvoice, Invoice)
            .join(Invoice, Invoice.id == MatchResultInvoice.invoice_id)
            .where(
                MatchResultInvoice.match_result_id.in_(row_ids),
                MatchResultInvoice.side == "BOOKS",
                MatchResultInvoice.role == "MATCH",
            )
        ).all():
            out[link.match_result_id].append(invoice)
        return out

    def lock_preview(self, run: ReconRun) -> dict[str, Any]:
        """What locking would do: rows still undecided and the entries to be carried."""
        rows = self._rows(run)
        links = self._books_links([r.id for r, _ in rows])
        carry = self._to_carry(run, rows, links)
        undecided = sum(
            1 for r, a in rows if r.status in ("AMBER", "RED") and (a is None or r.needs_review)
        )
        carried_in = sum(1 for r, _ in rows if r.matched_via == EARLIER)
        return {
            "run_id": run.id,
            "status": run.status,
            "undecided": undecided,
            "to_carry_forward": len(carry),
            "to_carry_forward_tax": str(
                sum((i.total_tax for i, _, _ in carry.values()), Decimal(0))
            ),
            "matched_from_earlier": carried_in,
        }

    def _to_carry(
        self,
        run: ReconRun,
        rows: list[tuple[MatchResult, str | None]],
        links: dict[int, list[Invoice]],
    ) -> dict[int, tuple[Invoice, str, str | None]]:
        out: dict[int, tuple[Invoice, str, str | None]] = {}
        for row, action in rows:
            if row.primary_mismatch_type in NEVER_CARRIED or row.status == "GREY":
                continue
            if row.matched_via == EARLIER:
                continue  # an earlier month's entry; its own open item tracks it
            books_only = row.primary_mismatch_type in BOOKS_ONLY
            if not books_only and (action not in OPEN_ACTIONS or row.status == "GREEN"):
                continue
            if books_only and action in ("ACCEPT", "REJECT"):
                continue
            for invoice in links.get(row.id, []):
                if invoice.run_id == run.id:
                    out[invoice.id] = (invoice, row.primary_mismatch_type, action)
        return out

    def lock(self, run: ReconRun, allow_undecided: bool) -> dict[str, Any]:
        if run.status == "LOCKED":
            raise ApiError(409, "ALREADY_LOCKED", "This month is already locked.")
        if run.status != "MATCHED":
            raise ApiError(409, "NOT_MATCHED", "Run matching before locking the month.")
        if run.sanity_warning and not run.sanity_acknowledged:
            raise ApiError(409, "WARNING_OPEN", "Review the matching warning before locking.")
        preview = self.lock_preview(run)
        if preview["undecided"] and not allow_undecided:
            raise ApiError(
                409,
                "UNDECIDED_ROWS",
                f"{preview['undecided']} row(s) still need a decision. Decide them, or lock "
                "anyway to carry them forward as open.",
                {"undecided": preview["undecided"]},
            )
        rows = self._rows(run)
        links = self._books_links([r.id for r, _ in rows])
        carry = self._to_carry(run, rows, links)

        existing = {
            item.invoice_id: item
            for item in self.session.scalars(select(OpenItem).where(OpenItem.from_run_id == run.id))
        }
        for invoice_id, old in existing.items():
            if invoice_id not in carry and old.status == "OPEN":
                self.session.delete(old)
        for invoice_id, (_, mtype, action) in carry.items():
            item = existing.get(invoice_id)
            if item is None:
                self.session.add(
                    OpenItem(
                        org_id=run.org_id,
                        buyer_gstin=run.buyer_gstin,
                        invoice_id=invoice_id,
                        from_run_id=run.id,
                        from_period=run.return_period,
                        mismatch_type=mtype,
                        decision=action,
                        status="OPEN",
                    )
                )
            elif item.status == "OPEN":
                item.mismatch_type, item.decision = mtype, action

        # Earlier months' open items settled in this month.
        settled = {
            invoice.id
            for row, action in rows
            if row.matched_via == EARLIER and action not in ("PENDING", "DEFER")
            for invoice in links.get(row.id, [])
        }
        now = datetime.now(UTC)
        matched = 0
        if settled:
            for item in self.session.scalars(
                select(OpenItem).where(
                    OpenItem.invoice_id.in_(list(settled)), OpenItem.status == "OPEN"
                )
            ):
                item.status, item.matched_in_run_id, item.closed_at = "MATCHED", run.id, now
                matched += 1

        run.status = "LOCKED"
        run.locked_by = self.user.id
        run.locked_at = now
        audit.record(
            self.session, "RUN_LOCKED", org_id=self.org.id, actor=self.user, run=run,
            carried_forward=len(carry), matched_from_earlier=matched,
            undecided=preview["undecided"],
        )  # fmt: skip
        self.session.commit()
        broker.publish(run.id, {"type": "changed", "kind": "locked"})
        return {**preview, "status": run.status, "carried_forward": len(carry),
                "matched_from_earlier": matched}  # fmt: skip

    def unlock(self, run: ReconRun, reason: str) -> None:
        if self.user.role != "ADMIN":
            raise ApiError(403, "ADMIN_ONLY", "Only an admin can unlock a month.")
        if run.status != "LOCKED":
            raise ApiError(409, "NOT_LOCKED", "This month is not locked.")
        reason = reason.strip()
        if len(reason) < 10:
            raise ApiError(422, "REASON_REQUIRED", "Say why the month is being unlocked.")
        # Items this month had settled are open again until it is locked again.
        for item in self.session.scalars(
            select(OpenItem).where(OpenItem.matched_in_run_id == run.id)
        ):
            item.status, item.matched_in_run_id, item.closed_at = "OPEN", None, None
        run.status = "MATCHED"
        run.unlocked_by = self.user.id
        run.unlocked_at = datetime.now(UTC)
        run.unlock_reason = reason[:500]
        audit.record(self.session, "RUN_UNLOCKED", org_id=self.org.id, actor=self.user, run=run,
                     reason=reason[:500])  # fmt: skip
        self.session.commit()
        broker.publish(run.id, {"type": "changed", "kind": "unlocked"})

    def open_items(self, run: ReconRun) -> list[dict[str, Any]]:
        """Open items from earlier months for this buyer GSTIN, with where they stand."""
        matched_here = {
            invoice_id: row_id
            for invoice_id, row_id in self.session.execute(
                select(MatchResultInvoice.invoice_id, MatchResult.id)
                .join(MatchResult, MatchResult.id == MatchResultInvoice.match_result_id)
                .where(MatchResult.run_id == run.id, MatchResult.matched_via == EARLIER)
            ).all()
        }
        out = []
        for item, invoice, file_name in self.session.execute(
            select(OpenItem, Invoice, SourceFile.original_name)
            .join(Invoice, Invoice.id == OpenItem.invoice_id)
            .join(SourceFile, SourceFile.id == Invoice.source_file_id)
            .where(
                OpenItem.org_id == self.org.id,
                OpenItem.buyer_gstin == run.buyer_gstin,
                OpenItem.from_period < run.return_period,
                (OpenItem.status == "OPEN") | (OpenItem.matched_in_run_id == run.id),
            )
            .order_by(OpenItem.from_period, Invoice.supplier_name, Invoice.id)
        ).all():
            out.append(
                {
                    "id": item.id,
                    "from_period": item.from_period,
                    "mismatch_type": item.mismatch_type,
                    "decision": item.decision,
                    "status": item.status,
                    "matched_row_id": matched_here.get(invoice.id),
                    "supplier_gstin": invoice.supplier_gstin,
                    "supplier_name": invoice.supplier_name,
                    "invoice_no": invoice.invoice_no_raw,
                    "invoice_date": invoice.invoice_date,
                    "total_tax": invoice.total_tax,
                    "file_name": file_name,
                }
            )
        return out

    # --- Run versions (PER-07) -----------------------------------------------------------

    def _reusable(self, run: ReconRun) -> list[tuple[MatchResult, Decision]]:
        if run.previous_run_id is None or run.status != "MATCHED":
            return []
        previous = {
            row.identity_key: (row, decision)
            for row, decision in self.session.execute(
                select(MatchResult, Decision)
                .join(Decision, Decision.id == MatchResult.current_decision_id)
                .where(
                    MatchResult.run_id == run.previous_run_id,
                    Decision.action != "CLEARED",
                )
            ).all()
        }
        out = []
        for row, action in self._rows(run):
            if action is not None or not row.identity_key:
                continue
            found = previous.get(row.identity_key)
            if found is None:
                continue
            old_row, decision = found
            if old_row.input_hash == row.input_hash and decision.action in (
                row.allowed_actions or []
            ):
                out.append((row, decision))
        return out

    def reusable_count(self, run: ReconRun) -> int:
        return len(self._reusable(run))

    def reuse_decisions(self, run: ReconRun) -> int:
        ensure_writable(run)
        pairs = self._reusable(run)
        for row, old in pairs:
            decision = Decision(
                run_id=run.id,
                match_result_id=row.id,
                action=old.action,
                note=old.note,
                followed_suggestion=old.action == row.rule_action,
                kind="REUSED",
                row_version=row.row_version + 1,
                after_unlock=run.unlocked_at is not None,
                decided_by=self.user.id,
            )
            self.session.add(decision)
            self.session.flush()
            row.current_decision_id = decision.id
            row.row_version += 1
        refresh_messages(self.session, run)
        if pairs:
            audit.record(self.session, "DECISIONS_REUSED", org_id=self.org.id, actor=self.user,
                         run=run, count=len(pairs), from_run_id=run.previous_run_id)  # fmt: skip
        self.session.commit()
        broker.publish(run.id, {"type": "changed", "kind": "decisions_reused"})
        return len(pairs)
