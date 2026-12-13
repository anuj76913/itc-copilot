# Demo script (5 minutes)

For recording the launch demo video and for live pilot demos. Uses only the synthetic
golden datasets in `samples/golden/`. Run the app locally (see the README), with AI on if
a Groq key is available.

| Time | Screen | Say / do |
|---|---|---|
| 0:00-0:30 | Import page | "Every month Priya matches 500 purchase invoices with GSTR-2B by hand. It takes days." Choose November 2026 and the buyer GSTIN from `samples/golden/01-core-matching`. |
| 0:30-1:00 | Import | Drop `purchase_register.csv` and `gstr2b.json`. Show the import report. |
| 1:00-1:45 | Reconciliation | *Run matching*. Point at the colours and the IMS banner: "Nothing is sent to the portal." Click *Accept all matched*, then *Undo* and accept again. |
| 1:45-2:45 | Row drawer | Open a Red *Amounts differ* row: side-by-side view, the explanation, the suggested action from the rules. Keep it pending. Show a hint (*possible invoice-number typo*) and confirm it. |
| 2:45-3:30 | Reminder | *Remind supplier* -> WhatsApp tab -> *Open in WhatsApp* (stop at the contact picker). Show the email tab and the invoice list download. |
| 3:30-4:15 | Lock + next month | *Lock month*: the preview shows what is carried forward. Start October/November from `samples/golden/03-two-month-carry-forward` to show a late-filed invoice found next month (*Carried forward*). |
| 4:15-4:45 | Export | *Export to Excel*: the "Action to take on IMS" column. |
| 4:45-5:00 | Close | "The system matches, the AI explains, you decide." |

Checklist before recording: fresh database, AI status not paused, browser zoom 100%,
notifications off, no real customer data anywhere on screen.
