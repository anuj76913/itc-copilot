"""Matching service: run the engine on a run's invoices and store the results (arch 6.3-6.5)."""

import hashlib
import logging
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.matching.classifier import Classification, Issue, classify, input_hash
from app.matching.engine import Group, MatchConfig, match
from app.matching.normaliser import normalise_invoice_no, raw_key
from app.matching.records import MatchRecord
from app.models import (
    AiSuggestion,
    Decision,
    DecisionSnapshot,
    Invoice,
    MatchHint,
    MatchIssue,
    MatchResult,
    MatchResultInvoice,
    Organisation,
    ReconRun,
    SourceFile,
    SupplierProfile,
    User,
)
from app.rules.guardrail import RULE_TABLE_VERSION, STATUS_ORDER
from app.services import audit
from app.services.match_store import clear_match_results
from app.services.periods import (
    BOOKS_ONLY,
    EARLIER,
    deadline_info,
    earlier_books,
    earlier_originals,
    is_quarter_end,
    quarterly_suppliers,
)
from app.services.periods import today as periods_today
from app.services.reminder_status import REMINDER_TYPES, open_reminder_keys, refresh_messages
from app.services.templates import build_template
from app.settings import Settings

log = logging.getLogger(__name__)

STATUSES = ("RED", "AMBER", "GREEN", "GREY")


def identity_key(group: Group) -> str:
    """Which invoices a row links (not their amounts): stable across re-imports."""
    parts = sorted(
        f"{r.side}|{r.gstin}|{raw_key(r.raw)}|{r.doc}|{r.date.isoformat()}"
        for r in (*group.books, *group.portal, *group.candidates)
    )
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def _tax(records: list[MatchRecord]) -> Decimal | None:
    return sum((r.total_tax for r in records), Decimal(0)) if records else None


def _decision_out(item: tuple[Decision, str] | None) -> dict[str, Any] | None:
    if item is None or item[0].action == "CLEARED":
        return None
    decision, name = item
    return {
        "id": decision.id,
        "action": decision.action,
        "note": decision.note,
        "followed_suggestion": decision.followed_suggestion,
        "kind": decision.kind,
        "decided_by": name,
        "decided_at": decision.decided_at,
        "after_unlock": decision.after_unlock,
    }


def _suggestion_out(suggestion: AiSuggestion | None) -> dict[str, Any] | None:
    if suggestion is None:
        return None
    return {
        "id": suggestion.id,
        "guardrail_override": suggestion.guardrail_override,
        "fallback_reason": suggestion.fallback_reason,
        "model": suggestion.model,
        "explanation": suggestion.explanation,
        "reason": suggestion.reason,
        "supplier_action_needed": suggestion.supplier_action_needed,
        "suggested_action": suggestion.suggested_action,
        "source": suggestion.source,
        "confidence": suggestion.confidence,
        "confidence_display": suggestion.confidence_display,
    }


def _sort_key(status: str, name: str | None, number: str) -> str:
    """Grid order: worst status first, then supplier name, then invoice number."""
    return f"{STATUS_ORDER[status]}|{(name or '').lower()[:150]}|{number}"[:200]


def _to_record(invoice: Invoice, prefixes: dict[str, list[str]]) -> MatchRecord:
    norm = normalise_invoice_no(
        invoice.invoice_no_raw, prefixes.get(invoice.supplier_gstin or "", [])
    )
    invoice.invoice_no_norm = norm
    return MatchRecord(
        id=invoice.id,
        side=invoice.source,
        gstin=invoice.supplier_gstin,
        name=invoice.supplier_name,
        raw=invoice.invoice_no_raw,
        norm=norm,
        date=invoice.invoice_date,
        doc=invoice.doc_type,
        taxable=invoice.taxable_value,
        igst=invoice.igst,
        cgst=invoice.cgst,
        sgst=invoice.sgst,
        cess=invoice.cess,
        ref=invoice.source_row_ref,
        section=invoice.portal_section,
        amends_no=invoice.amends_invoice_no,
        amends_date=invoice.amends_invoice_date,
        reverse_charge=invoice.reverse_charge,
        itc_available=invoice.itc_available,
        itc_reason=invoice.itc_unavailable_reason,
        heads_known=invoice.tax_heads_known,
        na_reason=invoice.not_applicable_reason,
    )


class MatchingService:
    def __init__(self, session: Session, settings: Settings, org: Organisation, user: User) -> None:
        self.session = session
        self.settings = settings
        self.org = org
        self.user = user

    @property
    def config(self) -> MatchConfig:
        return MatchConfig(
            tolerance=self.settings.amount_tolerance,
            small_max_abs=self.settings.small_diff_max_abs,
            small_max_pct=self.settings.small_diff_max_pct,
        )

    # --- Readiness and state ---------------------------------------------------------

    def _active_files(self, run: ReconRun) -> list[SourceFile]:
        return list(
            self.session.scalars(
                select(SourceFile).where(
                    SourceFile.run_id == run.id, SourceFile.replaced_by_id.is_(None)
                )
            )
        )

    def check_ready(self, run: ReconRun) -> None:
        if run.status == "MATCHING":
            raise ApiError(409, "MATCH_IN_PROGRESS", "Matching is already running for this month.")
        if run.status == "LOCKED":
            raise ApiError(409, "RUN_LOCKED", "This month is locked.")
        files = self._active_files(run)
        books = [f for f in files if f.kind == "PURCHASE_REGISTER"]
        portal = [f for f in files if f.kind == "GSTR2B"]
        missing = []
        if not books:
            missing.append("Upload the Purchase Register.")
        if not portal:
            missing.append("Upload the GSTR-2B / IMS file.")
        if any(f.status != "PARSED" for f in books):
            missing.append("Finish the column mapping.")
        if missing:
            raise ApiError(409, "NOT_READY", " ".join(missing), {"steps": missing})

    def invoice_count(self, run: ReconRun) -> int:
        return self.session.scalar(select(func.count()).where(Invoice.run_id == run.id)) or 0

    def mark_started(self, run: ReconRun) -> None:
        run.status = "MATCHING"
        run.match_progress = 0
        run.match_error = None
        self.session.commit()

    def status(self, run: ReconRun) -> dict[str, Any]:
        return {
            "run_id": run.id,
            "status": run.status,
            "progress": run.match_progress,
            "matched_at": run.matched_at,
            "rule_table_version": run.rule_table_version,
            "stats": run.match_stats or {},
            "sanity_warning": run.sanity_warning,
            "sanity_acknowledged": run.sanity_acknowledged,
            "error": run.match_error,
        }

    def acknowledge(self, run: ReconRun) -> None:
        if run.status != "MATCHED":
            raise ApiError(409, "NOT_MATCHED", "Run matching first.")
        run.sanity_acknowledged = True
        audit.record(self.session, "WARNING_ACKNOWLEDGED", org_id=self.org.id, actor=self.user,
                     run=run)  # fmt: skip
        self.session.commit()

    # --- Matching --------------------------------------------------------------------

    def run_matching(self, run: ReconRun, progress: Callable[[int], None] | None = None) -> None:
        invoices = list(
            self.session.scalars(
                select(Invoice).where(Invoice.run_id == run.id).order_by(Invoice.id)
            )
        )
        profiles = self.session.scalars(
            select(SupplierProfile).where(SupplierProfile.org_id == self.org.id)
        )
        prefixes = {p.supplier_gstin: list(p.confirmed_prefixes or []) for p in profiles}
        records = [_to_record(i, prefixes) for i in invoices]
        books = [r for r in records if r.side == "BOOKS"]
        portal = [r for r in records if r.side == "PORTAL"]

        # Cross-period inputs (arch 6.11): earlier months' open and unmatched books entries
        # for pass 5, and originals of amendments filed for earlier months (DOC-06).
        earlier = earlier_books(self.session, run)
        earlier_records = [_to_record(inv, prefixes) for inv, _, _ in earlier.values()]
        amendments = [i for i in invoices if i.source == "PORTAL" and i.amends_invoice_no]
        originals = earlier_originals(self.session, run, amendments)

        outcome = match(books, portal, self.config, earlier_books=earlier_records,
                        progress=progress)  # fmt: skip
        for group in outcome.groups:
            for record in group.portal + group.candidates:
                if record.id in originals and not group.superseded:
                    group.superseded.append(_to_record(originals[record.id][0], prefixes))
        classified = [(g, classify(g, self.config)) for g in outcome.groups]
        quarterly = quarterly_suppliers(self.session, self.org.id)
        off_quarter = not is_quarter_end(run.return_period)
        for group, c in classified:
            if group.via == EARLIER:
                kind, period = next(
                    (earlier[r.id][1], earlier[r.id][2]) for r in group.books if r.id in earlier
                )
                c.issues.append(Issue(kind, "INFO", {"period": period}))
            for issue in c.issues:
                if issue.type == "AMENDED":
                    found = next(
                        (originals[r.id] for r in group.portal + group.candidates
                         if r.id in originals), None,
                    )  # fmt: skip
                    if found is not None:
                        issue.details = {**issue.details, "original_period": found[1]}
            if (
                off_quarter
                and c.type in BOOKS_ONLY
                and group.books
                and group.books[0].gstin in quarterly
            ):
                c.issues.append(Issue("QUARTERLY_SUPPLIER", "INFO", {}))

        clear_match_results(self.session, run)
        result_ids = self.store_groups(run, classified)
        self._store_hints(run, outcome.groups, result_ids)
        self.restore_decisions(run)
        refresh_messages(self.session, run)

        run.match_stats = self._stats(classified, books, portal, run)
        run.sanity_warning = self._sanity(run.match_stats)
        run.sanity_acknowledged = False
        run.rule_table_version = RULE_TABLE_VERSION
        run.status = "MATCHED"
        run.match_progress = 100
        run.match_error = None
        run.matched_at = datetime.now(UTC)
        audit.record(
            self.session, "RUN_MATCHED", org_id=self.org.id, actor=self.user, run=run,
            rows=len(classified), rule_table_version=RULE_TABLE_VERSION,
            from_earlier_months=sum(1 for g, _ in classified if g.via == EARLIER),
        )  # fmt: skip
        if run.sanity_warning:
            audit.record(self.session, "WARNING_SHOWN", org_id=self.org.id, actor=self.user,
                         run=run, code=run.sanity_warning.get("code"))  # fmt: skip
        self.session.commit()
        log.info("run matched", extra={"run_id": run.id, "rows": len(classified)})

    def store_groups(
        self,
        run: ReconRun,
        classified: list[tuple[Group, Classification]],
        origin: str = "ENGINE",
    ) -> list[int]:
        """Insert result rows, their invoice links, issues and template suggestions."""
        rows = []
        for group, c in classified:
            first = (group.books or group.portal or group.candidates)[0]
            name = next((r.name for r in group.records if r.name), None)
            rows.append(
                {
                    "run_id": run.id,
                    "status": c.status,
                    "primary_mismatch_type": c.type,
                    "rule_action": c.rule_action,
                    "allowed_actions": c.allowed_actions,
                    "matched_via": group.via,
                    "supplier_gstin": first.gstin,
                    "supplier_name": name[:300] if name else None,
                    "taxable_diff": c.taxable_diff,
                    "tax_diff": c.tax_diff,
                    "portal_lower": c.portal_lower,
                    "facts": c.facts,
                    "input_hash": input_hash(group, c),
                    "identity_key": identity_key(group),
                    "books_tax": _tax(group.books),
                    "portal_tax": _tax(group.portal),
                    "portal_itc_available": (
                        all(r.itc_available for r in group.portal) if group.portal else None
                    ),
                    "needs_review": False,
                    "row_version": 1,
                    "origin": origin,
                    "sort_key": _sort_key(c.status, name, first.raw),
                }
            )
        if not rows:
            return []
        ids = list(
            self.session.scalars(
                insert(MatchResult).returning(MatchResult.id, sort_by_parameter_order=True), rows
            )
        )
        links: list[dict[str, Any]] = []
        issues: list[dict[str, Any]] = []
        for result_id, (group, c) in zip(ids, classified, strict=True):
            for role, records in (
                ("MATCH", group.books + group.portal),
                ("CANDIDATE", group.candidates),
                ("SUPERSEDED", group.superseded),
            ):
                links += [
                    {"match_result_id": result_id, "invoice_id": r.id, "side": r.side, "role": role}
                    for r in records
                ]
            issues += [
                {
                    "match_result_id": result_id,
                    "mismatch_type": i.type,
                    "severity": i.severity,
                    "details": i.details,
                }
                for i in c.issues
            ]
        self.session.execute(insert(MatchResultInvoice), links)
        if issues:
            self.session.execute(insert(MatchIssue), issues)
        suggestions = []
        for result_id, (group, c), row in zip(ids, classified, rows, strict=True):
            template = build_template(group, c)
            suggestions.append(
                {
                    "match_result_id": result_id,
                    "explanation": template.explanation[:1000],
                    "suggested_action": c.rule_action,
                    "reason": template.reason[:500],
                    "supplier_action_needed": template.supplier_action_needed,
                    "confidence": None,
                    "confidence_display": "RULE_BASED",
                    "source": "TEMPLATE",
                    "guardrail_override": False,
                    "input_hash": row["input_hash"],
                }
            )
        self.session.execute(insert(AiSuggestion), suggestions)
        return ids

    def restore_decisions(self, run: ReconRun) -> None:
        """Give rebuilt rows their earlier decisions back (DEC-10). Facts changed ->
        the decision stays in history but the row is marked "review again"."""
        snapshots = list(
            self.session.scalars(
                select(DecisionSnapshot)
                .where(DecisionSnapshot.run_id == run.id)
                .order_by(DecisionSnapshot.id)
            )
        )
        if not snapshots:
            return
        by_identity = {s.identity_key: s for s in snapshots}
        results = self.session.scalars(
            select(MatchResult).where(
                MatchResult.run_id == run.id, MatchResult.identity_key.in_(list(by_identity))
            )
        )
        batch = uuid.uuid4().hex
        for result in results:
            snap = by_identity[result.identity_key]
            changed = snap.input_hash != result.input_hash
            allowed = snap.action in (result.allowed_actions or [])
            decision = Decision(
                run_id=run.id,
                match_result_id=result.id,
                action=snap.action,
                note=snap.note,
                followed_suggestion=snap.action == result.rule_action,
                kind="CARRIED",
                batch_id=batch,
                row_version=result.row_version + 1,
                decided_by=snap.decided_by,
                decided_at=snap.decided_at,
            )
            self.session.add(decision)
            self.session.flush()
            result.current_decision_id = decision.id
            result.row_version += 1
            result.needs_review = changed or not allowed
            if result.needs_review:
                audit.record(
                    self.session, "FACTS_CHANGED", org_id=self.org.id, actor=None, run=run,
                    identity_key=result.identity_key, row_id=result.id, kept_action=snap.action,
                    old_input_hash=snap.input_hash, new_input_hash=result.input_hash,
                )  # fmt: skip
        self.session.execute(delete(DecisionSnapshot).where(DecisionSnapshot.run_id == run.id))

    def _store_hints(self, run: ReconRun, groups: list[Group], result_ids: list[int]) -> None:
        result_of = {}
        for result_id, group in zip(result_ids, groups, strict=True):
            if group.kind == "LEFTOVER":
                result_of[group.records[0].id] = result_id
        seen = set()
        hints = []
        for group in groups:
            hint = group.hint
            if hint is None or id(hint) in seen:
                continue
            seen.add(id(hint))
            hints.append(
                {
                    "run_id": run.id,
                    "books_invoice_id": hint.books.id,
                    "portal_invoice_id": hint.portal.id,
                    "books_result_id": result_of[hint.books.id],
                    "portal_result_id": result_of[hint.portal.id],
                    "hint_type": hint.hint_type,
                    "status": "OPEN",
                }
            )
        if hints:
            self.session.execute(insert(MatchHint), hints)

    def _stats(
        self,
        classified: list[tuple[Group, Classification]],
        books: list[MatchRecord],
        portal: list[MatchRecord],
        run: ReconRun,
    ) -> dict[str, Any]:
        by_status = Counter(c.status for _, c in classified)
        by_type = Counter(c.type for _, c in classified)
        unmatched_books = sum(len(g.books) for g, _ in classified if g.kind == "LEFTOVER")
        unmatched_portal = sum(len(g.portal) for g, _ in classified if g.kind == "LEFTOVER")
        books_in_scope = sum(1 for r in books if not r.na_reason)
        portal_in_scope = sum(1 for r in portal if not r.na_reason)
        unconfirmed = [
            f.id
            for f in self._active_files(run)
            if f.kind == "PURCHASE_REGISTER" and not f.mapping_confirmed
        ]
        return {
            "rows": len(classified),
            "by_status": {s: by_status.get(s, 0) for s in STATUSES},
            "by_type": dict(sorted(by_type.items())),
            "books_in_scope": books_in_scope,
            "portal_in_scope": portal_in_scope,
            "books_unmatched": unmatched_books,
            "portal_unmatched": unmatched_portal,
            "books_unmatched_share": round(unmatched_books / books_in_scope, 4)
            if books_in_scope
            else 0,
            "portal_unmatched_share": round(unmatched_portal / portal_in_scope, 4)
            if portal_in_scope
            else 0,
            "unconfirmed_mappings": unconfirmed,
        }

    def _sanity(self, stats: dict[str, Any]) -> dict[str, Any] | None:
        """MAT-13: many unmatched rows usually mean the wrong period or GSTIN was uploaded."""
        threshold = self.settings.unmatched_warning_share
        books_share = stats["books_unmatched_share"]
        portal_share = stats["portal_unmatched_share"]
        if max(books_share, portal_share) <= threshold:
            return None
        return {
            "books_unmatched_share": books_share,
            "portal_unmatched_share": portal_share,
            "threshold": threshold,
            "message": (
                f"{round(books_share * 100)}% of your invoices and "
                f"{round(portal_share * 100)}% of the portal invoices did not match. "
                "Check that both files are for the same month and GSTIN before continuing."
            ),
        }

    # --- Reading results -------------------------------------------------------------

    def rows(
        self,
        run: ReconRun,
        status: str | None,
        mismatch_type: str | None,
        supplier: str | None,
        page: int,
        page_size: int,
        needs_review: bool | None = None,
        needs_action: bool | None = None,
    ) -> dict[str, Any]:
        query = select(MatchResult).where(MatchResult.run_id == run.id)
        if needs_review:
            query = query.where(MatchResult.needs_review.is_(True))
        if needs_action:
            decided = select(Decision.id).where(
                Decision.id == MatchResult.current_decision_id, Decision.action != "CLEARED"
            )
            query = query.where(
                MatchResult.status.in_(("AMBER", "RED")),
                or_(MatchResult.needs_review.is_(True), ~decided.exists()),
            )
        if status:
            query = query.where(MatchResult.status == status)
        if mismatch_type:
            query = query.where(MatchResult.primary_mismatch_type == mismatch_type)
        if supplier:
            like = f"%{supplier.strip().lower()}%"
            query = query.where(
                or_(
                    func.lower(MatchResult.supplier_name).like(like),
                    func.lower(MatchResult.supplier_gstin).like(like),
                )
            )
        total = self.session.scalar(select(func.count()).select_from(query.subquery())) or 0
        results = list(
            self.session.scalars(
                query.order_by(MatchResult.sort_key, MatchResult.id)
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        counts = dict(
            self.session.execute(
                select(MatchResult.status, func.count())
                .where(MatchResult.run_id == run.id)
                .group_by(MatchResult.status)
            ).all()
        )
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "counts": {s: counts.get(s, 0) for s in STATUSES},
            "items": self._serialise(results, detailed=False),
        }

    def serialise_ids(self, ids: list[int], detailed: bool = False) -> list[dict[str, Any]]:
        if not ids:
            return []
        found = {
            r.id: r
            for r in self.session.scalars(select(MatchResult).where(MatchResult.id.in_(ids)))
        }
        return self._serialise([found[i] for i in ids if i in found], detailed=detailed)

    def row_detail(self, run: ReconRun, row_id: int) -> dict[str, Any]:
        result = self.session.get(MatchResult, row_id)
        if result is None or result.run_id != run.id:
            raise ApiError(404, "not_found", "Row not found.")
        return self._serialise([result], detailed=True)[0]

    def _serialise(self, results: list[MatchResult], detailed: bool) -> list[dict[str, Any]]:
        if not results:
            return []
        ids = [r.id for r in results]
        link_rows = self.session.execute(
            select(MatchResultInvoice, Invoice, SourceFile.original_name)
            .join(Invoice, Invoice.id == MatchResultInvoice.invoice_id)
            .join(SourceFile, SourceFile.id == Invoice.source_file_id)
            .where(MatchResultInvoice.match_result_id.in_(ids))
            .order_by(Invoice.id)
        ).all()
        issue_rows = list(
            self.session.scalars(
                select(MatchIssue)
                .where(MatchIssue.match_result_id.in_(ids))
                .order_by(MatchIssue.id)
            )
        )
        hints = list(
            self.session.scalars(
                select(MatchHint).where(
                    or_(MatchHint.books_result_id.in_(ids), MatchHint.portal_result_id.in_(ids))
                )
            )
        )
        decision_ids = [r.current_decision_id for r in results if r.current_decision_id]
        decisions = {
            d.id: (d, name)
            for d, name in self.session.execute(
                select(Decision, User.name)
                .join(User, User.id == Decision.decided_by)
                .where(Decision.id.in_(decision_ids))
            ).all()
        }
        suggestions = {
            a.match_result_id: a
            for a in self.session.scalars(
                select(AiSuggestion)
                .where(AiSuggestion.match_result_id.in_(ids))
                .order_by(AiSuggestion.id)
            )
        }
        reminders: dict[str, dict[str, Any]] = {}
        for run_id in {r.run_id for r in results}:
            run = self.session.get(ReconRun, run_id)
            if run is not None:
                reminders |= open_reminder_keys(self.session, run)
        out: dict[int, dict[str, Any]] = {}
        for r in results:
            reminder = reminders.get(r.identity_key) if r.identity_key else None
            out[r.id] = {
                "id": r.id,
                "status": r.status,
                "type": r.primary_mismatch_type,
                "rule_action": r.rule_action,
                "allowed_actions": r.allowed_actions,
                "matched_via": r.matched_via,
                "supplier_gstin": r.supplier_gstin,
                "supplier_name": r.supplier_name,
                "taxable_diff": r.taxable_diff,
                "tax_diff": r.tax_diff,
                "portal_lower": r.portal_lower,
                "needs_review": r.needs_review,
                "row_version": r.row_version,
                "origin": r.origin,
                "decision": _decision_out(decisions.get(r.current_decision_id or 0)),
                "suggestion": _suggestion_out(suggestions.get(r.id)),
                "issues": [],
                "info": [],
                "books": [],
                "portal": [],
                "candidates": [],
                "superseded": [],
                "hint": None,
                "can_remind": r.primary_mismatch_type in REMINDER_TYPES,
                "reminder": (
                    {k: reminder[k] for k in ("id", "status", "created_at")} if reminder else None
                ),
            }
            if detailed:
                out[r.id]["facts"] = r.facts
                out[r.id]["issue_details"] = []
        for link, invoice, file_name in link_rows:
            key = {"CANDIDATE": "candidates", "SUPERSEDED": "superseded"}.get(
                link.role, "books" if link.side == "BOOKS" else "portal"
            )
            out[link.match_result_id][key].append(
                {
                    "id": invoice.id,
                    "side": invoice.source,
                    "file_name": file_name,
                    "source_row_ref": invoice.source_row_ref,
                    "supplier_gstin": invoice.supplier_gstin,
                    "supplier_name": invoice.supplier_name,
                    "invoice_no_raw": invoice.invoice_no_raw,
                    "invoice_date": invoice.invoice_date,
                    "doc_type": invoice.doc_type,
                    "portal_section": invoice.portal_section,
                    "itc_available": invoice.itc_available,
                    "reverse_charge": invoice.reverse_charge,
                    "itc_unavailable_reason": invoice.itc_unavailable_reason,
                    "taxable_value": invoice.taxable_value,
                    "igst": invoice.igst,
                    "cgst": invoice.cgst,
                    "sgst": invoice.sgst,
                    "cess": invoice.cess,
                    "total_tax": invoice.total_tax,
                }
            )
        for issue in issue_rows:
            row = out[issue.match_result_id]
            (row["info"] if issue.severity == "INFO" else row["issues"]).append(issue.mismatch_type)
            if detailed:
                row["issue_details"].append(
                    {
                        "type": issue.mismatch_type,
                        "severity": issue.severity,
                        "details": issue.details,
                    }
                )
        for hint in hints:
            for own, other in (
                (hint.books_result_id, hint.portal_result_id),
                (hint.portal_result_id, hint.books_result_id),
            ):
                if own in out:
                    out[own]["hint"] = {
                        "id": hint.id,
                        "hint_type": hint.hint_type,
                        "status": hint.status,
                        "other_row_id": other,
                    }
        # Claim deadline (PER-05): depends on today and the decision, so worked out on read.
        today = periods_today()
        for r in results:
            row = out[r.id]
            current = decisions.get(r.current_decision_id or 0)
            action = (
                None if current is None or current[0].action == "CLEARED" else current[0].action
            )
            dates = [b["invoice_date"] for b in row["books"]]
            row["deadline"] = deadline_info(dates, action, r.status, self.settings, today)
            if row["deadline"]:
                row["info"].append("DEADLINE_NEAR")
        if detailed:
            for result_id in ids:
                history = self.session.execute(
                    select(Decision, User.name)
                    .join(User, User.id == Decision.decided_by)
                    .where(Decision.match_result_id == result_id)
                    .order_by(Decision.id)
                ).all()
                out[result_id]["decision_history"] = [_decision_out(h) for h in history]
        return [out[i] for i in ids]
