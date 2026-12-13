# D9: ITC claim deadline rule

- **Status:** Draft for CA session
- **Owner:** CA advisor
- **Needed by:** Phase 6
- **Signed off by / date:**
- **Related:** arch 6.11; edge cases PER-05, VAL-08; golden case C03 (a March invoice still
  being reconciled in November)

## Context
ITC on an invoice can only be claimed up to a deadline after the end of its financial
year. Invoices still Pending or Deferred close to that deadline risk being lost. The app
should warn the user (`DEADLINE_NEAR`).

## Proposal
- The rule lives in configuration, not code, so it can change with the law.
- Draft config: deadline = a fixed day and month in the year after the invoice's financial
  year, **or** an earlier event (such as filing the annual return) if the user records it.
  Exact values to be given by the CA.
- Warn from N days before the deadline (default 60), on the row and in the summary.

## Questions for the CA
1. What is the current deadline rule (date and any earlier trigger)?
2. Does the deadline apply to debit notes by their own date or the original invoice's date?
3. How far ahead should we warn?
4. Should the app block Accept after the deadline, or only warn?

## Ruling
(To be filled in during the session.)

## Consequences
Config values (Phase 6), `DEADLINE_NEAR` badge and summary line, template text.
