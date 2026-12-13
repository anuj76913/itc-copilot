# D11: Reading Tally vouchers as a Purchase Register

- **Status:** Draft for CA session
- **Owner:** CA + Product
- **Needed by:** Phase 8 pilot (first customer using Tally XML)
- **Signed off by / date:**
- **Related:** `backend/app/importers/tally.py`; [agent/README.md](../../agent/README.md)

## Context

The Tally XML route reads vouchers instead of a report, so the app must decide which voucher
types are purchases and how ledger lines become taxable value and tax heads.

## Proposal (as built)

| Tally voucher type | Read as | Why |
|---|---|---|
| Purchase (and custom types with "Purchase" in the name) | Invoice | Supplier's tax invoice. |
| Debit Note | Credit Note | A purchase return; on GSTR-2B it appears as the supplier's credit note. |
| Credit Note | Debit Note | A supplier's debit note recorded by the buyer. |
| Anything else; cancelled or optional vouchers | Skipped (counted in the report) | Not purchases. |

- Supplier invoice number = *Supplier Invoice No.* (`REFERENCE`); its date, else the voucher date.
- Ledger lines: the party ledger is the invoice value; ledgers named IGST / Integrated, CGST /
  Central, SGST / UTGST / State / UT, or Cess are the tax heads; Round Off is ignored; every
  other ledger line and inventory line is taxable value. The import report lists which ledger
  went where.

## Questions for the CA

1. Is "Debit Note voucher = supplier's credit note" right for how your clients record purchase
   returns? Are there clients who use Purchase vouchers with negative amounts instead?
2. Should freight, packing and other charges on the invoice count in taxable value (as now)?
3. Ledgers that are input tax but named differently (e.g. "GST Input 9%"): ask the user to tag
   them, or match more names?

## Ruling

(To be filled in during the session.)
