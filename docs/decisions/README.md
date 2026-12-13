# Decisions (D1-D10)

Each decision from [architecture.md section 16](../architecture.md#16-risks-and-open-decisions)
gets one file here. A ruling is final only when **Status** is `Decided` and the owner has
signed it. Until then, the build uses the **Proposal** and the golden datasets are marked
`DRAFT`.

| # | Decision | Owner | Needed by | Status | File |
|---|---|---|---|---|---|
| D1 | Small vs big amount difference; fixed vs size-based tolerance | Product + CA | End of Phase 2 | Open | - |
| D2 | "Safe to claim" / "at risk" definitions and value rule | Product + CA | Mid Phase 3 | Open | - |
| D3 | Real GSTR-2B / IMS JSON schema vs sample | Backend | Phase 7 | Open | [../gstr2b-sample-format.md](../gstr2b-sample-format.md) |
| D4 | Final Groq model and reasoning effort | AI engineer | Phase 7 | **Proposed** (measured) | [D4](D4-groq-model-and-effort.md) |
| D5 | Credit notes, portal duplicates, RCM, ITC-not-available rules | CA | Draft Phase 0, sign-off Phase 2 | **Draft for CA session** | [D5](D5-credit-notes-duplicates-rcm-itc.md) |
| D6 | IMS allowed actions per record type; banner wording | CA + Product | Draft Phase 0, final Phase 3 | **Draft for CA session** | [D6](D6-ims-actions-and-banner.md) |
| D7 | Tax head mismatch handling | CA | Phase 2 | **Draft for CA session** | [D7](D7-tax-head-mismatch.md) |
| D8 | Quarterly supplier detection and reminder policy | CA + Product | Phase 5 / 6 | **Draft for CA session** | [D8](D8-quarterly-suppliers.md) |
| D9 | ITC claim deadline rule | CA | Phase 6 | **Draft for CA session** | [D9](D9-itc-claim-deadline.md) |
| D10 | File size / row limits | Tech lead | Phase 1 default, review Phase 7 | Default set (25 MB / 50,000 rows) | - |
| D11 | Reading Tally vouchers (voucher types, ledgers) | CA + Product | Phase 8 pilot | **Draft for CA session** | [D11](D11-tally-voucher-mapping.md) |

## How to run the CA working session (Phase 0)

1. Share D5-D9 and [samples/README.md](../../samples/README.md) with the CA a day ahead.
2. In the session, go through each **Question for the CA**; write the answer under
   **Ruling** in the file, in the CA's words.
3. Walk through dataset `01-core-matching/expected.json` case by case; note any case whose
   expected type or action changes.
4. After the session: update the guardrail table in the architecture, the generator, and
   regenerate the golden datasets. Set `Status: Decided` and fill **Signed off by**.

Use [TEMPLATE.md](TEMPLATE.md) for new decisions.
