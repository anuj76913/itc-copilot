# ITC Copilot: user guide

For accounts staff who reconcile a month's purchases with the GST portal. You do not need
to know GST law in detail: the app matches the invoices, explains each problem in plain
English and suggests what to do. **You make every decision.**

---

## Before you start

You need two files for the month:

1. **Your Purchase Register** from your accounting software (Tally, SAP, Excel or CSV).
2. **GSTR-2B** (or IMS) for the same month, downloaded from the GST portal as JSON.

> **Important.** Decisions you take in ITC Copilot are **not sent to the GST portal**. Take
> the same actions on IMS yourself. Records you do not act on in IMS are treated as
> accepted. The export gives you the action to take on IMS for every invoice.

---

## 1. Import

1. Choose the month and your GSTIN, then drop the two files into their boxes.
2. If the app cannot tell which column is which, it asks you to confirm the columns once.
   Tick *Remember this mapping for files with the same columns* so next month is automatic.
3. Read the import report: rows that could not be read (with the reason), totals rows that
   were skipped, and dates that could be read two ways.

**Automatic import.** If your admin has set up the ITC Copilot agent (Settings > Automatic
import), your Tally or SAP exports arrive by themselves: open the month and check the import
report. Tally XML exports work too; the report shows which ledgers were read as tax.

A wrong file in a box (for example the GSTR-2B in the Purchase Register box) is caught and
explained. A month holds **one Purchase Register and one GSTR-2B**: uploading another file
(or using *Replace with corrected file*) replaces the current one, in any format, and your
decisions are kept for invoices that did not change.

## 2. Match and read the colours

Click **Run matching**. Every invoice gets a colour and a label:

| Colour | Meaning | What to do |
|---|---|---|
| **Green: Matched** | Same invoice, same amounts, in your books and on the portal. | Accept them all at once with *Accept all matched*. |
| **Amber** | Probably fine but needs a look: different invoice-number format, booked in parts, a small difference, reverse charge. | Read the explanation; usually accept. |
| **Red** | A real problem: amounts differ a lot, the invoice is missing on one side, wrong GSTIN, wrong tax type, duplicate, or the portal says ITC is not available. | Decide; often keep it pending and remind the supplier. |
| **Grey: Not applicable** | No ITC to claim here (no supplier GSTIN, zero tax, imports, ISD). | Nothing. |

If a very large share of invoices did not match, the app warns you first: you may have
uploaded the wrong month or GSTIN.

**Hints.** When two unmatched invoices look like the same one with a typo (in the GSTIN or
the invoice number), the app shows a hint but never pairs them itself. Click *Yes, match
them* or *No, they are different*.

## 3. Decide

Each Amber or Red row shows:

- an explanation in plain English (written by AI when switched on, otherwise by fixed rules);
- the **suggested action**, which always comes from fixed rules;
- only the actions that are allowed for that kind of problem.

The actions:

| Action | Meaning |
|---|---|
| **Accept** | Claim the ITC. Take *Accept* on IMS. |
| **Keep pending** | Wait for the supplier to correct it. Take *Pending* on IMS. |
| **Reject** | Do not claim; the supplier's record is wrong. Take *Reject* on IMS. |
| **Don't claim this month** | The invoice is in your books but not yet on the portal. |

If you choose something other than the suggestion, add a short note. Keyboard: **J/K** move,
**A** accept, **P** pending, **R** reject, **D** don't claim this month.

*Undo* reverses the last bulk action. Open a row (*Details*) to see both sides side by side,
pair or unpair invoices by hand, retry the AI explanation or mark it *Not helpful*.

## 4. Remind suppliers

On rows where the supplier must act, click **Remind supplier** (one invoice) or **Remind
about all open issues from this supplier**. You get a WhatsApp message and an email, ready
to edit. *Copy*, *Open in WhatsApp* or *Open in email* (you pick the contact there). Long
lists come with a spreadsheet to attach. When every issue in a reminder is resolved, it is
marked *No longer needed* by itself.

Suppliers who file **quarterly** report invoices only at the end of each quarter (June,
September, December, March). The app notes this and does not remind them in other months
unless you choose *Remind anyway*.

## 5. Lock the month

When you are done, click **Lock month**. The app shows any rows still undecided and the
invoices that will be **carried forward**: books entries still waiting for the supplier.
Next month, carried invoices are checked against the new GSTR-2B and marked *Carried
forward* when they appear. Invoices of an earlier month that turn up later are marked
*Booked in an earlier month*.

A locked month is read-only. Only an admin can unlock it, and must say why; changes made
after unlocking are marked in the history.

**Claim deadline.** Invoices from a previous financial year that are still open near the
yearly deadline for claiming ITC are marked *Claim deadline near*. Decide them first.

## 6. Export

**Export to Excel** gives every invoice with its issue, explanation, your decision, who
decided and when, and **the action to take on IMS**. Use it to update IMS and to keep a
record.

---

## What the app does not check

- **Blocked credits** (Section 17(5)), such as food or motor vehicles.
- **Cancelled supplier GSTINs.**
- The **180-day rule** for paying suppliers.
- **Import of goods (IMPG) and ISD** credits are listed but not reconciled.

Check these the way you do today.

## About AI

When AI is switched on, the facts of each row that needs review (supplier name and GSTIN,
invoice numbers, dates, amounts, the portal's flags) are sent to a third-party AI provider
to write the explanation and reminder drafts. The AI never decides: the suggested action
comes from fixed rules, and every number in its text is checked against your data. If the
AI is busy or unavailable, rule-based explanations are shown and you can carry on.

## Getting help

- **A file will not import:** read the message; it says what is wrong and where. Keep the
  file and contact support.
- **A month must be changed after locking:** ask your admin to unlock it.
- **An explanation is wrong or unclear:** mark it *Not helpful* and add a comment. These are
  reviewed every week.
