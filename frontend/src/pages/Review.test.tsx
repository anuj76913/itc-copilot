import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { MatchStatus, Row, RowDetail, RowPage } from "../api/matching";
import type { Summary } from "../api/review";
import { HEALTH, mockApi } from "../test/fetchMock";

afterEach(() => vi.unstubAllGlobals());

const inv = (id: number, side: "BOOKS" | "PORTAL", no = "INV-1") => ({
  id,
  side,
  file_name: side === "BOOKS" ? "books.csv" : "gstr2b.json",
  source_row_ref: "line:2",
  supplier_gstin: "27ZZZCA0001A1Z4",
  supplier_name: "Alpha Steel",
  invoice_no_raw: no,
  invoice_date: "2026-11-04",
  doc_type: "INVOICE",
  portal_section: side === "PORTAL" ? "B2B" : null,
  taxable_value: "1000.00",
  igst: "0.00",
  cgst: "90.00",
  sgst: "90.00",
  cess: "0.00",
  total_tax: "180.00",
});

function row(overrides: Partial<Row>): Row {
  return {
    id: 1,
    status: "RED",
    type: "AMOUNT_DIFF_BIG",
    rule_action: "PENDING",
    allowed_actions: ["ACCEPT", "PENDING", "REJECT"],
    matched_via: "EXACT",
    supplier_gstin: "27ZZZCA0001A1Z4",
    supplier_name: "Alpha Steel",
    taxable_diff: "500.00",
    tax_diff: "90.00",
    portal_lower: true,
    needs_review: false,
    row_version: 1,
    origin: "ENGINE",
    decision: null,
    suggestion: {
      id: 501,
      guardrail_override: false,
      fallback_reason: null,
      model: null,
      explanation: "Your books show more tax than the portal.",
      reason: "Keep it pending until the supplier corrects the invoice.",
      supplier_action_needed: "Amend invoice INV-1 in GSTR-1.",
      suggested_action: "PENDING",
      source: "TEMPLATE",
      confidence: null,
      confidence_display: "RULE_BASED",
    },
    issues: ["AMOUNT_DIFF_BIG"],
    info: [],
    books: [inv(11, "BOOKS")],
    portal: [inv(12, "PORTAL")],
    candidates: [],
    superseded: [],
    hint: null,
    can_remind: false,
    reminder: null,
    ...overrides,
  };
}

const RED = row({});
const MISSING = row({
  id: 2,
  type: "MISSING_ON_PORTAL",
  rule_action: "DEFER",
  allowed_actions: ["DEFER"],
  portal: [],
  books: [inv(21, "BOOKS", "INV-9")],
});
const GREEN = row({
  id: 3,
  status: "GREEN",
  type: "MATCHED",
  rule_action: "ACCEPT",
  issues: [],
  books: [inv(31, "BOOKS", "INV-3")],
  portal: [inv(32, "PORTAL", "INV-3")],
});

const SUMMARY: Summary = {
  run_id: 7,
  matched: true,
  total_itc: "540.00",
  safe_to_claim: "0.00",
  at_risk: "360.00",
  needs_action: 2,
  review_again: 0,
  awaiting_supplier: 0,
  awaiting_supplier_tax: "0.00",
  not_applicable: 0,
  rows: 3,
  decided: 0,
  green_to_accept: 1,
  green_to_accept_tax: "180.00",
};

const STATUS: MatchStatus = {
  run_id: 7,
  status: "MATCHED",
  progress: 100,
  matched_at: "2026-12-12T00:00:00Z",
  rule_table_version: "draft-1",
  stats: {
    by_type: { AMOUNT_DIFF_BIG: 1, MISSING_ON_PORTAL: 1, MATCHED: 1 },
    unconfirmed_mappings: [],
  },
  sanity_warning: null,
  sanity_acknowledged: false,
  error: null,
};

function page(items: Row[]): RowPage {
  return {
    total: items.length,
    page: 1,
    page_size: 50,
    counts: { RED: 2, AMBER: 0, GREEN: 1, GREY: 0 },
    items,
  };
}

function setup(extra: Record<string, unknown> = {}) {
  return mockApi({
    "GET /api/health": HEALTH,
    "GET /api/runs/7/match": STATUS,
    "GET /api/runs/7/rows": page([RED, MISSING, GREEN]),
    "GET /api/runs/7/summary": SUMMARY,
    ...extra,
  });
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/runs/7/reconciliation"]}>
      <App />
    </MemoryRouter>,
  );
}

async function gridRow(id: number) {
  await screen.findByRole("table");
  return document.getElementById(`row-${id}`) as HTMLElement;
}

describe("Review workflow", () => {
  it("shows the IMS banner and a live summary panel", async () => {
    setup();
    renderPage();
    expect(await screen.findByRole("note")).toHaveTextContent("not sent to the GST portal");
    const panel = screen.getByRole("region", { name: "ITC summary" });
    await waitFor(() => expect(within(panel).getByText("Rs 540.00")).toBeInTheDocument(), { timeout: 3000 });
    expect(within(panel).getByText("Rs 360.00")).toBeInTheDocument();
    // The grid opens on All (every row); "needs action" is a figure in the summary.
    expect(await screen.findByRole("tab", { name: "All (3)" }, { timeout: 3000 })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.queryByRole("tab", { name: /Needs action|Review again/ })).not.toBeInTheDocument();
  });

  it("saves a decision that follows the suggestion without a note", async () => {
    const decided = { ...RED, row_version: 2, decision: { id: 9, action: "PENDING", note: null, followed_suggestion: true, kind: "SINGLE", decided_by: "Local user", decided_at: "2026-12-12T00:00:00Z" } }; // prettier-ignore
    const { calls } = setup({
      "POST /api/runs/7/decisions": {
        batch_id: null,
        rows: [decided],
        summary: { ...SUMMARY, needs_action: 1 },
      },
    });
    renderPage();
    const r = await gridRow(1);
    fireEvent.click(within(r).getByRole("button", { name: "Keep pending" }));
    expect(await within(r).findByText("Saved")).toBeInTheDocument();
    const body = JSON.parse(String(calls.find((c) => c.key === "POST /api/runs/7/decisions")?.init?.body));
    expect(body).toMatchObject({
      row_ids: [1],
      action: "PENDING",
      note: null,
      row_versions: { "1": 1 },
    });
    const panel = screen.getByRole("region", { name: "ITC summary" });
    await waitFor(() => expect(within(panel).getByText("Needs action").nextSibling).toHaveTextContent("1"));
  });

  it("asks for a note when going against the suggestion", async () => {
    const { calls } = setup({
      "POST /api/runs/7/decisions": {
        batch_id: null,
        rows: [RED],
        summary: SUMMARY,
      },
    });
    renderPage();
    const r = await gridRow(1);
    fireEvent.click(within(r).getByRole("button", { name: "Accept" }));
    const save = within(r).getByRole("button", { name: "Save Accept" });
    expect(save).toBeDisabled();
    fireEvent.change(within(r).getByLabelText(/Why not "Keep pending"/), {
      target: { value: "Supplier confirmed" },
    });
    fireEvent.click(save);
    await waitFor(() => expect(calls.some((c) => c.key === "POST /api/runs/7/decisions")).toBe(true));
    const body = JSON.parse(String(calls.find((c) => c.key === "POST /api/runs/7/decisions")?.init?.body));
    expect(body).toMatchObject({
      action: "ACCEPT",
      note: "Supplier confirmed",
    });
  });

  it("disables actions that are not allowed and says why", async () => {
    setup();
    renderPage();
    const r = await gridRow(2);
    const accept = within(r).getByRole("button", { name: "Accept" });
    expect(accept).toBeDisabled();
    expect(accept).toHaveAttribute("title", expect.stringContaining("Not on the portal"));
    expect(within(r).getByRole("button", { name: "Don't claim this month" })).toBeEnabled();
  });

  it("explains a conflict with another user", async () => {
    setup({
      "POST /api/runs/7/decisions": {
        status: 409,
        body: {
          error: { code: "ROW_CHANGED", message: "changed", details: {} },
        },
      },
    });
    renderPage();
    const r = await gridRow(1);
    fireEvent.click(within(r).getByRole("button", { name: "Keep pending" }));
    expect(await within(r).findByText(/Someone else changed this row/)).toBeInTheDocument();
    expect(within(r).getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("accepts all matched rows after confirmation and can undo", async () => {
    const after = { ...SUMMARY, green_to_accept: 0, safe_to_claim: "180.00" };
    const { calls } = setup({
      "POST /api/runs/7/decisions/accept-all-green": {
        count: 1,
        batch_id: "b1",
        summary: after,
      },
      "POST /api/runs/7/decisions/undo": {
        count: 1,
        batch_id: "b1",
        summary: SUMMARY,
      },
    });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Accept all matched (1)" }));
    const dialog = screen.getByRole("alertdialog");
    expect(dialog).toHaveTextContent("1 invoice(s) with Rs 180.00 of tax");
    fireEvent.click(within(dialog).getByRole("button", { name: "Accept 1" }));
    const undo = await screen.findByRole("button", {
      name: "Undo last bulk accept",
    });
    const accept = calls.find((c) => c.key === "POST /api/runs/7/decisions/accept-all-green");
    expect(JSON.parse(String(accept?.init?.body))).toEqual({
      expected_count: 1,
    });
    fireEvent.click(undo);
    await waitFor(() => expect(calls.some((c) => c.key === "POST /api/runs/7/decisions/undo")).toBe(true));
  });

  it("supports keyboard shortcuts, but not while typing", async () => {
    const { calls } = setup({
      "POST /api/runs/7/decisions": {
        batch_id: null,
        rows: [MISSING],
        summary: SUMMARY,
      },
    });
    renderPage();
    await gridRow(1);
    fireEvent.keyDown(screen.getByPlaceholderText("Name or GSTIN"), {
      key: "d",
    });
    fireEvent.keyDown(window, { key: "j" }); // move to row 2 (missing on portal)
    await waitFor(() => expect(document.getElementById("row-2")).toHaveClass("grid__row--focused"));
    act(() => {
      fireEvent.keyDown(window, { key: "d" });
    });
    await waitFor(() => expect(calls.filter((c) => c.key === "POST /api/runs/7/decisions")).toHaveLength(1));
    const body = JSON.parse(String(calls.find((c) => c.key === "POST /api/runs/7/decisions")?.init?.body));
    expect(body).toMatchObject({ row_ids: [2], action: "DEFER" });
  });

  it("opens the row drawer and confirms a hint", async () => {
    const hinted = row({ id: 4, status: "AMBER", type: "POSSIBLE_TYPO", rule_action: "PENDING", allowed_actions: ["PENDING"], portal: [], hint: { id: 77, hint_type: "NUMBER_TYPO", status: "OPEN", other_row_id: 5 } }); // prettier-ignore
    const detail: RowDetail = {
      ...hinted,
      facts: {},
      issue_details: [],
      decision_history: [],
    };
    const { calls } = setup({
      "GET /api/runs/7/rows": page([hinted]),
      "GET /api/runs/7/rows/4": detail,
      "GET /api/runs/7/rows/4/pair-candidates": [],
      "POST /api/runs/7/hints/77": { rows: [GREEN], summary: SUMMARY },
    });
    renderPage();
    const r = await gridRow(4);
    fireEvent.click(within(r).getByRole("button", { name: "Details" }));
    const drawer = await screen.findByRole("complementary", {
      name: "Row details",
    });
    expect(await within(drawer).findByText("Your books show more tax than the portal.")).toBeInTheDocument();
    expect(within(drawer).getByText("Rule-based explanation")).toBeInTheDocument();
    fireEvent.click(within(drawer).getByRole("button", { name: "Yes, match them" }));
    await waitFor(() => expect(calls.some((c) => c.key === "POST /api/runs/7/hints/77")).toBe(true));
    const body = JSON.parse(String(calls.find((c) => c.key === "POST /api/runs/7/hints/77")?.init?.body));
    expect(body).toEqual({ confirm: true });
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Row details" })).not.toBeInTheDocument());
  });
});
