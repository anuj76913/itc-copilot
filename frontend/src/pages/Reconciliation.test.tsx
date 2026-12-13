import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { MatchStatus, Row, RowPage } from "../api/matching";
import { HEALTH, mockApi } from "../test/fetchMock";

afterEach(() => vi.unstubAllGlobals());

const invoice = (side: "BOOKS" | "PORTAL", overrides: Record<string, string> = {}) => ({
  id: side === "BOOKS" ? 1 : 2,
  side,
  file_name: side === "BOOKS" ? "books.csv" : "gstr2b.json",
  source_row_ref: "line:2",
  supplier_gstin: "27ZZZCA0001A1Z4",
  supplier_name: "Alpha Steel",
  invoice_no_raw: "INV-1",
  invoice_date: "2026-11-04",
  doc_type: "INVOICE",
  portal_section: null,
  taxable_value: "108000.00",
  igst: "0.00",
  cgst: "9720.00",
  sgst: "9720.00",
  cess: "0.00",
  total_tax: "19440.00",
  ...overrides,
});

function row(overrides: Partial<Row>): Row {
  return {
    id: 10,
    status: "GREEN",
    type: "MATCHED",
    rule_action: "ACCEPT",
    allowed_actions: ["ACCEPT", "PENDING", "REJECT"],
    matched_via: "EXACT",
    supplier_gstin: "27ZZZCA0001A1Z4",
    supplier_name: "Alpha Steel",
    taxable_diff: "0.00",
    tax_diff: "0.00",
    portal_lower: false,
    needs_review: false,
    row_version: 1,
    origin: "ENGINE",
    decision: null,
    suggestion: null,
    issues: [],
    info: [],
    books: [invoice("BOOKS")],
    portal: [invoice("PORTAL")],
    candidates: [],
    superseded: [],
    hint: null,
    can_remind: false,
    reminder: null,
    ...overrides,
  };
}

const ROWS: RowPage = {
  total: 2,
  page: 1,
  page_size: 50,
  counts: { RED: 1, AMBER: 0, GREEN: 1, GREY: 0 },
  items: [
    row({
      id: 11,
      status: "RED",
      type: "AMOUNT_DIFF_BIG",
      rule_action: "PENDING",
      issues: ["AMOUNT_DIFF_BIG", "INVOICE_NO_FORMAT"],
      info: ["DATE_DIFF"],
      tax_diff: "1440.00",
      portal: [
        invoice("PORTAL", {
          taxable_value: "100000.00",
          total_tax: "18000.00",
        }),
      ],
    }),
    row({}),
  ],
};

function status(overrides: Partial<MatchStatus>): MatchStatus {
  return {
    run_id: 7,
    status: "MATCHED",
    progress: 100,
    matched_at: "2026-12-12T00:00:00Z",
    rule_table_version: "draft-1",
    stats: {
      by_type: { AMOUNT_DIFF_BIG: 1, MATCHED: 1 },
      unconfirmed_mappings: [],
    },
    sanity_warning: null,
    sanity_acknowledged: false,
    error: null,
    ...overrides,
  };
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe("Reconciliation grid", () => {
  it("runs matching and shows rows with status text, Indian amounts and badges", async () => {
    let matched = false;
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs/7/match": () => ({
        body: status(matched ? {} : { status: "IMPORTED", progress: 0 }),
      }),
      "POST /api/runs/7/match": () => {
        matched = true;
        return { body: status({}) };
      },
      "GET /api/runs/7/rows": ROWS,
    });
    renderAt("/runs/7/reconciliation");

    fireEvent.click(await screen.findByRole("button", { name: "Run matching" }));
    const grid = await screen.findByRole("table");
    expect(calls.some((c) => c.key === "POST /api/runs/7/match")).toBe(true);

    const [, red, green] = within(grid).getAllByRole("row");
    expect(within(red!).getByText("Problem")).toBeInTheDocument();
    expect(within(red!).getByText("Large amount difference")).toBeInTheDocument();
    expect(within(red!).getByText("Invoice number written differently")).toBeInTheDocument();
    expect(within(red!).getByText("Dates differ")).toBeInTheDocument();
    expect(within(red!).getByText("Rs 19,440.00")).toBeInTheDocument();
    expect(within(red!).getByText("Rs 1,440.00")).toBeInTheDocument();
    expect(within(red!).getAllByText("Keep pending")).toHaveLength(2); // suggestion + button
    expect(within(green!).getAllByText("Matched").length).toBeGreaterThan(0);
    expect(within(green!).getByText("04-11-2026")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "All (2)" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Problem (1)" })).toBeInTheDocument();
  });

  it("filters by status tab and supplier search", async () => {
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs/7/match": status({}),
      "GET /api/runs/7/rows": ROWS,
    });
    renderAt("/runs/7/reconciliation");
    fireEvent.click(await screen.findByRole("tab", { name: "Problem (1)" }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("status=RED"))).toBe(true));

    fireEvent.change(screen.getByPlaceholderText("Name or GSTIN"), {
      target: { value: "alpha" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("supplier=alpha"))).toBe(true));
  });

  it("shows the sanity warning until the user continues", async () => {
    const warning = {
      message: "100% of your invoices and 100% of the portal invoices did not match.",
      books_unmatched_share: 1,
      portal_unmatched_share: 1,
    };
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs/7/match": status({ sanity_warning: warning }),
      "POST /api/runs/7/continue": status({
        sanity_warning: warning,
        sanity_acknowledged: true,
      }),
      "GET /api/runs/7/rows": ROWS,
    });
    renderAt("/runs/7/reconciliation");
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("did not match");
    fireEvent.click(within(dialog).getByRole("button", { name: "Continue anyway" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(calls.some((c) => c.key === "POST /api/runs/7/continue")).toBe(true);
  });

  it("explains why matching cannot start", async () => {
    mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs/7/match": status({ status: "IMPORTED" }),
      "POST /api/runs/7/match": {
        status: 409,
        body: {
          error: {
            code: "NOT_READY",
            message: "Upload the GSTR-2B / IMS file.",
          },
        },
      },
    });
    renderAt("/runs/7/reconciliation");
    fireEvent.click(await screen.findByRole("button", { name: "Run matching" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Upload the GSTR-2B / IMS file.");
  });
});
