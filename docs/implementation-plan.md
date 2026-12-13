# Implementation plan: ITC Copilot (GST reconciliation)

Status: Draft v2, updated with the gaps found in [edge-case.md](edge-case.md)
Based on: [architecture.md](architecture.md) (design, v2),
[context.md](context.md) (problem, persona, constraints) and
[edge-case.md](edge-case.md) (corner scenarios).
"Arch 6.3" points to [architecture.md](architecture.md); IDs such as
`NRM-02` point to [edge-case.md](edge-case.md).

---

## 1. Goal of the plan

Ship an MVP that lets a non-expert accounts executive (Priya) reconcile a
month's purchases against GSTR-2B/IMS **in under an hour**: the system
matches, the AI (Groq) explains and suggests, and the human decides.

Each phase ends with something that **runs and can be demoed**:

| After phase | What a user can do |
|---|---|
| 2 | Upload both files (messy real-world formats included) and see every invoice classified Green / Amber / Red / Grey. |
| 3 | Review, accept all green in one click, resolve hints and ambiguous rows, decide amber/red, see live ITC summary. *(Useful without AI.)* |
| 4 | See a plain-English explanation and suggested action on every amber/red row. |
| 5 | Draft a supplier WhatsApp/email reminder in one click. |
| 6 | Lock a month, carry open items into the next month, export with IMS actions, with full audit. |
| 7 | Use it for two real consecutive months in a pilot. |

---

## 2. Assumptions

| Item | Assumption |
|---|---|
| Team | 1 backend engineer, 1 frontend engineer, 1 full-stack / AI engineer; part-time product owner / designer; a **GST practitioner (CA) advisor** a few hours a week. |
| Duration | ~13 weeks to a pilot-ready MVP (phases 0-7). One week more than v1, for the edge-case work (cross-period handling, extra mismatch types, import hardening). |
| Stack | As in arch 4: React + TypeScript, Python 3.12 + FastAPI, PostgreSQL (SQLite locally), `groq` Python SDK. |
| Data | MVP uses **sample** GSTR-2B/IMS JSON (B2B, B2BA, CDNR, CDNRA) and sample Purchase Registers. |
| LLM | Groq: `openai/gpt-oss-120b` primary, `openai/gpt-oss-20b` secondary (arch 8.3). |
| Pilot | 2-3 friendly businesses (or a CA firm) with **two consecutive months** of real data, used with their consent. |

---

## 3. Phase overview

| Phase | Name | Weeks | Main output | Arch sections |
|---|---|---|---|---|
| 0 | Foundations and CA rulings | 1 | Repo, CI, skeleton, golden datasets, first CA decisions | 4, 13, 14, 16 |
| 1 | Import and canonical data | 2-3 | Hardened parsers, mapping options, validation, file checks | 6.1, 7 |
| 2 | Matching engine and classification | 3-5 | Normaliser v2, passes 0-7, full classification and guardrail tables | 6.2-6.5 |
| 3 | Review workflow (no AI) | 5-7 | Grid, allowed actions, decisions, corrections, live summary | 6.7, 6.8, 9, 10 |
| 4 | AI suggestions (Groq) | 6-8 | Explanations + actions with guardrails, number check, injection defence | 8 |
| 5 | Supplier reminders | 8-9 | One-click drafts, long-list handling, supplier checks | 6.9, 8.9 |
| 6 | Cross-period, audit, export, hardening | 9-11 | Carry-forward, versions, lock/unlock, IMS export, security | 6.10, 6.11, 11 |
| 7 | Evaluation, pilot and launch readiness | 11-13 | Eval, two-month pilot, metrics dashboard | 8.8, 12 |
| 8+ | Post-MVP | after 13 | Integrations and automation | 15 |

Phases 3 and 4 overlap: the AI backend starts while the review UI is
built, because both depend only on Phase 2 output.

```mermaid
gantt
    title ITC Copilot MVP (week numbers)
    dateFormat  X
    axisFormat  W%s
    section Build
    P0 Foundations + CA rulings      :p0, 1, 2
    P1 Import                        :p1, 2, 4
    P2 Matching engine               :p2, 3, 6
    P3 Review workflow               :p3, 5, 8
    P4 AI suggestions (Groq)         :p4, 6, 9
    P5 Supplier reminders            :p5, 8, 10
    P6 Cross-period, audit, harden   :p6, 9, 12
    section Validate
    P7 Eval + two-month pilot        :p7, 11, 14
```

---

## 4. Phases in detail

### Phase 0: Foundations and CA rulings (week 1)

**Goal:** everyone can run the app locally, CI checks every change, and
the GST rules the build depends on are decided early.

Tasks
- [x] Repository with the layout in section 6 (repository root is the
      project folder; no extra `itc-copilot/` level).
- [x] Backend skeleton: FastAPI, health endpoint, settings from
      environment, structured logging **without raw invoice data**
      (SEC-05).
- [x] Frontend skeleton: React + TypeScript, routing, API client, layout.
- [x] Database: PostgreSQL in Docker Compose (SQLite option); migrations
      (Alembic, baseline revision `0001`).
- [x] CI: lint, type checks, unit tests, builds, **secret scanning**
      (SEC-06). *Runs once the repository is pushed to GitHub.*
- [x] `.env.example` only; `GROQ_API_KEY` never committed.
- [ ] Secrets manager chosen (with the hosting decision).
- [x] **Golden datasets** covering every item in
      [edge-case.md section 16](edge-case.md#16-golden-file-coverage-checklist),
      including a **two-month** set for carry-forward, each with an
      expected-results file. Synthetic data only (SEC-07). Generated by
      `backend/scripts/generate_golden_samples.py`; see
      [samples/README.md](../samples/README.md).
- [ ] CA advisor review of the golden datasets (currently `DRAFT`).
- [x] Sample GSTR-2B JSON shape documented for B2B, B2BA, CDNR, CDNRA,
      with reverse-charge and ITC-availability flags
      ([gstr2b-sample-format.md](gstr2b-sample-format.md)).
- [x] Draft proposals and questions prepared for D5-D9 in
      [docs/decisions/](decisions/README.md).
- [ ] **CA working session** to draft rulings for D5 (credit notes,
      duplicates, RCM, ITC not available), D6 (IMS allowed actions,
      deemed-acceptance wording), D7 (tax head mismatch), D8 (quarterly
      suppliers), D9 (claim deadline). Record them in `docs/decisions/`.

Exit criteria
- [ ] `docker compose up` starts frontend, backend and database.
      *(Compose file validated; not yet run on a machine with Docker
      running. Local run without Docker verified.)*
- [ ] CI runs on every pull request. *(Workflow written; needs a GitHub
      remote.)*
- [ ] Golden datasets and expected results reviewed by the CA advisor.
- [ ] Draft rulings recorded for D5-D9 (final sign-off can follow in Phase 2).

---

### Phase 1: Import and canonical data (weeks 2-3)

**Goal:** real-world files load into the canonical invoice shape
(arch 6.1) with clear feedback, and nothing unsafe gets in.

Backend: file checks
- [x] Allowed types (`.csv`, `.xlsx`, `.xls`, `.json`); reject
      password-protected files; never run macros (IMP-07).
- [x] Size and row limits from config (25 MB / 50,000 rows) (IMP-14).
- [x] Safe parsing: XML entities off, zip-bomb guard, cell-length cap,
      timeout (IMP-27, SEC-01).
- [x] Wrong-slot detection by content (IMP-02); empty file message
      (IMP-01).
- [x] SHA-256 duplicate check per run (IMP-15); file replacement endpoint
      `PUT /files/{fileId}` (IMP-16).
- [x] Store files under generated IDs (SEC-03).

Backend: Purchase Register
- [x] Sheet picker (IMP-05); header detection (IMP-03); merged cells,
      blank and hidden rows (IMP-06); Excel errors and formulas (IMP-12).
- [x] Total / subtotal row detection, listed in the import report
      (IMP-04).
- [x] CSV encoding and delimiter detection with preview (IMP-08).
- [x] Mapping options: total-tax only (IMP-21), rate only (IMP-22),
      combined CGST+SGST (IMP-23), buyer GSTIN filter (IMP-24), line-level
      grouping (IMP-26). Saved as templates per organisation.

Backend: value parsing (shared)
- [x] Text cleanup: non-breaking / zero-width spaces, leading
      apostrophes, control characters (IMP-13).
- [x] Indian amounts with `Rs`/`₹`/`INR` and grouping commas (IMP-09);
      negatives `-500`, `(500)`, `500-`, `500 Cr` (IMP-10).
- [x] Day-first dates, Excel serials, ambiguous dates reported (IMP-11);
      dates stored without time zone (PER-10).

Backend: GSTR-2B / IMS JSON
- [x] `PortalParser` interface; B2B, B2BA, CDNR, CDNRA parsed; IMPG/ISD
      recorded as "not reconciled" (IMP-20, DOC-09, DOC-10).
- [x] Keep reverse-charge flag, ITC availability + reason, amendment
      original number/date (DOC-05, DOC-07, DOC-08).
- [x] Period and buyer-GSTIN checks against the run (IMP-17, IMP-18);
      no partial import on bad JSON (IMP-19).

Backend: validation and model
- [x] Data model and migrations for `organisation`, `user`,
      `supplier_profile`, `recon_run` (with version), `source_file`,
      `invoice` (all canonical fields, including `financial_year`)
      (arch 7).
- [x] Row validation table from arch 6.1 (VAL-01 to VAL-13): invalid vs
      warning; missing supplier GSTIN -> `NOT_APPLICABLE`, not an error.
- [x] Endpoints: `POST /runs` (future periods blocked, PER-09),
      `POST /files`, `PUT /files/{fileId}`, `GET /import-report`,
      `PUT /column-mapping`.

Frontend
- [x] Import screen: period picker, buyer GSTIN, drop zones with
      wrong-slot message, sheet picker, mapping confirmation with
      preview and options.
- [x] Import report: invalid rows with reason, warnings, skipped total
      rows, rows left out (other buyer GSTIN), ambiguous dates.

Tests
- [x] Unit tests for every parsing and validation rule (IMP-*, VAL-*).
- [x] Malicious-file tests (zip bomb, XML entities, oversized cells,
      path-like names).
- [x] All golden datasets import with the expected counts.

Exit criteria
- [x] Golden datasets and a Tally-style and SAP-style export import
      correctly (`tests/golden/test_golden_import.py`).
- [x] Every import-time IMP and VAL case in [edge-case.md](edge-case.md)
      has a passing test. VAL-14 to VAL-16 are matching rules (Phase 2).

Status notes
- Requests run as a default organisation and user until authentication
  (Phase 6); queries are already scoped by organisation.
- `supplier_profile` table exists; it is filled from Phase 5.
- Decisions kept across a file replacement (IMP-16) need decisions, so
  they arrive in Phase 3; the replacement itself works now.
- Encrypted `.xls` files are detected via the reader's error message; not
  covered by a test because no encrypted sample could be generated.
- Ambiguous dates are reported as `AMBIGUOUS_DATE` warnings only when the
  day/month order changes whether the invoice falls in the run's month.

---

### Phase 2: Matching engine and classification (weeks 3-5)

**Goal:** every invoice gets a status, issues and a rule-based action,
exactly as the golden files expect.

Backend: normaliser (arch 6.2)
- [x] Cleanup, upper-case, trim.
- [x] FY stripping only for FY patterns with a separator at start/end;
      standalone years kept (NRM-07).
- [x] Known prefixes only, plus user-confirmed per-supplier prefixes
      (NRM-04, NRM-10).
- [x] Leading zeros only from a leading numeric part (NRM-08); all zeros
      -> `0` (NRM-06); empty -> no key, row invalid (NRM-05); suffixes
      kept (NRM-11); look-alikes untouched (NRM-09).
- [x] **Financial year (from invoice date) in every match key**
      (NRM-02, PER-04).

Backend: matching passes (arch 6.3)
- [x] Pass 0a scope filter -> `NOT_APPLICABLE` (DOC-09 to DOC-11,
      AMT-10).
- [x] Pass 0b amendments replace originals (DOC-05; earlier-run lookup
      comes in Phase 6).
- [x] Pass 0c duplicates on each side (VAL-15, VAL-16).
- [x] Passes 1-3: exact, normalised, cross-GSTIN (same PAN).
- [x] Pass 4 split booking (sum within tolerance) (MAT-02).
- [x] Pass 5 placeholder for earlier periods (filled in Phase 6).
- [x] Pass 6 leftovers, with credit-note variants (DOC-02, DOC-03).
- [x] Pass 7 hint pass: GSTIN typo, number typo, look-alikes, doc-type
      mismatch; never auto-paired (MAT-05, MAT-06, MAT-12).
- [x] `AMBIGUOUS` for multiple candidates (MAT-01); `DATE_DIFF` info
      issue (MAT-07).
- [x] Sanity warning when the unmatched share exceeds the setting
      (default 40%) (MAT-13).
- [x] Background job with progress for large runs (PRF-01).

Backend: classifier and guardrails (arch 6.4, 6.5)
- [x] Rs 10 tolerance; small/big threshold from settings (D1).
- [x] Per-head comparison; `TAX_HEAD_MISMATCH` (AMT-04); cess (AMT-11).
- [x] Implied tax rate, percentage differences, portal lower/higher
      stored as facts (AMT-03, AMT-08, AMT-09).
- [x] `ITC_NOT_AVAILABLE` and `RCM` from portal flags (DOC-07, DOC-08).
- [x] Full classification table (17 types + Grey) and info issues.
- [x] Guardrail table v2 with **suggested** and **allowed** actions, and
      the IMS record-type limits table (IMS-02). Versioned.
- [x] Tables `match_result`, `match_result_invoice`, `match_issue`,
      `match_hint`; `POST /match`, `POST /continue`, `GET /rows`,
      `GET /rows/{rowId}`.

Frontend
- [x] Read-only grid: status chip (colour + text), Grey tab, issues and
      info badges, rule action; filters by status, type, supplier.
- [x] Sanity warning dialog.

Tests
- [x] Unit tests for each normaliser rule (NRM-01 to NRM-11) and each
      pass.
- [x] Boundary tests: Rs 10.00 / 10.01; threshold edges (AMT-05 to
      AMT-07).
- [x] **Golden-file tests** for every dataset: exact statuses, types,
      hints.
- [x] Performance: 5,000 rows < 10 s; 50,000 rows < 2 min in background.

Decisions needed
- **D1** threshold and tolerance (show users AMT-05 to AMT-07 examples).
- **D5, D7** final CA sign-off on the new types and guardrail rows.

Exit criteria
- [x] 100% of golden-file expectations pass
      (`tests/golden/test_golden_matching.py`; the November carry-forward
      case passes since Phase 6).
- [ ] CA advisor signs off the classification and guardrail tables
      (D1, D5, D7 still draft; see [docs/decisions](decisions/README.md)).

Status notes
- Measured: 5,000 rows per side import + match in about 2 s through the
  API; the engine handles 50,000 rows per side in about 2 s.
- Background matching applies above 20,000 invoices (books + portal),
  `MATCH_BACKGROUND_THRESHOLD`.
- IMS record-type limits are in place but allow every action until D6.
- Re-importing or re-mapping a file clears the run's match results; Phase 3
  keeps decisions on rows whose facts did not change (`input_hash`).
- Pass 5 (earlier periods) is a hook that Phase 6 fills.
- A number with no usable characters (NRM-05) is refused at import as
  `INVOICE_NO_UNUSABLE`.

---

### Phase 3: Review workflow without AI (weeks 5-7)

**Goal:** Priya can finish a full review with rule-based suggestions and
template reasons. This is also the fallback whenever AI is unavailable.

Backend
- [x] Template explanations and reasons for **every** mismatch type and
      info issue (including quarterly-supplier and amended notes).
- [x] `ai_suggestion` filled with `source = TEMPLATE` for now.
- [x] **Decision service** (arch 6.7):
  - [x] Allowed actions from the guardrail table; 422 for others (DEC-04).
  - [x] Note required when going against the suggestion (DEC-03).
  - [x] Bulk accept only for `MATCHED`, all-or-nothing (DEC-02).
  - [x] Supplier-pattern accept for format-only rows with a full list
        (DEC-11).
  - [x] Optimistic locking with row versions; 409 on conflict (DEC-05).
  - [x] Undo of the last bulk action (DEC-06).
  - [x] Hint confirm / dismiss, resolve ambiguous, unpair, manual pair
        with note; re-classification and audit (MAT-09 to MAT-11).
  - [x] "Review again" when facts change on re-import (IMS-04, DEC-10).
- [x] **Summary service** (arch 6.8): credit notes negative, Grey rows
      excluded, each row counted once, no divide-by-zero, lower-of rule
      for safe-to-claim (SUM-01 to SUM-06).
- [x] `GET /summary`, `GET /events` (SSE with debounce; client reconnect
      reloads state) (PRF-04, PRF-05).

Frontend
- [x] Grid with decision column showing only allowed actions; disabled
      buttons explain why; note box when going against the suggestion.
- [x] "Accept all green" (disabled with reason when none, DEC-01),
      confirmation with count and ITC amount, **Undo**.
- [x] Row drawer: side-by-side (all invoices of a split booking),
      head-wise differences, hints with Confirm / Dismiss, Unpair, Manual
      pair.
- [x] "Review again" tab and badge.
- [x] **IMS banner**: decisions are not sent to the portal; records left
      without action on IMS are treated as accepted (IMS-01, wording per
      D6).
- [x] Save state per decision (saving / saved / not saved), auto-retry,
      conflict message (UX-02).
- [x] Summary panel incl. Awaiting supplier and Not applicable.
- [x] Keyboard shortcuts (A / R / P / D, J / K), off while typing (UX-06).
- [x] Layout for 13-inch screens (UX-03); Indian number format, negative
      credit notes, DD-MM-YYYY, IST (UX-04).

Tests
- [x] API: disallowed actions, missing note, mixed bulk accept, version
      conflict, undo, unpair / manual pair.
- [x] Summary formulas on golden datasets with scripted decisions
      (SUM-01 to SUM-07).
- [x] End-to-end: upload -> match -> accept green -> resolve hint ->
      decide amber/red.

Decisions needed
- **D2** summary definitions; **D6** IMS banner wording.

Exit criteria
- [ ] A tester reconciles a ~500-invoice golden dataset end to end in the
      UI. *(Automated end-to-end review of golden dataset 01 passes:
      `tests/golden/test_golden_review.py`; a human run-through is still
      to do.)*
- [ ] Usability check with 1-2 non-expert users: statuses, hints, banner and
      summary understood without help.

Status notes
- Summary uses the draft definitions (D2 open); IMS banner wording is the
  draft from D6.
- Decisions survive re-imports and re-matching through snapshots keyed by
  which invoices a row links; rows whose facts changed are marked
  "review again" with the earlier decision kept. Manual pairs are not
  carried over a re-import (the user pairs again).
- Live updates use an in-process event broker: fine for one server
  process; a multi-process deployment needs a shared channel (Phase 6).
- Audit events for decisions and corrections arrive with the audit log
  (Phase 6); the decision table already keeps full history.

---

### Phase 4: AI suggestions with Groq (weeks 6-8)

**Goal:** every amber/red row shows a plain-English explanation and a
suggested action that always respects the guardrail table.

Backend
- [x] Groq client wrapper (`groq` SDK); model IDs, reasoning effort and
      limits from config (arch 8.3).
- [x] Prompt files with versions: system message with the **data-only
      rule** (AI-01), GST background, guardrail table, style rules (no
      law sections unless given, English only), worked examples for
      **every** mismatch type.
- [x] Per-row facts builder: cleaned and capped text fields (AI-01,
      AI-16); differences, percentages, implied rates, portal
      lower/higher, portal flags and reason (AI-08, AMT-03).
- [x] Structured output (`response_format` JSON schema; strict only where
      supported) + Pydantic validation (AI-03).
- [x] **Post-processing** (arch 8.5): fence strip once -> parse ->
      validate -> guardrail override with "rule-based" confidence
      (AI-06) -> **number check** with Indian formats, lakh/crore words,
      percentages and law-section numbers (AI-07, AI-09) -> store.
- [x] **Failure chain:** SDK retries (~30 s) -> secondary model ->
      template; `fallback_reason` stored (AI-02 to AI-05, AI-14).
- [x] Rate limiter, 429 back-off (AI-11); **daily-limit pause** with
      banner event (AI-12); "model not found" alert (AI-13).
- [x] Background worker starts after matching (or after the user
      continues past a sanity warning).
- [x] Cache by `input_hash` (AI-15); `POST /ai-retry`;
      `POST /suggestions/{id}/feedback` (AI-18).
- [x] Prompt caching check via `usage.prompt_tokens_details.cached_tokens`.
- [x] Log tokens, latency, model, prompt version, override and fallback
      per call.

Frontend
- [x] Rule action shown at once; explanation fills in as it arrives.
- [x] Confidence badge or "rule-based"; template label; "Retry AI";
      "Not helpful".
- [x] "AI explanations paused" banner.

Tests
- [x] Contract tests with mocked Groq responses (arch 14 list: fenced
      JSON, wrong enum case, invented numbers, made-up law section,
      length cut-off, empty content, 429, daily limit, timeout, model not
      found, secondary retry).
- [x] Prompt-injection tests: instructions inside supplier name and
      invoice number never change the action or leak into text.
- [x] Payload test: only allowed fields sent (AI-19).
- [x] App works end to end with the AI flag off.

Decisions needed
- **D4** starting model/effort; confirm strict JSON schema and prompt
  caching support for the chosen model (R7). *Started with
  `openai/gpt-oss-120b`, medium effort; strict JSON schema confirmed on
  both models; cached tokens reported by Groq.*
- Groq data-retention terms reviewed before any real data (arch 8.10).

Exit criteria
- [x] On golden datasets: 100% of displayed actions match the guardrail
      table; zero explanations with numbers or sections not in the facts.
      *Live on Groq (golden 01, 27 rows): 27/27 AI explanations, 27/27
      actions match, 0 number-check failures. Also tested with a
      deliberately unreliable fake model (`tests/unit/test_ai_api.py`).*
- [ ] 500 amber/red rows complete within a few minutes. *Not reachable on
      the current Groq free tier (8,000 tokens/min): measured ~2.2 rows/min
      (27 rows in 12 min); 500 rows would take ~3 hours. Needs a paid tier
      (or multi-row requests). Per-call latency itself is 2-5 s.*

Status notes
- Prompt `explain-v3`: compact (~1,800 tokens). A live review found two
  reasoning slips (supplier action pointing at the portal value; a
  duplicate described as missing from the books); v3 guidance fixed both
  on re-test.
- Results are cached in `ai_cache` by row facts + prompt version + model,
  so re-matching and identical rows cost nothing.
- AI progress reaches the page through the Phase 3 event broker plus
  polling of `GET /runs/{id}/ai` while AI is running.
- Groq data-retention terms still need review before real customer data
  (product + legal).

---

### Phase 5: Supplier reminders (weeks 8-9)

**Goal:** supplier follow-up is a one-click task (arch 6.9, 8.9).

Backend
- [x] `supplier_message` table (migration 0006); `POST /runs/{id}/supplier-messages`,
      `GET /runs/{id}/supplier-messages`, `GET/PATCH /supplier-messages/{id}`,
      `GET /supplier-messages/{id}/invoices.xlsx`; `GET/PATCH /suppliers/{gstin}`.
- [x] Reminder only for types whose guardrail says yes (MSG-06, 422
      `NO_REMINDER_NEEDED`); none for quarterly suppliers in non-quarter-end
      months by default (PER-03, D8): books-only rows wait, and if nothing is
      left the API answers 409 `QUARTERLY_SUPPLIER` so the user can choose
      "Remind anyway".
- [x] Fact sheet for **one supplier GSTIN only** (422 `MIXED_SUPPLIERS`);
      every GSTIN in the draft must be this supplier's or the buyer's, and no
      invoice number of another supplier in the run may appear (MSG-07).
- [x] One section per issue (MSG-04); small and big amount differences share
      one "Amounts differ" section because the supplier's fix is the same.
- [x] Long lists: summary + top 10 by tax in the email, top 5 on WhatsApp,
      downloadable XLSX of every invoice with formula-injection escaping
      (SEC-02); WhatsApp text capped at 1,200 characters (MSG-02).
- [x] Groq prompt `remind-v2` -> `{whatsapp_text, email_subject,
      email_body}`; strict schema, number check, supplier check, completeness
      (every listed invoice in the email), tone check, same primary ->
      secondary -> template chain (MSG-09).
- [x] Reminder history per supplier shown on the next reminder (MSG-08);
      reminders turn "no longer needed" when every issue is resolved (row
      accepted, fixed by a new portal file, or no longer a supplier issue)
      and reopen if that is undone (MSG-05, DEC-08). Summary "Awaiting
      supplier" counts open issues in reminders (with their tax).
- [x] Supplier names that read like instructions are never used; the
      buyer's own books name is preferred (AI-05).

Frontend
- [x] "Remind supplier" in the row drawer (this invoice, or all open issues
      of the supplier) and in the toolbar when the grid is filtered to one
      supplier; only on rows where the guardrail allows it. Grid badges
      "Reminder drafted" / "Supplier reminded".
- [x] Message drawer: WhatsApp / email tabs, editable text, previous
      reminder dates, Copy, Open in WhatsApp (`wa.me`, URL-encoded), Open
      in email (`mailto:`, CRLF line breaks), download list, "Supplier has
      fixed it" (MSG-01, MSG-03). Copying or opening the app marks the
      reminder as sent.

Tests
- [x] Number and supplier checks; Unicode and special characters in
      links; 60-invoice supplier; stale draft after resolution (and reopen
      after undo); quarterly suppliers; fake-Groq AI path and fallbacks;
      rule template passes the same checks as the AI
      (`backend/tests/unit/test_reminders_api.py`,
      `frontend/src/pages/Reminders.test.tsx`).
- [ ] Tone and content reviewed by the CA advisor.

Exit criteria
- [x] Red row -> ready-to-send WhatsApp message in under 30 seconds.
      *Two clicks (Details -> Remind supplier); the draft takes ~3-6 s with
      AI on Groq, under 0.1 s with the template.*

Status notes
- Live on Groq (golden 01, 4 drafts): all used the AI draft on the
  primary model with no fallback; 2.6-5.5 s each; ~1,300 tokens in and
  ~1,000-1,800 out per draft. A review of `remind-v1` output led to v2
  (no "0 more invoices" line; buyer named as "the accounts team" until an
  organisation name is set).
- Reminders are only drafted and recorded here; the user sends them from
  their own WhatsApp or mail app. No supplier contact details are stored.
- The organisation name is still the default until Phase 6 settings, so
  messages sign off as "Accounts team" with the buyer GSTIN.

---

### Phase 6: Cross-period, audit, export and hardening (weeks 9-11)

**Goal:** the product works month after month, stands up to a compliance
review, and is safe with real data.

Backend: cross-period (arch 6.11)
- [x] `open_item` table; on lock, open books-only and Pending/Deferred (and undecided, if
      the user locks anyway) items are carried forward (PER-01). Settled rows, duplicates
      and not-applicable rows are never carried.
- [x] Matching pass 5: match open items (`CARRIED_FORWARD`) and other unmatched books
      entries of earlier months (`BOOKED_EARLIER_PERIOD`) before marking
      `MISSING_IN_BOOKS` (PER-01, PER-02). Entries already matched by another month are
      not offered again.
- [x] Amendments look up originals in earlier runs; the original is linked and the
      `AMENDED` note carries its month (DOC-06).
- [x] Run versions for the same period, with reuse of decisions on unchanged rows (same
      row identity and input hash, action still allowed) after one confirmation (PER-07).
      A new version of a locked month is refused until an admin unlocks it.
- [x] Admin-only unlock with reason; decisions after unlock marked (PER-08).
- [x] Quarterly-supplier flag: user-set, plus a suggestion from history (GSTR-2B only in
      quarter-end months, books in other months); `QUARTERLY_SUPPLIER` note on
      books-only rows in non-quarter-end months (PER-03, D8 draft).
- [x] `DEADLINE_NEAR` for previous-FY items still open, rule from config (draft D9: 30
      November after the financial year, warn 60 days before) on the row and in the
      summary (PER-05).
- [x] Changing a month's files when a later month matched its invoices: the later month
      is reset for re-matching; refused while that later month is locked.

Backend: audit, export, security
- [x] Append-only `audit_event` for the events in arch 6.10 (plus sign-in, supplier
      settings and export). Decision events record the suggestion they were based on
      (source, model, prompt version), rule table version and input hash. Payloads hold
      IDs, codes and counts only; a test checks no code updates or deletes the log.
- [x] `POST /lock` (with a preview, `GET /lock`), `POST /unlock`; locked runs reject
      writes: decisions, bulk accept, undo, corrections, files, mapping, matching, AI
      retry, decision reuse (DEC-07). Supplier reminders stay possible.
- [x] `GET /export`: read-me (IMS banner and out-of-scope checks), every row with issues,
      suggestion, decision and the **IMS action to take** (IMS-01), summary, items
      carried from earlier months; **formula-injection escaping** (SEC-02); IST times.
- [x] Authentication (password sign-in, HttpOnly SameSite=Strict session cookie, CSRF
      header, throttled failures), roles (`USER`, `ADMIN`), `org_id` on every query
      (SEC-04). Tenant isolation tested across every endpoint. The app refuses to start
      in staging/production without sign-in.
- [ ] HTTPS, encryption at rest, secrets manager: application side done (Secure cookies
      and HSTS outside local, security headers, secrets only from environment, GSTIN
      masking in logs, SEC-05); the hosting side waits for the hosting decision
      ([operations.md](operations.md)).

Ops
- [ ] Staging and production (arch 13); backups with a restore test. *Procedure written
      in [operations.md](operations.md); no environment yet.*
- [ ] Error tracking and alerts: AI failure rate, 429s, daily-limit pauses, model not
      found, 5xx. *Log signals in place (including a new `ai call failed` line) and alert
      rules written in [operations.md](operations.md); no alerting system yet.*

Frontend
- [x] Lock / unlock flow (preview of undecided rows and what is carried forward; admin
      unlock with reason); read-only state; carried-forward, booked-earlier and
      deadline-near notes; carried-items panel; reuse-decisions banner; export button;
      disclaimers for out-of-scope checks (DOC-12, DOC-13, PER-06); sign-in page and
      sign-out; row activity from the audit log.

Tests
- [x] **Two-month golden set**: late-filed invoice matches in month 2; earlier-booked
      invoice found; amendment of a month-1 invoice (`tests/golden/test_golden_matching.py`,
      no expected failures left).
- [x] Tenant isolation, locked-run writes, unlock permissions, export escaping, file-name
      handling (`tests/security/test_auth_and_tenancy.py`,
      `tests/unit/test_periods_api.py`, `frontend/src/pages/Periods.test.tsx`).

Exit criteria
- [x] Two consecutive golden months reconcile correctly, including carry-forward. *Also
      checked against a live server with sign-in on: October decided and locked (2 items
      carried), November matched both, export and audit correct.*
- [x] Audit answers "who decided what, when, based on which suggestion" for any row
      (`GET /runs/{id}/audit?row_id=`; row "Activity" in the UI).
- [ ] Security checklist passed; staging matches production. *Application checks pass;
      needs the hosted environments.*

Status notes
- Golden case C03 (a March 2026 invoice reconciled in November) now expects
  `DEADLINE_NEAR`: with the draft D9 rule its deadline was 30-11-2026 and the tests run on
  12-12-2026. The deadline is worked out when rows are read, so it moves with the date.
- Unlocking a month keeps its open items; re-locking rebuilds them.
- A month holds exactly one Purchase Register and one GSTR-2B: uploading another file of a
  kind (any format) replaces the current one, keeping decisions on unchanged invoices. Items a month had
  settled become open again when that month is unlocked.
- Live updates still use the in-process broker: one API process (see operations.md).
- D8 and D9 are implemented as drafts and still need CA sign-off.

---

### Phase 7: Evaluation, pilot and launch readiness (weeks 11-13)

**Goal:** prove the success metrics on real data over two months.

AI evaluation (arch 8.8)
- [ ] Eval set of 50-100 labelled rows covering **every** mismatch type,
      plus injection and odd-format rows; reviewed by the CA advisor. *Built: 57 rows, all
      16 Amber/Red types, 4 injection, 5 odd-format, 4 credit-note rows
      (`evals/explain-eval.jsonl`, `scripts/build_eval_set.py`); CA review pending.*
- [x] Eval script: action agreement (before the override), number-check pass rate,
      invoice mentions, injection safety, readability, cost and latency; live, replay and
      compare modes (`scripts/run_eval.py`, [evals/README.md](../evals/README.md)).
- [x] Compare `openai/gpt-oss-120b` vs `openai/gpt-oss-20b`, reasoning
      `low` vs `medium`; settle **D4**. Add the eval to CI. *Measured live on a balanced
      19-row subset (free-tier budget): 120b medium/low and 20b medium passed every check;
      20b low invented numbers in 2 rows. D4 proposed: keep 120b medium + 20b medium
      ([D4](decisions/D4-groq-model-and-effort.md)). CI replays the production recording.*

Pilot
- [ ] Onboard 2-3 pilot businesses; save their mapping templates. *Tooling ready: users and
      organisations (`scripts/create_user.py`), organisation name in Settings (used in
      reminders), saved mapping templates; no pilot yet.*
- [ ] Run **two consecutive real months** per pilot, side by side with
      their Excel process, to test carry-forward and run versions.
- [ ] Verify real GSTR-2B / IMS JSON against the parser (**D3**). *Tool ready:
      `scripts/check_gstr2b.py` reports structure, parser result and ignored keys without
      printing any GSTIN, name, number or amount, so pilots can share the report.*
- [ ] Weekly review of "not helpful" flags, overrides and fallbacks. *Tool ready: Insights
      page "This week's AI review" and `GET /api/metrics/ai-review`.*
- [ ] Review file limits after real files (**D10**). *Largest file and most rows are on the
      Insights page.*

Metrics dashboard (arch 12)
- [x] Time to reconcile (start to lock, and active review time from decision timestamps);
      % suggestions accepted without edit (AI and rule-based separately, target 80%); ITC
      recovered after reminders (same month and carried-forward matches). Insights page
      (admins), `GET /api/metrics`.
- [x] Operational metrics from arch 12: AI fallback, override, number-check, backup-model,
      rate-limit, daily-limit, not-helpful, cache and token figures; sanity warnings, hint
      confirm/dismiss, manual pairs, carry-forward match rate, unlocks; file sizes.

Launch readiness
- [x] Plain-language user guide covering the IMS banner, Grey rows,
      hints, carry-forward and out-of-scope checks ([user-guide.md](user-guide.md)).
- [ ] 5-minute demo video. *Script ready ([demo-script.md](demo-script.md)); recording is a
      human task.*
- [ ] Terms / DPA text disclosing the third-party AI provider. *Draft for legal review
      ([legal/ai-provider-disclosure.md](legal/ai-provider-disclosure.md)); in-app wording
      under Settings > "How AI is used".*
- [x] Runbook: Groq down or daily limit hit, model deprecated, parser
      fails on a new format, a run must be unlocked ([operations.md](operations.md)
      section 7).

Exit criteria (MVP success)
- Pilot users reconcile a month in **under 1 hour** (hypothesis to
  confirm).
- **> 80%** of AI suggestions accepted without edit.
- No wrong guardrail action shown; no critical bugs; month-2
  carry-forward works on real data.

---

### Phase 8: Auto-import from Tally/SAP (post-MVP)

**Goal:** the month's Purchase Register and GSTR-2B arrive without anyone uploading them
(arch 15 item 1: "connector or scheduled export pickup"), reusing the mapping templates and
value parsers.

Tally and SAP run on the customer's own machines, which a hosted server cannot reach, so the
design is a small **pickup agent** on the customer's computer plus an **import endpoint** that
files each export under the right month.

Backend
- [x] Tally XML Purchase Register (`app/importers/tally.py`): purchase-side vouchers become
      rows with the standard columns, so the normal pipeline (mapping, value parsing,
      validation, import report) applies unchanged. Ledgers classified by name (party =
      invoice value; IGST / CGST / SGST-UTGST / cess; round off ignored; the rest taxable);
      other voucher types, cancelled and optional vouchers skipped and counted; UTF-8 and
      UTF-16; safe parsing (no DTDs or entities). Voucher-type mapping is draft **D11**.
- [x] Import tokens (`import_token`, migration 0008): per computer, hashed, shown once,
      revocable, last-used time; accepted only by the automatic-import endpoints.
- [x] `POST /api/auto-import`: GSTR-2B files carry their own GSTIN and month; Purchase
      Registers name them. The month's latest version is used or created; a locked month is
      refused; the same file again is "unchanged"; a changed export replaces the earlier
      one (decisions on unchanged invoices kept). New layouts wait for
      one mapping (saved templates make later exports automatic). With `match`, matching
      runs once both files are in (not again for an unchanged file). Audited
      (`AUTO_IMPORT`, token created / revoked). `GET /api/auto-import/ping` for setup.

Agent
- [x] `agent/itc_agent.py`, standard-library Python: `ping`, `upload`, `watch` (new or
      changed files in an export folder; month from the file name; state file; hidden files
      skipped) and `tally` (fetches the month's Day Book from Tally's XML server and sends
      it). Token only from `ITC_TOKEN`, never printed; plain http refused except to
      localhost. Scheduling with Task Scheduler / cron ([agent/README.md](../agent/README.md)).

Frontend
- [x] Settings > Automatic import (admins): create a token (shown once, with the agent
      commands), list with last use, revoke. The Purchase Register drop zone accepts Tally
      `.xml`.

Tests
- [x] Golden dataset 01 as a Tally XML export (generated with the other samples) gives
      exactly the same reconciliation as the CSV; reader rules (ledgers, voucher types,
      encodings, control characters, unsafe and damaged files).
- [x] Endpoint: tokens required and revocable, month routing, replace / unchanged / add,
      locked month, unmapped layout, matching when ready, audit; tenant isolation of tokens.
- [x] Agent against the app in-process (watch state, file-name months, CLI never prints the
      token, plain-http refusal) and end to end over HTTP with sign-in on and a stand-in
      Tally XML server.

Exit criteria
- [x] An export placed in a folder (or fetched from Tally) reaches the right month and is
      matched without a person uploading it. *Verified end to end on golden dataset 01.*
- [ ] Verified against a live Tally and a real SAP export at a pilot customer (D3, D11).

Status notes
- No SAP RFC connector: SAP exports reach the agent's folder by a scheduled report job; the
  first upload of a new layout is mapped once in the app.
- The Tally request is the standard Day Book export, tested against a stand-in server only.

---

## 5. Post-MVP phases (from arch 15)

| Phase | Scope | Notes |
|---|---|---|
| 8 | **Auto-import from Tally/SAP** | Reuse mapping templates and value parsers. *Built; see Phase 8 above.* |
| 9 | **Live GSTR-2B/IMS via a GSP** | New `PortalParser`; validated against real downloads. |
| 10 | **Push IMS actions to the portal** | Only user-approved actions, with confirmation; detect app-vs-portal differences (IMS-05). |
| 11 | **Supplier follow-up tracking and contacts** | Reminder status, scorecards, stored contacts. |
| 12 | **WhatsApp Business / email sending** | Send from the app after approval. |
| 13 | **Learning per supplier** | Confirmed invoice-number patterns (with consent). |
| 14 | **Extra eligibility checks** | GSTIN status (DOC-13), blocked credits (DOC-12), 180-day rule (PER-06). |
| 15 | **IMPG and ISD reconciliation** | DOC-09, DOC-10. |
| 16 | **Multi-GSTIN, CA multi-client view, more languages** | |
| - | **Batch mode** for large runs | Groq Batch API (arch 8.7). |

---

## 6. Proposed repository layout

```text
itc-copilot/
  backend/
    app/
      api/            # routers: runs, files, rows, pairing, decisions, summary, messages, suppliers
      importers/      # file checks, purchase register + portal parsers, value parsers, validation
      matching/       # normaliser, passes 0-7, classifier, hints
      rules/          # guardrail table, IMS record-type limits (versioned)
      crossperiod/    # open items, run versions, deadlines, quarterly suppliers
      ai/             # groq client, prompts/, schemas, facts builder, post-processing, number check
      services/       # decisions, summary, supplier messages, audit, export
      models/
      settings.py
    migrations/
    tests/
      unit/
      golden/         # incl. two-month set
      ai_contract/
      security/
  frontend/
    src/
      pages/          # import, reconciliation, settings
      components/     # grid, row drawer, hints, summary, banners, message drawer
      api/
  samples/            # synthetic golden datasets + expected results
  evals/              # AI eval set and scripts
  docs/
    decisions/        # CA rulings D1-D10
  docker-compose.yml
```

---

## 7. Definition of done (every task)

- Code reviewed and merged with CI green (lint, types, tests, secret scan).
- Unit tests for new logic; golden-file tests still pass.
- Related edge cases in [edge-case.md](edge-case.md) have a test.
- API changes reflected in the OpenAPI schema.
- User-facing text in plain language.
- No secrets, customer data or real GSTINs committed; no raw invoice data
  in logs.
- Audit events written for any new write action.

---

## 8. Open decisions and when they are needed

| # | Decision | Owner | Needed by |
|---|---|---|---|
| D1 | Small vs big threshold; fixed vs size-based tolerance | Product + CA | End of Phase 2 |
| D2 | "Safe to claim" / "at risk" definitions and value rule | Product + CA | Mid Phase 3 |
| D3 | Real GSTR-2B / IMS JSON schema vs sample | Backend | Phase 7 pilot |
| D4 | Final Groq model and reasoning effort | AI engineer | Phase 7 eval |
| D5 | Credit notes, portal duplicates, RCM, ITC-not-available rules | CA | Draft Phase 0, sign-off Phase 2 |
| D6 | IMS allowed actions per record type; banner wording | CA + Product | Draft Phase 0, final Phase 3 |
| D7 | Tax head mismatch handling | CA | Phase 2 |
| D8 | Quarterly supplier detection and reminder policy | CA + Product | Phase 5 (flag), Phase 6 (history) |
| D9 | ITC claim deadline rule | CA | Phase 6 |
| D10 | File size / row limits | Tech lead | Phase 1 default, review Phase 7 |
| - | Hosting provider, region, secrets manager | Tech lead | Phase 0 |
| - | Groq data retention terms accepted for pilot data | Product + legal | Before Phase 4 uses real data |

---

## 9. Key risks per phase

| Phase | Risk | Mitigation |
|---|---|---|
| 0 | CA advisor time is the bottleneck for D5-D9 | One working session in week 1; written rulings; async review of tables. |
| 1 | Real Purchase Registers are messier than samples | Early real samples from pilot users; mapping options; import report. |
| 2 | Loose normalisation creates false matches | FY in key, tight rules, hints instead of auto-pairs, golden files, CA sign-off (R9). |
| 2 | Many new mismatch types increase scope | Templates first, AI later; types without CA sign-off fall back to `PENDING` with a generic note. |
| 3 | Users think decisions reach the portal | IMS banner, export column, user guide (R10). |
| 3 | Summary numbers confuse users | Agreed definitions (D2); tooltips; usability check. |
| 4 | Prompt injection, wrong numbers, unreliable JSON, rate limits | Data-only rule, field caps, guardrail override, number check, secondary model, templates (R1, R6, R7, R8). |
| 5 | Messages too long or sent to the wrong supplier | Summary for long lists; per-supplier check. |
| 6 | Carry-forward bugs double-count or lose items | Two-month golden set; `open_item` status tracked; audit of every carry. |
| 7 | Only one pilot month available | Ask pilots for the previous month's data as month 1. |
