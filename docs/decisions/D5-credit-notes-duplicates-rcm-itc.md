# D5: Credit notes, portal duplicates, RCM and ITC-not-available

- **Status:** Draft for CA session
- **Owner:** CA advisor
- **Needed by:** draft Phase 0, sign-off end of Phase 2
- **Signed off by / date:**
- **Related:** arch 6.4, 6.5; edge cases DOC-01 to DOC-03, DOC-07, DOC-08, VAL-16, DEC-04;
  golden cases C23-C25, C28, C29, C19b

## Context
These mismatch types carry money and compliance risk, and the right action depends on GST
rules the team cannot settle alone. The guardrail table drives the suggested action, the
buttons a user may press, and the AI's instructions, so it must be correct.

## Proposal (current guardrail rows)

| Type | Status | Suggested | Allowed user actions | Reminder | Explanation must say |
|---|---|---|---|---|---|
| Credit note matched (C23) | Green | Accept | Accept, Pending, Reject | No | Accepting reduces ITC by the note's tax |
| `CN_MISSING_IN_BOOKS` (C24) | Red | Pending | Accept, Pending, Reject | No (internal: book the note) | The supplier has reduced the invoice; ITC must be reduced once accepted |
| `CN_MISSING_ON_PORTAL` (C25) | Red | Defer | Defer only | Yes: report the credit note | No IMS action possible until the supplier reports it |
| `DUPLICATE_ON_PORTAL` (C19b) | Red | Reject | Pending, Reject | Yes: remove the duplicate | Accepting both would double the ITC |
| `RCM` (C28) | Amber | Pending | Accept, Pending, Reject | No | ITC is available only after paying the tax under reverse charge |
| `ITC_NOT_AVAILABLE` (C29) | Red | Pending (do not claim) | Pending, Reject (Accept disabled) | No | The portal's reason |

## Questions for the CA
1. **Credit note on portal, not in books:** is "Pending" right, or should we suggest
   Accept (to reflect the reduction) once the buyer confirms the note is genuine? What
   happens on IMS if the buyer takes no action on a credit note?
2. **Credit note in books, not on portal:** is "Defer, remind supplier" right? Does the
   buyer need to reverse ITC anyway while waiting?
3. **Duplicate on portal:** should the extra record be Rejected or kept Pending? Any risk
   for the supplier if the buyer rejects it?
4. **Reverse charge:** should RCM rows count as "safe to claim" once accepted, or only after
   the RCM tax payment is recorded (we have no payment data in the MVP)?
5. **ITC not available:** should Accept be blocked, or allowed (accepting the record on IMS
   while not claiming ITC)? What are the common reasons the portal gives, and how should
   each be explained?
6. Are there other record types or flags in GSTR-2B/IMS we should treat specially?

## Ruling
(To be filled in during the session.)

## Consequences
Update arch 6.5 guardrail rows, the generator's `RULE_ACTION`, template explanations
(Phase 3) and prompt examples (Phase 4); regenerate golden datasets.
