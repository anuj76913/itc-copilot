# Project context: ITC reconciliation (GST)

Source: [problemStatement.txt](problemStatement.txt). This file holds the
full context of the problem statement in a structured form, for anyone
(person or AI agent) working on this project.

---

## 1. One-line summary
Monthly ITC reconciliation of purchases against GSTR-2B/IMS is slow,
manual and risky for non-expert accounts staff. The goal is to make it
take under an hour, with the human always making the final decision.

## 2. Domain background
| Term | Meaning |
|---|---|
| GST | Goods and Services Tax (India). |
| ITC | Input Tax Credit: GST paid on purchases that a business can set off against its own GST liability. |
| GSTR-2B | Auto-generated monthly statement on the GST portal listing the invoices suppliers have reported for the buyer. |
| IMS | Invoice Management System on the GST portal. The buyer must Accept, Reject or keep each supplier invoice Pending. |
| Purchase Register | The buyer's own record of purchase invoices, exported from accounting software (Tally/SAP). |
| GSTIN | GST identification number of a business. |

Key rule: ITC can only be claimed for purchase invoices that the supplier
has reported and that appear in the buyer's GSTR-2B.

## 3. User persona: Priya
- Accounts executive at a small/mid-sized business.
- Every month she must make sure the business claims the right ITC in its
  GST return.
- Knows accounting basics but is **not a GST expert**.
- Usually works alone or in a small team.

## 4. Current process (as-is)
Every month Priya has to:
1. Export the Purchase Register from Tally/SAP and download GSTR-2B/IMS
   data from the GST portal.
2. Match the two lists invoice by invoice in Excel (VLOOKUPs, filters,
   manual checks).
3. Work out why each unmatched invoice does not match.
4. Decide for each invoice: claim the ITC now, hold it, or reject it.
5. Chase suppliers by phone, email or WhatsApp to fix their filings.

## 5. Pain points (why this is hard)
- **Data does not line up.** The same invoice appears as `INV/001/24-25`
  in the books and `1` or `INV-0001` on the portal. Exact-match formulas
  fail, so many rows that are really fine get flagged.
- **Too many rows, too little signal.** Hundreds or thousands of invoices
  a month, most of them fine, yet all must be scanned to find the few real
  problems.
- **Mismatches are hard to interpret.** Each type needs a different
  action, and non-expert staff often do not know which.
- **Decisions carry money risk.**
  - Claiming ITC not in GSTR-2B -> reversal, interest and notices.
  - Not claiming valid ITC -> blocked working capital.
  - Wrongly rejecting an invoice on IMS -> disputes with suppliers.
- **Supplier follow-up is slow and manual.** Each reminder is written by
  hand (invoice no., date, amount, exact fix needed) and tracked until the
  supplier amends or files.
- **No clear picture.** Until reconciliation is done, nobody knows how
  much ITC is safe to claim and how much is at risk.

### Mismatch types named in the problem
- Invoice number format difference
- Missing on portal (in books, not in GSTR-2B)
- Missing in books (in GSTR-2B, not in books)
- GSTIN mismatch
- Amount or tax difference
- Rounding difference

## 6. Impact
- Reconciliation takes **several days** of manual work each month, close
  to the filing deadline.
- ITC is **lost or delayed** because supplier issues are found too late or
  never followed up.
- **Compliance risk**: wrong claims, reversals, interest and notices.
- **Key-person dependency**: the work relies on one person's Excel skills
  and GST knowledge, so it is hard to hand over or scale.

## 7. Gap in existing tools
Matching tools exist but mostly output a long mismatch report. They tell
the user **WHAT** does not match, not **WHY** or **WHAT TO DO** next.
Interpreting the mismatch, deciding the action and chasing the supplier
remain manual, and these are the slowest parts of the job.

## 8. Problem to solve (How might we)
How might we help a non-expert accounts executive reconcile a month's
purchases against GSTR-2B/IMS **in under an hour**, by:
- automatically matching invoices despite formatting differences,
- explaining each mismatch in plain language,
- suggesting the right action (Accept / Reject / Pending) for each
  invoice, while keeping the final decision with her, and
- making supplier follow-up a one-click task,

so that the business claims all eligible ITC on time and avoids wrong
claims?

## 9. Constraints (non-negotiable)
- The **human always makes the final decision**; the system must never
  auto-file or auto-reject.
- Suggestions must **follow GST rules** and be **easy to audit**.
- Must work with **data the business already has**: Purchase Register
  export and GSTR-2B/IMS JSON from the portal.

## 10. Inputs
| Input | Source |
|---|---|
| Purchase Register | Export from Tally/SAP |
| GSTR-2B / IMS data | GST portal (JSON) |

## 11. Desired outcomes
- Reconciliation time: several days -> under 1 hour.
- All eligible ITC claimed on time.
- Wrong claims (and resulting reversals, interest, notices) avoided.
- Supplier follow-up reduced to one click.
- Live view of ITC safe to claim vs ITC at risk.
