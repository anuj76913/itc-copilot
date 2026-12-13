"""Pairing corrections: confirm / dismiss a hint, resolve an ambiguous row, manual pair,
unpair (arch 6.3 "User corrections"; edge cases MAT-09, MAT-10, MAT-11).

Every correction rebuilds only the affected rows, re-classifies them with the same rules
as the engine, and keeps manual pairs marked ``MANUAL_MATCH``.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.matching.classifier import Classification, Issue, classify
from app.matching.engine import Group
from app.matching.normaliser import raw_key
from app.matching.records import MatchRecord
from app.models import Invoice, MatchHint, MatchResult, MatchResultInvoice, ReconRun
from app.services import audit
from app.services.match_store import delete_results
from app.services.matching import MatchingService, _to_record
from app.services.reminder_status import refresh_messages


class CorrectionService:
    def __init__(self, matching: MatchingService) -> None:
        self.matching = matching
        self.session: Session = matching.session

    # --- helpers ---------------------------------------------------------------------

    def _check_run(self, run: ReconRun) -> None:
        if run.status == "LOCKED":
            raise ApiError(409, "RUN_LOCKED", "This month is locked.")
        if run.status != "MATCHED":
            raise ApiError(409, "NOT_MATCHED", "Run matching first.")

    def _row(self, run: ReconRun, row_id: int) -> MatchResult:
        row = self.session.get(MatchResult, row_id)
        if row is None or row.run_id != run.id:
            raise ApiError(404, "not_found", "Row not found.")
        return row

    def _invoices_of(self, row_ids: list[int]) -> dict[int, list[Invoice]]:
        links = self.session.execute(
            select(MatchResultInvoice, Invoice)
            .join(Invoice, Invoice.id == MatchResultInvoice.invoice_id)
            .where(
                MatchResultInvoice.match_result_id.in_(row_ids),
                MatchResultInvoice.role != "SUPERSEDED",
            )
            .order_by(Invoice.id)
        ).all()
        out: dict[int, list[Invoice]] = {i: [] for i in row_ids}
        for link, invoice in links:
            out[link.match_result_id].append(invoice)
        return out

    def _records(self, invoices: list[Invoice]) -> list[MatchRecord]:
        return [_to_record(i, {}) for i in invoices]

    def _replace(
        self,
        run: ReconRun,
        old_row_ids: list[int],
        groups: list[Group],
        manual_note: str | None,
        event: str,
    ) -> list[int]:
        """Delete old rows, store classified new groups, keep run stats roughly current."""
        delete_results(self.session, list(dict.fromkeys(old_row_ids)))
        classified: list[tuple[Group, Classification]] = []
        for group in groups:
            c = classify(group, self.matching.config)
            if manual_note is not None and group.kind in ("PAIR", "SPLIT"):
                c.issues.append(Issue("MANUAL_MATCH", "INFO", {"note": manual_note}))
            classified.append((group, c))
        origin = "MANUAL" if manual_note is not None else "ENGINE"
        ids = self.matching.store_groups(run, classified, origin=origin)
        audit.record(
            self.session, event, org_id=self.matching.org.id, actor=self.matching.user, run=run,
            old_row_ids=sorted(set(old_row_ids)), new_row_ids=ids, note=manual_note,
            invoice_ids=sorted(r.id for g in groups for r in (*g.books, *g.portal)),
        )  # fmt: skip
        refresh_messages(self.session, run)
        self.session.commit()
        return ids

    @staticmethod
    def _via(books: list[MatchRecord], portal: MatchRecord) -> str:
        b = books[0]
        if all(x.gstin == portal.gstin for x in books):
            if all(raw_key(x.raw) == raw_key(portal.raw) for x in books):
                return "EXACT"
            if all(x.norm and x.norm == portal.norm for x in books):
                return "NORMALISED"
            return "MANUAL"
        if b.pan and b.pan == portal.pan and b.norm == portal.norm:
            return "CROSS_GSTIN"
        return "MANUAL"

    def _pair_group(self, books: list[MatchRecord], portal: MatchRecord) -> Group:
        kind = "PAIR" if len(books) == 1 else "SPLIT"
        return Group(kind, books=books, portal=[portal], via=self._via(books, portal))

    # --- corrections -----------------------------------------------------------------

    def pair(
        self, run: ReconRun, row_id: int, invoice_ids: list[int], note: str | None
    ) -> list[int]:
        """Pair chosen invoices into one row (MAT-09 resolve ambiguous, MAT-11 manual pair).

        The invoices may come from this row and from other unmatched rows. Everything
        else in the affected rows becomes an unmatched row again.
        """
        self._check_run(run)
        note = (note or "").strip()
        if not note:
            raise ApiError(
                422, "NOTE_REQUIRED", "Add a note saying why these invoices belong together."
            )
        self._row(run, row_id)
        wanted = list(dict.fromkeys(invoice_ids))
        links = self.session.execute(
            select(MatchResultInvoice, MatchResult)
            .join(MatchResult, MatchResult.id == MatchResultInvoice.match_result_id)
            .where(
                MatchResult.run_id == run.id,
                MatchResultInvoice.invoice_id.in_(wanted),
                MatchResultInvoice.role != "SUPERSEDED",
            )
        ).all()
        if len({link.invoice_id for link, _ in links}) != len(wanted):
            raise ApiError(404, "not_found", "Some invoices are not in this month's rows.")
        affected = {row.id: row for _, row in links}
        affected.setdefault(row_id, self._row(run, row_id))
        for other in affected.values():
            if other.primary_mismatch_type not in _UNMATCHED_TYPES:
                raise ApiError(
                    409,
                    "ALREADY_MATCHED",
                    "One of the invoices is already matched. Unpair it first.",
                    {"row_id": other.id},
                )
        invoices = self._invoices_of(list(affected))
        chosen = [i for row in invoices.values() for i in row if i.id in wanted]
        books = self._records([i for i in chosen if i.source == "BOOKS"])
        portal = self._records([i for i in chosen if i.source == "PORTAL"])
        if not books or len(portal) != 1:
            raise ApiError(
                422,
                "PAIR_INVALID",
                "Choose one portal record and one or more invoices from your books.",
            )
        if any(r.na_reason for r in (*books, *portal)):
            raise ApiError(422, "PAIR_INVALID", "Rows that are not applicable cannot be paired.")
        group = self._pair_group(books, portal[0])
        rest = [
            Group("LEFTOVER", books=[r]) if r.side == "BOOKS" else Group("LEFTOVER", portal=[r])
            for row in invoices.values()
            for r in self._records([i for i in row if i.id not in wanted])
        ]
        return self._replace(run, list(affected), [group, *rest], note, "MANUAL_PAIR")

    def unpair(self, run: ReconRun, row_id: int) -> list[int]:
        """Undo a pair: every invoice becomes an unmatched row (MAT-10)."""
        self._check_run(run)
        row = self._row(run, row_id)
        if row.primary_mismatch_type in _UNMATCHED_TYPES or row.status == "GREY":
            raise ApiError(409, "NOT_PAIRED", "This row is not a pair.")
        records = self._records(self._invoices_of([row_id])[row_id])
        groups = [
            Group("LEFTOVER", books=[r]) if r.side == "BOOKS" else Group("LEFTOVER", portal=[r])
            for r in records
        ]
        return self._replace(run, [row_id], groups, None, "UNPAIR")

    def resolve_hint(
        self, run: ReconRun, hint_id: int, confirm: bool, note: str | None
    ) -> list[int]:
        """Confirm (pair the two rows) or dismiss (both become plain unmatched rows)."""
        self._check_run(run)
        hint = self.session.get(MatchHint, hint_id)
        if hint is None or hint.run_id != run.id:
            raise ApiError(404, "not_found", "Hint not found.")
        if confirm:
            label = {"GSTIN_TYPO": "GSTIN typo", "NUMBER_TYPO": "number typo"}.get(
                hint.hint_type, "possible match"
            )
            audit.record(
                self.session, "HINT_CONFIRMED", org_id=self.matching.org.id,
                actor=self.matching.user, run=run, hint_id=hint.id, hint_type=hint.hint_type,
            )  # fmt: skip
            return self.pair(
                run,
                hint.books_result_id,
                [hint.books_invoice_id, hint.portal_invoice_id],
                note or f"Confirmed {label} hint.",
            )
        row_ids = [hint.books_result_id, hint.portal_result_id]
        invoices = self._invoices_of(row_ids)
        groups = [
            Group("LEFTOVER", books=[r]) if r.side == "BOOKS" else Group("LEFTOVER", portal=[r])
            for row in invoices.values()
            for r in self._records(row)
        ]
        return self._replace(run, row_ids, groups, None, "HINT_DISMISSED")

    def pair_candidates(self, run: ReconRun, row_id: int) -> list[MatchResult]:
        """Unmatched rows on the other side from the same supplier PAN, for manual pairing."""
        row = self._row(run, row_id)
        invoices = self._invoices_of([row_id])[row_id]
        if not invoices:
            return []
        sides = {i.source for i in invoices}
        pans = {i.supplier_pan for i in invoices if i.supplier_pan}
        candidates = self.session.scalars(
            select(MatchResult)
            .join(MatchResultInvoice, MatchResultInvoice.match_result_id == MatchResult.id)
            .join(Invoice, Invoice.id == MatchResultInvoice.invoice_id)
            .where(
                MatchResult.run_id == run.id,
                MatchResult.id != row.id,
                MatchResult.primary_mismatch_type.in_(_UNMATCHED_TYPES),
                Invoice.supplier_pan.in_(pans),
                ~Invoice.source.in_(sides) if len(sides) == 1 else Invoice.id.is_(None),
            )
            .order_by(MatchResult.sort_key)
            .limit(50)
        )
        return list(dict.fromkeys(candidates))


_UNMATCHED_TYPES = (
    "MISSING_ON_PORTAL",
    "MISSING_IN_BOOKS",
    "CN_MISSING_ON_PORTAL",
    "CN_MISSING_IN_BOOKS",
    "POSSIBLE_TYPO",
    "AMBIGUOUS",
)
