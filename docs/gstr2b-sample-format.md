# Sample GSTR-2B / IMS JSON format (MVP)

Status: Draft v1 (Phase 0). **Must be checked against real portal downloads before the
pilot (decision D3).** The parser sits behind a `PortalParser` interface (arch 6.1), so
differences only change that one class.

The MVP reads files shaped like the GSTR-2B JSON. Field names follow the portal's short
names as we understand them; anything marked *assumed* still needs to be confirmed.

## Top level

```json
{
  "data": {
    "gstin": "27ZZZCB0001B1Z…",
    "rtnprd": "112026",
    "version": "sample-1.0",
    "gendt": "14-12-2026",
    "docdata": { "b2b": [], "b2ba": [], "cdnr": [], "impg": [] }
  }
}
```

| Field | Meaning | Checked against the run (arch 6.1) |
|---|---|---|
| `gstin` | Buyer GSTIN | Must equal the run's buyer GSTIN (IMP-18) |
| `rtnprd` | Return period `MMYYYY` | Must equal the run period (IMP-17) |
| `gendt` | Date the statement was generated, `DD-MM-YYYY` | Shown only |
| `docdata` | Sections, see below | |

## Sections

| Section | Contents | MVP handling |
|---|---|---|
| `b2b` | Invoices from registered suppliers | Reconciled |
| `b2ba` | Amended invoices | Reconciled; replaces the original (pass 0b) |
| `cdnr` | Credit and debit notes | Reconciled |
| `cdnra` | Amended credit/debit notes | Reconciled (no sample yet) |
| `impg` | Import of goods (bill of entry) | `NOT_APPLICABLE`, "not reconciled in this version" (DOC-09) |
| `isd` | Input Service Distributor credit | `NOT_APPLICABLE` (DOC-10) |

### `b2b`, `b2ba`: grouped by supplier

```json
{
  "ctin": "supplier GSTIN",
  "trdnm": "supplier trade name",
  "supfildt": "11-12-2026",
  "supprd": "112026",
  "inv": [
    {
      "oinum": "IH-60",          // b2ba only: original invoice number
      "oidt": "20-10-2026",      // b2ba only: original invoice date
      "inum": "IH-60",
      "dt": "20-10-2026",
      "typ": "R",
      "val": 14160.0,
      "pos": "27",
      "rev": "N",
      "itcavl": "Y",
      "rsn": "",
      "items": [
        { "num": 1, "rt": 18, "txval": 12000.0, "igst": 0.0, "cgst": 1080.0, "sgst": 1080.0, "cess": 0.0 }
      ]
    }
  ]
}
```

### `cdnr`: grouped by supplier, list name `nt`

Same as `b2b`, but the number field is `ntnum` and `typ` is `C` (credit note) or `D`
(debit note). **Amounts are positive**; the parser stores credit notes as negative values
in the canonical shape (arch 6.1).

### `impg`

```json
{ "refdt": "14-11-2026", "portcode": "INNSA1", "boenum": "BOE-778899", "boedt": "14-11-2026",
  "isamd": "N", "txval": 300000.0, "igst": 54000.0, "cess": 0.0 }
```

## Field rules used by the parser

| Field | Rule |
|---|---|
| Dates (`dt`, `oidt`, …) | `DD-MM-YYYY` |
| Amounts | JSON numbers; converted to exact decimals, rounded to 2 places |
| Invoice tax | Sum of `items` (item-level tax rolled up to invoice level) |
| `rev` | `Y` = reverse charge -> `RCM` (DOC-07) |
| `itcavl` | `N` = ITC not available -> `ITC_NOT_AVAILABLE` (DOC-08) |
| `rsn` | Reason when ITC is not available. *Assumed*: free text / code; the sample uses `POS`. Real codes to be confirmed (D3) |
| `pos` | Place of supply state code. Kept for the explanation of `TAX_HEAD_MISMATCH` |

## Canonical references

Golden datasets point at portal records with a JSON path under `docdata`, for example
`gstr2b.json#b2b/0/inv/1` or `gstr2b.json#cdnr/2/nt/0` (see `samples/README.md`). The
parser stores the same path in `source_row_ref`.

## Open questions for D3

1. Exact field names and nesting in the real GSTR-2B JSON (for example whether tax values
   sit in `items` or directly on the invoice).
2. Real values of `rsn` and how ITC-unavailable records are presented.
3. How the IMS download differs from GSTR-2B (action status fields, record types).
4. Whether `cdnra` and `b2ba` carry both original and amended values in one record.
