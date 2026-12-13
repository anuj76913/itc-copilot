# D6: IMS actions per record type, and the IMS banner wording

- **Status:** Draft for CA session
- **Owner:** CA advisor + Product
- **Needed by:** draft Phase 0, final Phase 3
- **Signed off by / date:**
- **Related:** arch 6.5 (IMS record-type limits), section 10 (banner), section 9 (export);
  edge cases IMS-01 to IMS-03, IMS-06, DEC-04

## Context
In the MVP, decisions taken in ITC Copilot are **not** sent to the GST portal. The user
must take the same actions on IMS. Two risks:
- the user believes "Pending" in our app is enough, while IMS treats records with no action
  as accepted;
- the app offers an action that IMS does not allow for that record type.

## Proposal

**Banner (grid and export):**
> Decisions here are not sent to the GST portal. Take the same actions on IMS. Records you
> do not act on in IMS are treated as accepted.

**Export:** one column "Action to take on IMS" per row (Accept / Reject / Pending / No IMS
action: books only).

**Record-type limits table** (to be filled from the CA's answers):

| IMS record type | Accept | Reject | Pending |
|---|---|---|---|
| Invoice (B2B) | ? | ? | ? |
| Amended invoice (B2BA) | ? | ? | ? |
| Credit note (CDNR) | ? | ? | ? |
| Debit note (CDNR) | ? | ? | ? |
| Amended note (CDNRA) | ? | ? | ? |

The buttons a user sees are the intersection of this table and the guardrail table.

## Questions for the CA
1. Is the banner wording accurate today? Is "treated as accepted" the right plain-language
   way to describe deemed acceptance?
2. Which IMS actions are allowed for each record type above? Is "Pending" restricted for
   any of them?
3. Until when in the month can IMS actions be changed?
4. Anything else users commonly get wrong on IMS that the banner or export should warn
   about?

## Ruling
(To be filled in during the session.)

## Consequences
Fill the record-type limits config (Phase 2), banner text (Phase 3), export column
(Phase 6), user guide (Phase 7).
