import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { AiStatus } from "../api/ai";
import type { MatchStatus, Row, RowDetail } from "../api/matching";
import { HEALTH, mockApi } from "../test/fetchMock";

afterEach(() => vi.unstubAllGlobals());

const STATUS: MatchStatus = {
  run_id: 7,
  status: "MATCHED",
  progress: 100,
  matched_at: "2026-12-12T00:00:00Z",
  rule_table_version: "draft-1",
  stats: { by_type: { AMOUNT_DIFF_BIG: 1 }, unconfirmed_mappings: [] },
  sanity_warning: null,
  sanity_acknowledged: false,
  error: null,
};

const invoice = (id: number, side: "BOOKS" | "PORTAL") => ({
  id, side, file_name: "f", source_row_ref: "line:2", supplier_gstin: "27ZZZCA0001A1Z4",
  supplier_name: "Alpha Steel", invoice_no_raw: "INV-1", invoice_date: "2026-11-04", doc_type: "INVOICE",
  portal_section: null, taxable_value: "1000.00", igst: "0.00", cgst: "90.00", sgst: "90.00", cess: "0.00",
  total_tax: "180.00",
}); // prettier-ignore

function row(suggestion: Partial<NonNullable<Row["suggestion"]>>): Row {
  return {
    id: 1, status: "RED", type: "AMOUNT_DIFF_BIG", rule_action: "PENDING",
    allowed_actions: ["ACCEPT", "PENDING", "REJECT"], matched_via: "EXACT",
    supplier_gstin: "27ZZZCA0001A1Z4", supplier_name: "Alpha Steel", taxable_diff: "100.00",
    tax_diff: "18.00", portal_lower: true, needs_review: false, row_version: 1, origin: "ENGINE",
    decision: null, issues: ["AMOUNT_DIFF_BIG"], info: [], books: [invoice(11, "BOOKS")],
    portal: [invoice(12, "PORTAL")], candidates: [], superseded: [], hint: null, can_remind: true, reminder: null,
    suggestion: {
      id: 900, guardrail_override: false, fallback_reason: null, model: "openai/gpt-oss-120b",
      explanation: "Your books show Rs 180.00 of tax but the portal shows less.",
      reason: "Keep it pending until the supplier fixes it.", supplier_action_needed: null,
      suggested_action: "PENDING", source: "AI", confidence: "high", confidence_display: "AI",
      ...suggestion,
    },
  }; // prettier-ignore
}

const ai = (overrides: Partial<AiStatus>): AiStatus => ({
  run_id: 7, enabled: true, status: "DONE", total: 1, done: 1, message: null,
  prompt_version: "explain-v1", model: "openai/gpt-oss-120b", ...overrides,
}); // prettier-ignore

function page(items: Row[]) {
  return {
    total: items.length,
    page: 1,
    page_size: 50,
    counts: { RED: 1, AMBER: 0, GREEN: 0, GREY: 0 },
    items,
  };
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/runs/7/reconciliation"]}>
      <App />
    </MemoryRouter>,
  );
}

describe("AI explanations", () => {
  it("labels AI and rule-based explanations, including overrides", async () => {
    mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs/7/match": STATUS,
      "GET /api/runs/7/ai": ai({}),
      "GET /api/runs/7/rows": page([
        row({}),
        {
          ...row({ source: "AI", guardrail_override: true, confidence: null }),
          id: 2,
        },
        {
          ...row({
            source: "TEMPLATE",
            fallback_reason: "x:TIMEOUT",
            confidence: null,
          }),
          id: 3,
        },
      ]),
    });
    renderPage();
    expect(await screen.findByText("AI · high confidence")).toBeInTheDocument();
    expect(screen.getByText("AI explanation · action set by the rules")).toBeInTheDocument();
    expect(screen.getByText("Rule-based explanation")).toBeInTheDocument();
  });

  it("shows progress while AI is writing and marks rows still waiting", async () => {
    mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs/7/match": STATUS,
      "GET /api/runs/7/ai": ai({ status: "RUNNING", total: 27, done: 5 }),
      "GET /api/runs/7/rows": page([row({ source: "TEMPLATE", confidence: null })]),
    });
    renderPage();
    expect(await screen.findByText(/Writing AI explanations… 5 of 27 rows/)).toBeInTheDocument();
    expect(await screen.findByText("AI explanation coming…")).toBeInTheDocument();
  });

  it("shows the paused banner and can start AI again", async () => {
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs/7/match": STATUS,
      "GET /api/runs/7/ai": ai({
        status: "PAUSED",
        done: 0,
        message: "Today's Groq limit is used up.",
      }),
      "POST /api/runs/7/ai/start": ai({ status: "QUEUED", done: 0 }),
      "GET /api/runs/7/rows": page([row({ source: "TEMPLATE", confidence: null })]),
    });
    renderPage();
    const banner = await screen.findByRole("status");
    expect(banner).toHaveTextContent("AI explanations paused.");
    expect(banner).toHaveTextContent("Today's Groq limit is used up.");
    fireEvent.click(within(banner).getByRole("button", { name: "Try AI again" }));
    await waitFor(() => expect(calls.some((c) => c.key === "POST /api/runs/7/ai/start")).toBe(true));
  });

  it("retries AI for a row and records 'not helpful'", async () => {
    const detail: RowDetail = {
      ...row({}),
      facts: {},
      issue_details: [],
      decision_history: [],
    };
    const retried = row({
      id: 901,
      explanation: "A clearer explanation of the Rs 180.00 tax.",
    });
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs/7/match": STATUS,
      "GET /api/runs/7/ai": ai({}),
      "GET /api/runs/7/rows": page([row({})]),
      "GET /api/runs/7/rows/1": detail,
      "GET /api/runs/7/rows/1/pair-candidates": [],
      "POST /api/runs/7/rows/1/ai-retry": retried,
      "POST /api/suggestions/901/feedback": { status: 204, body: null },
    });
    renderPage();
    await screen.findByRole("table");
    fireEvent.click(screen.getByRole("button", { name: "Details" }));
    const drawer = await screen.findByRole("complementary", {
      name: "Row details",
    });
    fireEvent.click(await within(drawer).findByRole("button", { name: "Retry AI" }));
    expect(await within(drawer).findByText("A clearer explanation of the Rs 180.00 tax.")).toBeInTheDocument();
    fireEvent.click(within(drawer).getByRole("button", { name: "Not helpful" }));
    expect(await within(drawer).findByText("Thanks, noted.")).toBeInTheDocument();
    expect(calls.some((c) => c.key === "POST /api/suggestions/901/feedback")).toBe(true);
  });
});
