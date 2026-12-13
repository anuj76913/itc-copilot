"""Matching engine: passes 0a-7 (arch 6.3). Pure functions, no database.

Every record ends up in exactly one group. A group becomes one result row:

    NA         pass 0a  not applicable (unregistered, zero tax, IMPG, ISD)
    DUPLICATE  pass 0c  extra copy of a record on one side
    PAIR       pass 1-3 one books record with one portal record
    SPLIT      pass 1-2 several books records summing to one portal record (pass 4 rule)
    AMBIGUOUS  pass 1-3 more than one possible pairing; never guessed
    LEFTOVER   pass 6   unmatched record (pass 7 may link two leftovers with a hint)

Pass 5 (open items and earlier periods) receives ``earlier_books`` from Phase 6 on.
"""

from collections import defaultdict
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from app.matching.normaliser import lookalike_key, raw_key
from app.matching.records import MatchRecord

HINT_DATE_WINDOW_DAYS = 3


@dataclass
class MatchConfig:
    tolerance: Decimal = Decimal("10.00")
    small_max_abs: Decimal = Decimal("1000.00")
    small_max_pct: Decimal = Decimal("1.0")


@dataclass
class Group:
    kind: str  # NA | DUPLICATE | PAIR | SPLIT | AMBIGUOUS | LEFTOVER
    books: list[MatchRecord] = field(default_factory=list)
    portal: list[MatchRecord] = field(default_factory=list)
    candidates: list[MatchRecord] = field(default_factory=list)
    superseded: list[MatchRecord] = field(default_factory=list)
    via: str | None = None  # EXACT | NORMALISED | CROSS_GSTIN | EARLIER_PERIOD
    hint: "Hint | None" = None

    @property
    def records(self) -> list[MatchRecord]:
        return [*self.books, *self.portal, *self.candidates]


@dataclass
class Hint:
    hint_type: str  # GSTIN_TYPO | NUMBER_TYPO | DOC_TYPE
    books: MatchRecord
    portal: MatchRecord


@dataclass
class MatchOutcome:
    groups: list[Group]
    hints: list[Hint]


def _sums(records: Iterable[MatchRecord]) -> tuple[Decimal, Decimal]:
    items = list(records)
    return sum((r.taxable for r in items), Decimal(0)), sum(
        (r.total_tax for r in items), Decimal(0)
    )


def amounts_close(a: Iterable[MatchRecord], b: Iterable[MatchRecord], tolerance: Decimal) -> bool:
    (ta, xa), (tb, xb) = _sums(a), _sums(b)
    return abs(ta - tb) <= tolerance and abs(xa - xb) <= tolerance


# --- Pass 0 ------------------------------------------------------------------------------


def _apply_amendments(
    portal: list[MatchRecord],
) -> tuple[list[MatchRecord], dict[int, list[MatchRecord]]]:
    """Pass 0b: an amended record replaces its original when both are in the run."""
    originals: dict[tuple[Hashable, ...], MatchRecord] = {}
    for record in portal:
        if not record.is_amendment:
            originals.setdefault(
                (record.gstin, raw_key(record.raw), record.doc, record.date), record
            )
    superseded: dict[int, list[MatchRecord]] = {}
    removed: set[int] = set()
    for record in portal:
        if record.is_amendment:
            key = (record.gstin, raw_key(record.amends_no), record.doc, record.amends_date)
            original = originals.get(key)
            if original is not None and original.id not in removed:
                superseded.setdefault(record.id, []).append(original)
                removed.add(original.id)
    return [r for r in portal if r.id not in removed], superseded


def _split_duplicates(
    records: list[MatchRecord], tolerance: Decimal
) -> tuple[list[MatchRecord], list[MatchRecord]]:
    """Pass 0c: same key, same date and same amounts = duplicate (later copies)."""
    kept: list[MatchRecord] = []
    duplicates: list[MatchRecord] = []
    seen: dict[tuple[Hashable, ...], list[MatchRecord]] = defaultdict(list)
    for record in records:
        key = (record.gstin, record.norm or raw_key(record.raw), record.doc, record.fy, record.date)
        if any(amounts_close([record], [earlier], tolerance) for earlier in seen[key]):
            duplicates.append(record)
        else:
            seen[key].append(record)
            kept.append(record)
    return kept, duplicates


# --- Passes 1, 2 and 4 ---------------------------------------------------------------------


def _keyed_pass(
    books: list[MatchRecord],
    portal: list[MatchRecord],
    key: Callable[[MatchRecord], Hashable | None],
    via: str,
    cfg: MatchConfig,
    groups: list[Group],
) -> tuple[list[MatchRecord], list[MatchRecord]]:
    by_key_b: dict[Hashable, list[MatchRecord]] = defaultdict(list)
    by_key_p: dict[Hashable, list[MatchRecord]] = defaultdict(list)
    for record in books:
        k = key(record)
        if k is not None:
            by_key_b[k].append(record)
    for record in portal:
        k = key(record)
        if k is not None:
            by_key_p[k].append(record)
    used: set[int] = set()
    for k, b_list in by_key_b.items():
        p_list = by_key_p.get(k)
        if not p_list:
            continue
        if len(b_list) == 1 and len(p_list) == 1:
            groups.append(Group("PAIR", books=b_list, portal=p_list, via=via))
        elif len(p_list) == 1:
            # Pass 4 rule: several books entries for one portal record.
            kind = "SPLIT" if amounts_close(b_list, p_list, cfg.tolerance) else "AMBIGUOUS"
            groups.append(Group(kind, books=b_list, portal=p_list, via=via))
        else:
            groups.append(Group("AMBIGUOUS", books=b_list, candidates=p_list, via=via))
        used.update(r.id for r in (*b_list, *p_list))
    return [r for r in books if r.id not in used], [r for r in portal if r.id not in used]


def _exact_key(r: MatchRecord) -> Hashable | None:
    # A number with no usable characters (e.g. "INV") is never matched on (NRM-05).
    return (r.gstin, raw_key(r.raw), r.doc, r.fy) if r.norm else None


def _norm_key(r: MatchRecord) -> Hashable | None:
    return (r.gstin, r.norm, r.doc, r.fy) if r.norm else None


# --- Pass 3 ----------------------------------------------------------------------------


def _cross_gstin_pass(
    books: list[MatchRecord], portal: list[MatchRecord], cfg: MatchConfig, groups: list[Group]
) -> tuple[list[MatchRecord], list[MatchRecord]]:
    """Same PAN, different GSTIN, same normalised number and amounts (MAT-04)."""
    index: dict[Hashable, list[MatchRecord]] = defaultdict(list)
    for record in portal:
        if record.pan and record.norm:
            index[(record.pan, record.norm, record.doc, record.fy)].append(record)
    candidates: dict[int, list[MatchRecord]] = {}
    reverse: dict[int, list[MatchRecord]] = defaultdict(list)
    for record in books:
        if not (record.pan and record.norm):
            continue
        found = [
            p
            for p in index.get((record.pan, record.norm, record.doc, record.fy), [])
            if p.gstin != record.gstin and amounts_close([record], [p], cfg.tolerance)
        ]
        if found:
            candidates[record.id] = found
            for p in found:
                reverse[p.id].append(record)
    used: set[int] = set()
    for record in books:
        if record.id in used:
            continue
        found = [p for p in candidates.get(record.id, []) if p.id not in used]
        if not found:
            continue
        if len(found) == 1 and len(reverse[found[0].id]) == 1:
            groups.append(Group("PAIR", books=[record], portal=found, via="CROSS_GSTIN"))
            used.update((record.id, found[0].id))
        else:
            rivals = [b for p in found for b in reverse[p.id] if b.id not in used]
            group_books = list({b.id: b for b in [record, *rivals]}.values())
            groups.append(
                Group("AMBIGUOUS", books=group_books, candidates=found, via="CROSS_GSTIN")
            )
            used.update(r.id for r in (*group_books, *found))
    return [r for r in books if r.id not in used], [r for r in portal if r.id not in used]


# --- Pass 7 ----------------------------------------------------------------------------


def _hint_pass(books: list[MatchRecord], portal: list[MatchRecord], cfg: MatchConfig) -> list[Hint]:
    """Link likely pairs among leftovers for the user to confirm. Never auto-paired."""

    def gstin_typo(b: MatchRecord, p: MatchRecord) -> bool:
        return (
            b.gstin != p.gstin
            and b.norm is not None
            and b.norm == p.norm
            and b.doc == p.doc
            and b.date == p.date
            and amounts_close([b], [p], cfg.tolerance)
        )

    def number_typo(b: MatchRecord, p: MatchRecord) -> bool:
        if b.gstin != p.gstin or b.doc != p.doc or b.norm == p.norm:
            return False
        lookalike = b.norm is not None and lookalike_key(b.norm) == lookalike_key(p.norm)
        close = abs((b.date - p.date).days) <= HINT_DATE_WINDOW_DAYS and amounts_close(
            [b], [p], cfg.tolerance
        )
        return lookalike or close

    def doc_type(b: MatchRecord, p: MatchRecord) -> bool:
        return (
            b.gstin == p.gstin
            and b.norm is not None
            and b.norm == p.norm
            and b.fy == p.fy
            and b.doc != p.doc
            and abs(abs(b.taxable) - abs(p.taxable)) <= cfg.tolerance
        )

    hints: list[Hint] = []
    hinted: set[int] = set()
    for hint_type, test in (
        ("GSTIN_TYPO", gstin_typo),
        ("NUMBER_TYPO", number_typo),
        ("DOC_TYPE", doc_type),
    ):
        open_books = [b for b in books if b.id not in hinted]
        open_portal = [p for p in portal if p.id not in hinted]
        found = {b.id: [p for p in open_portal if test(b, p)] for b in open_books}
        reverse: dict[int, int] = defaultdict(int)
        for matches in found.values():
            for p in matches:
                reverse[p.id] += 1
        for b in open_books:
            matches = found[b.id]
            if len(matches) == 1 and reverse[matches[0].id] == 1:
                hints.append(Hint(hint_type, b, matches[0]))
                hinted.update((b.id, matches[0].id))
    return hints


# --- Entry point -----------------------------------------------------------------------


def match(
    books: list[MatchRecord],
    portal: list[MatchRecord],
    cfg: MatchConfig,
    earlier_books: list[MatchRecord] | None = None,
    progress: Callable[[int], None] | None = None,
) -> MatchOutcome:
    def report(percent: int) -> None:
        if progress:
            progress(percent)

    groups: list[Group] = []
    # Pass 0a: scope filter.
    in_books, in_portal = [], []
    for record in books:
        (
            groups.append(Group("NA", books=[record]))
            if record.na_reason
            else in_books.append(record)
        )
    for record in portal:
        (
            groups.append(Group("NA", portal=[record]))
            if record.na_reason
            else in_portal.append(record)
        )

    # Pass 0b: amendments; pass 0c: duplicates.
    in_portal, superseded = _apply_amendments(in_portal)
    in_books, dup_books = _split_duplicates(in_books, cfg.tolerance)
    in_portal, dup_portal = _split_duplicates(in_portal, cfg.tolerance)
    groups += [Group("DUPLICATE", books=[r]) for r in dup_books]
    groups += [Group("DUPLICATE", portal=[r]) for r in dup_portal]
    report(20)

    # Passes 1 and 2 (with the pass 4 split rule), then pass 3.
    in_books, in_portal = _keyed_pass(in_books, in_portal, _exact_key, "EXACT", cfg, groups)
    report(40)
    in_books, in_portal = _keyed_pass(in_books, in_portal, _norm_key, "NORMALISED", cfg, groups)
    report(60)
    in_books, in_portal = _cross_gstin_pass(in_books, in_portal, cfg, groups)
    report(70)

    # Pass 5: open items and earlier periods (Phase 6).
    if earlier_books:
        _, in_portal = _keyed_pass(
            list(earlier_books), in_portal, _norm_key, "EARLIER_PERIOD", cfg, groups
        )

    # Pass 7 hints, then pass 6 leftovers.
    hints = _hint_pass(in_books, in_portal, cfg)
    hint_of = {h.books.id: h for h in hints} | {h.portal.id: h for h in hints}
    groups += [Group("LEFTOVER", books=[r], hint=hint_of.get(r.id)) for r in in_books]
    groups += [Group("LEFTOVER", portal=[r], hint=hint_of.get(r.id)) for r in in_portal]
    report(90)

    for group in groups:
        for record in group.portal + group.candidates:
            group.superseded += superseded.get(record.id, [])
    return MatchOutcome(groups, hints)
