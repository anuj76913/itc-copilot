# D8: Quarterly (QRMP) suppliers

- **Status:** Draft for CA session
- **Owner:** CA advisor + Product
- **Needed by:** Phase 5 (flag), Phase 6 (detection from history)
- **Signed off by / date:**
- **Related:** arch 6.11, 6.9; edge case PER-03

## Context
Suppliers who file quarterly may report invoices only at quarter end, unless they use the
optional monthly upload. Their invoices then show as `MISSING_ON_PORTAL` in the first two
months of a quarter, which is expected, and a reminder would annoy the supplier.

## Proposal
- Supplier profile flag **"files quarterly"**: set by the user, or suggested by the system
  when, over past runs, the supplier's invoices appear only in quarter-end months.
- For flagged suppliers, in non-quarter-end months: keep `MISSING_ON_PORTAL` / Defer, add
  the info note `QUARTERLY_SUPPLIER` ("this supplier usually reports at quarter end"), and
  **no reminder by default** (the user can still send one).

## Questions for the CA
1. Is it correct that quarterly filers' invoices may legitimately appear only in the
   quarter-end GSTR-2B? How common is the optional monthly upload?
2. In which month should the buyer claim ITC on such invoices?
3. Is "no reminder in months 1-2" the right default?
4. How many months of history are enough to suggest the flag?

## Ruling
(To be filled in during the session.)

## Consequences
Supplier profile field (Phase 5), detection (Phase 6), template and prompt text.
