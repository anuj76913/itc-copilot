# D7: Tax head mismatch (IGST vs CGST+SGST)

- **Status:** Draft for CA session
- **Owner:** CA advisor
- **Needed by:** Phase 2
- **Signed off by / date:**
- **Related:** arch 6.4, 6.5; edge case AMT-04; golden case C12

## Context
Total tax matches but the split differs: for example the books show CGST 5,400 + SGST
5,400 and the portal shows IGST 10,800 (golden case C12). This usually means the supplier
used the wrong place of supply.

## Proposal
- Type `TAX_HEAD_MISMATCH`, status **Red**.
- Suggested action **Pending**; allowed Accept, Pending, Reject.
- Remind supplier: "amend the invoice with the correct tax type / place of supply".
- Explanation: ITC is in the wrong head; claiming it as reported may cause problems.

## Questions for the CA
1. Is Pending + supplier reminder the right default, or should it be Reject?
2. Can the buyer claim ITC as it appears on the portal (in the wrong head) and set it off,
   or must it wait for the amendment?
3. Should a cess-only difference be treated the same way, or as an amount difference?

## Ruling
(To be filled in during the session.)

## Consequences
Guardrail row, template explanation and prompt example; golden case C12 if the action
changes.
