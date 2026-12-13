# Samples

## Try it

To try ITC Copilot, use the two files at the top of this folder: one Purchase Register and one
GSTR-2B with every kind of match and mismatch the app handles.

| File | Upload it in | Month | Your GSTIN |
|---|---|---|---|
| [`purchase_register.csv`](purchase_register.csv) | Purchase Register | November 2026 | `27ZZZCB0001B1Z1` |
| [`gstr2b.json`](gstr2b.json) | GSTR-2B / IMS | | |

They are a copy of golden dataset 01 (below), written by the same script.

## Golden datasets (for the automated tests)

Synthetic sample files with **expected results**, used by golden-file tests in every phase
(implementation plan, Phase 0). They cover every item of
[edge-case.md section 16](../docs/edge-case.md#16-golden-file-coverage-checklist).

> **Review status: DRAFT, pending CA review.** The expected results follow
> [architecture.md](../docs/architecture.md) v2 and the draft decisions in
> [docs/decisions](../docs/decisions/). After the CA advisor signs them off, change
> `review_status` to `REVIEWED <date> <name>` in each `expected.json`. If the CA changes a
> rule, update the generator and regenerate.

## Do not edit these files by hand

Everything here is produced by one script, so data and expectations cannot drift apart:

```bash
cd backend
uv run python -m scripts.generate_golden_samples
```

A test (`tests/golden/test_golden_samples.py`) regenerates the files and fails if the
committed copies differ. To change a case, edit
[`backend/scripts/generate_golden_samples.py`](../backend/scripts/generate_golden_samples.py)
and regenerate.

## Synthetic data only

Every PAN starts with `ZZZ` (for example `27ZZZCA0001A1Z4`), so no real business is used
(SEC-07). GSTIN check characters are valid, except one deliberate invalid GSTIN in
dataset 02 (VAL-01). Tests enforce both rules. Never add real customer data here.

## Datasets

| Folder | Period | What it tests |
|---|---|---|
| [`01-core-matching`](golden/01-core-matching) | Nov 2026 | Every matching and classification case on clean files: exact, format-only, FY collision, Rs 10 and threshold boundaries, tax rate and tax head differences, missing either side, GSTIN mismatch, typo hints, duplicates, split and ambiguous bookings, credit/debit notes, amendment, RCM, ITC not available, unregistered and zero-tax rows, IMPG, date difference, prompt-injection and formula text. |
| [`02-messy-formats`](golden/02-messy-formats) | Nov 2026 | Import of real-world exports: Tally-style XLSX (title rows, merged cells, second sheet, Indian number text, `Rs`/`₹`, negatives in brackets and `Cr`, mixed dates, Excel serial date, invisible characters, Excel error cell, total row) and SAP-style CSV (Windows-1252, `;`, `DD.MM.YYYY`, trailing minus, other buyer GSTIN). A month holds one Purchase Register and one GSTR-2B, so each export comes with its own GSTR-2B: `purchase_register_tally.xlsx` + `gstr2b_tally.json`, `purchase_register_sap.csv` + `gstr2b_sap.json`. |
| [`03-two-month-carry-forward`](golden/03-two-month-carry-forward) | Oct + Nov 2026 | October open items carried forward; a late-filed invoice and an amended (B2BA) invoice match in November. |

## File formats

- **Clean Purchase Register CSV** (datasets 01 and 03): UTF-8, comma, header row:
  `Supplier GSTIN, Supplier Name, Invoice No, Invoice Date (DD-MM-YYYY), Doc Type
  (Invoice | Credit Note | Debit Note), Taxable Value, IGST, CGST, SGST, Cess, Invoice Value`.
  Credit notes have negative amounts.
- **GSTR-2B JSON**: see [docs/gstr2b-sample-format.md](../docs/gstr2b-sample-format.md).

## References

Every expected result points at source rows with `<file>#<locator>`:

| File type | Locator | Example |
|---|---|---|
| CSV | `line:<n>`, physical line, header = line 1 | `purchase_register.csv#line:5` |
| XLSX | `<sheet>!<row>` | `purchase_register_tally.xlsx#Purchase Register!8` |
| JSON | path under `data.docdata` | `gstr2b.json#b2b/1/inv/0`, `gstr2b.json#impg/0` |

## `expected.json`

| Key | Meaning |
|---|---|
| `review_status` | `DRAFT - pending CA review` or `REVIEWED <date> <name>` |
| `rule_table_version` | Version of the guardrail table the expectations assume |
| `edge_cases_covered` | Edge-case IDs this dataset covers |
| `expected_rows[]` | One per match result: `case`, `description`, `edge_cases`, `status` (`GREEN`/`AMBER`/`RED`/`GREY`), `type`, `issues`, `info`, `rule_action`, `books[]`, `portal[]`, `candidates[]` (for `AMBIGUOUS` rows with several possible portal records), `period` (multi-month only) |
| `expected_hints[]` | Hint-pass results (`GSTIN_TYPO`, `NUMBER_TYPO`) linking a books row and a portal record |
| `expected_import` | Dataset 02: sheet, header row, skipped / invalid / left-out rows with reason codes, and the canonical invoices each valid row must become |
| `decisions_before_lock`, `expected_open_items_after_lock` | Dataset 03: decisions taken in October and the open items carried to November |

### Amount thresholds assumed (decision D1 defaults)

- Difference <= Rs 10.00 on taxable value and on total tax: no mismatch.
- Above that, **small** if the difference is <= Rs 1,000 **and** <= 1% of the books
  taxable value, on both taxable value and tax; otherwise **big**.

### Reason codes used in `expected_import`

`TITLE_ROW`, `BLANK_ROW`, `TOTAL_ROW` (skipped); `GSTIN_INVALID`, `INVOICE_NO_MISSING`,
`EXCEL_ERROR_CELL` (invalid); `OTHER_BUYER_GSTIN` (left out). Phase 1 should use the same
codes, or update the generator.

`01-core-matching/purchase_register_tally.xml` is the same Purchase Register as a Tally voucher
export (with a sales voucher and a cancelled purchase that must be skipped); importing it gives
exactly the same reconciliation as the CSV (Phase 8, `tests/unit/test_tally.py`).
