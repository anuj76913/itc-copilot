"""Rule-based explanations for every row (implementation plan Phase 3).

These are shown whenever AI is off, fails or is overridden (principle P5), so every
mismatch type must have one. Wording is plain English for non-experts; amounts use Indian
grouping. Text marked (confirm with CA) in arch 6.5 follows the draft guardrail rows.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.matching.classifier import Classification
from app.matching.engine import Group
from app.matching.records import MatchRecord

HINT_TEXT = {
    "GSTIN_TYPO": (
        "A portal invoice with the same number, date and amount is under GSTIN {other_gstin}; "
        "the GSTIN in your books may have a typo."
    ),
    "NUMBER_TYPO": (
        "A portal invoice from the same supplier with the same amount is numbered "
        "{other_no}; one of the two numbers may be mistyped."
    ),
    "DOC_TYPE": (
        "The same number appears on the other side as a different document type "
        "(invoice or credit note); one side may have the wrong type."
    ),
}

NOT_APPLICABLE_TEXT = {
    "UNREGISTERED_SUPPLIER": (
        "This purchase is from a supplier without a GSTIN, so there is no ITC on it."
    ),
    "ZERO_TAX": "No tax was charged on this invoice, so there is no ITC on it.",
    "IMPORT_OF_GOODS": "Imports of goods (bill of entry) are not reconciled in this version.",
}


@dataclass(frozen=True)
class Template:
    explanation: str
    reason: str
    supplier_action_needed: str | None = None


def indian_money(value: Decimal | str | None) -> str:
    """Decimal('108000') -> 'Rs 1,08,000.00'; negative -> '-Rs 900.00'."""
    if value is None:
        return "Rs 0.00"
    amount = Decimal(value).quantize(Decimal("0.01"))
    sign = "-" if amount < 0 else ""
    whole, fraction = f"{abs(amount):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return f"{sign}Rs {whole}.{fraction}"


def _pair(books: MatchRecord | None, portal: MatchRecord | None) -> tuple[MatchRecord, MatchRecord]:
    if books is None or portal is None:
        raise ValueError("this template needs a books and a portal record")
    return books, portal


def _date(record: MatchRecord) -> str:
    return record.date.strftime("%d-%m-%Y")


def _side(facts: dict[str, Any], side: str) -> dict[str, str]:
    return facts.get(side) or {}


def _template_for(group: Group, c: Classification) -> Template:
    facts = c.facts
    books = group.books[0] if group.books else None
    portal = group.portal[0] if group.portal else None
    record = books or portal or group.candidates[0]
    number = record.raw
    supplier = record.name or "the supplier"
    b, p = _side(facts, "books"), _side(facts, "portal")
    diff = facts.get("differences", {})

    match c.type:
        case "MATCHED":
            return Template(
                "The GSTIN, invoice number and amounts match the portal.",
                "Everything matches, so it is safe to accept.",
            )
        case "INVOICE_NO_FORMAT":
            books, portal = _pair(books, portal)
            return Template(
                f"The invoice number is written as {books.raw} in your books and {portal.raw} on "
                "the portal; the GSTIN and amounts match.",
                "It is the same invoice in a different format: accept after you check it.",
            )
        case "SPLIT_BOOKING":
            return Template(
                f"Invoice {number} is booked as {len(group.books)} entries in your books; "
                f"together they match the portal's {indian_money(p.get('taxable_value'))} "
                "taxable value.",
                "Accept after you confirm the entries belong to one invoice.",
            )
        case "AMOUNT_DIFF_SMALL" | "AMOUNT_DIFF_BIG":
            size = "small" if c.type == "AMOUNT_DIFF_SMALL" else "large"
            return Template(
                f"Your books show taxable value {indian_money(b.get('taxable_value'))} and tax "
                f"{indian_money(b.get('total_tax'))}; the portal shows "
                f"{indian_money(p.get('taxable_value'))} and {indian_money(p.get('total_tax'))}. "
                f"The tax differs by {indian_money(diff.get('total_tax'))}.",
                f"There is a {size} difference: keep it pending until the supplier corrects "
                "the invoice.",
                f"Amend invoice {number} in GSTR-1 to taxable value "
                f"{indian_money(b.get('taxable_value'))} and tax "
                f"{indian_money(b.get('total_tax'))}.",
            )
        case "TAX_HEAD_MISMATCH":
            books_type = "IGST" if Decimal(b.get("igst", "0")) else "CGST and SGST"
            portal_type = "IGST" if Decimal(p.get("igst", "0")) else "CGST and SGST"
            return Template(
                f"The total tax matches, but your books show {books_type} and the portal shows "
                f"{portal_type}.",
                "The tax type is wrong, usually a place-of-supply error: keep it pending until "
                "the supplier corrects it.",
                f"Amend invoice {number} with the correct tax type ({books_type}).",
            )
        case "RCM":
            return Template(
                "The supplier reported this invoice under reverse charge.",
                "ITC on it is available only after you pay the tax under reverse charge.",
            )
        case "ITC_NOT_AVAILABLE":
            reason = next((r.itc_reason for r in group.portal if r.itc_reason), None)
            suffix = f" (portal reason: {reason})" if reason else ""
            return Template(
                f"The portal marks ITC on this invoice as not available{suffix}.",
                "Do not claim ITC on this invoice.",
            )
        case "GSTIN_MISMATCH":
            books, portal = _pair(books, portal)
            return Template(
                f"The supplier reported this invoice under GSTIN {portal.gstin}, but your books "
                f"show {books.gstin}.",
                "Reject it on IMS and ask the supplier to issue it under the correct GSTIN.",
                f"Re-issue invoice {number} under GSTIN {books.gstin}.",
            )
        case "MISSING_ON_PORTAL":
            return Template(
                f"Invoice {number} dated {_date(record)} from {supplier} is in your books but "
                "not in this month's GSTR-2B.",
                "Do not claim it this month; ask the supplier to file it.",
                f"File invoice {number} dated {_date(record)} in GSTR-1.",
            )
        case "MISSING_IN_BOOKS":
            return Template(
                f"Invoice {number} dated {_date(record)} from {supplier} is on the portal but "
                "not in your books.",
                "Keep it pending until you confirm the goods or services were received and "
                "book the invoice.",
            )
        case "CN_MISSING_ON_PORTAL":
            return Template(
                f"Credit note {number} is in your books, but the supplier has not reported it.",
                "No IMS action is possible yet; ask the supplier to report the credit note.",
                f"Report credit note {number} dated {_date(record)} in GSTR-1.",
            )
        case "CN_MISSING_IN_BOOKS":
            tax = _side(facts, "portal").get("total_tax")
            return Template(
                f"The supplier reported credit note {number}, which is not in your books.",
                f"Book the credit note; accepting it reduces your ITC by "
                f"{indian_money(abs(Decimal(tax or '0')))}.",
            )
        case "DUPLICATE_IN_BOOKS":
            return Template(
                f"Invoice {number} appears more than once in your books.",
                "Do not claim it twice: remove the extra entry from your books.",
            )
        case "DUPLICATE_ON_PORTAL":
            return Template(
                f"The supplier reported invoice {number} more than once.",
                "Reject the extra record and ask the supplier to remove it.",
                f"Remove the duplicate entry for invoice {number}.",
            )
        case "AMBIGUOUS":
            return Template(
                f"There is more than one possible match for invoice {number}.",
                "Pick the correct match first.",
            )
        case "POSSIBLE_TYPO":
            hint = group.hint
            if hint is None:
                return Template("A possible match was found.", "Confirm or dismiss it.")
            other = hint.portal if record.side == "BOOKS" else hint.books
            text = HINT_TEXT[hint.hint_type].format(other_gstin=other.gstin, other_no=other.raw)
            return Template(text, "Confirm or dismiss the possible match.")
        case "NOT_APPLICABLE":
            text = NOT_APPLICABLE_TEXT.get(record.na_reason or "", "This row is not part of ITC.")
            return Template(text, "Not part of ITC reconciliation.")
    raise KeyError(f"no template for {c.type}")


def _info_sentences(group: Group, c: Classification) -> list[str]:
    sentences = []
    for issue in c.issues:
        if issue.type == "AMENDED":
            sentences.append("The supplier has amended this invoice.")
        elif issue.type == "DATE_DIFF":
            sentences.append(
                f"The dates differ ({issue.details.get('books')} in your books, "
                f"{issue.details.get('portal')} on the portal)."
            )
        elif issue.type == "MANUAL_MATCH":
            sentences.append("You matched these invoices by hand.")
        elif issue.type == "HEADS_UNKNOWN":
            sentences.append("Your file gave only total tax, so the tax types were not compared.")
    return sentences


def build_template(group: Group, c: Classification) -> Template:
    template = _template_for(group, c)
    extra = " ".join(_info_sentences(group, c))
    if extra:
        template = Template(
            f"{template.explanation} {extra}", template.reason, template.supplier_action_needed
        )
    return template
