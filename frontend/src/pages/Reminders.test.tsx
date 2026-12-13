import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { MatchStatus, Row, RowDetail, RowPage } from "../api/matching";
import { mailtoUrl, whatsappUrl, type SupplierMessage } from "../api/reminders";
import type { Summary } from "../api/review";
import { HEALTH, mockApi } from "../test/fetchMock";

afterEach(() => vi.unstubAllGlobals());

const GSTIN = "27ZZZCA0001A1Z4";

const inv = (id: number, side: "BOOKS" | "PORTAL") => ({
  id, side, file_name: "f", source_row_ref: "line:2", supplier_gstin: GSTIN, supplier_name: "Alpha Steel",
  invoice_no_raw: "INV-2", invoice_date: "2026-11-04", doc_type: "INVOICE", portal_section: null,
  taxable_value: "2000.00", igst: "0.00", cgst: "180.00", sgst: "180.00", cess: "0.00", total_tax: "360.00",
}); // prettier-ignore

const RED: Row = {
  id: 1, status: "RED", type: "AMOUNT_DIFF_BIG", rule_action: "PENDING", allowed_actions: ["ACCEPT", "PENDING", "REJECT"],
  matched_via: "EXACT", supplier_gstin: GSTIN, supplier_name: "Alpha Steel", taxable_diff: "500.00", tax_diff: "90.00",
  portal_lower: true, needs_review: false, row_version: 1, origin: "ENGINE", decision: null, suggestion: null,
  issues: ["AMOUNT_DIFF_BIG"], info: [], books: [inv(11, "BOOKS")], portal: [inv(12, "PORTAL")], candidates: [],
  superseded: [], hint: null, can_remind: true, reminder: null,
}; // prettier-ignore

const SUMMARY: Summary = {
  run_id: 7, matched: true, total_itc: "270.00", safe_to_claim: "0.00", at_risk: "270.00", needs_action: 1,
  review_again: 0, awaiting_supplier: 0, awaiting_supplier_tax: "0.00", not_applicable: 0, rows: 1, decided: 0,
  green_to_accept: 0, green_to_accept_tax: "0.00",
}; // prettier-ignore

const STATUS: MatchStatus = {
  run_id: 7, status: "MATCHED", progress: 100, matched_at: "2026-12-12T00:00:00Z", rule_table_version: "draft-1",
  stats: { by_type: { AMOUNT_DIFF_BIG: 1 }, unconfirmed_mappings: [] }, sanity_warning: null,
  sanity_acknowledged: false, error: null,
}; // prettier-ignore

const MESSAGE: SupplierMessage = {
  id: 55, run_id: 7, supplier_gstin: GSTIN, supplier_name: "Alpha Steel & Co", status: "DRAFTED", source: "TEMPLATE",
  fallback_reason: null, model: null, channel: null, invoice_count: 1, open_count: 1, listed_count: 1,
  total_tax: "270.00", whatsapp_text: "Hello Alpha Steel & Co,\nPlease amend INV-2.", email_subject: "GST invoices - November 2026",
  email_body: "Dear Alpha Steel & Co,\n\n- INV-2 dated 04-11-2026\n\nThank you", edited: false,
  items: [{ row_id: 1, type: "AMOUNT_DIFF_BIG", invoice_no: "INV-2", date: "04-11-2026", tax: "270.00", open: true }],
  has_full_list: false, created_at: "2026-12-12T09:00:00Z", sent_at: null,
  previous_reminders: [{ id: 41, period: "2026-10", created_at: "2026-11-20T09:00:00Z", sent_at: "2026-11-21T09:00:00Z",
    status: "COPIED", invoice_numbers: ["INV-1"] }],
}; // prettier-ignore

function page(items: Row[]): RowPage {
  return {
    total: items.length,
    page: 1,
    page_size: 50,
    counts: { RED: 1, AMBER: 0, GREEN: 0, GREY: 0 },
    items,
  };
}

function setup(extra: Record<string, unknown> = {}) {
  const detail: RowDetail = {
    ...RED,
    facts: {},
    issue_details: [],
    decision_history: [],
  };
  return mockApi({
    "GET /api/health": HEALTH,
    "GET /api/runs/7/match": STATUS,
    "GET /api/runs/7/rows": page([RED]),
    "GET /api/runs/7/summary": SUMMARY,
    "GET /api/runs/7/ai": { run_id: 7, enabled: false, status: "OFF", total: 0, done: 0, message: null, prompt_version: "explain-v3", model: null }, // prettier-ignore
    "GET /api/runs/7/rows/1": detail,
    "GET /api/runs/7/rows/1/pair-candidates": [],
    "GET /api/supplier-messages/55": MESSAGE,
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

async function openRow() {
  await screen.findByRole("table");
  const r = document.getElementById("row-1") as HTMLElement;
  fireEvent.click(within(r).getByRole("button", { name: "Details" }));
  return screen.findByRole("complementary", { name: "Row details" });
}

const bodyOf = (calls: { key: string; init?: RequestInit }[], key: string) =>
  JSON.parse(String(calls.filter((c) => c.key === key).at(-1)?.init?.body));

describe("Supplier reminder links", () => {
  it("encodes Unicode and special characters for WhatsApp", () => {
    const text = "Namaste Śrī Gaṇeś & Co #1?\nTax ₹ 1,08,000.00 = 100% / ok";
    const url = whatsappUrl(text);
    expect(url.startsWith("https://wa.me/?text=")).toBe(true);
    const encoded = url.slice("https://wa.me/?text=".length);
    expect(encoded).not.toMatch(/[ &#?\n=]/);
    expect(decodeURIComponent(encoded)).toBe(text);
  });

  it("builds a mailto link with CRLF line breaks", () => {
    const url = mailtoUrl("GST & ITC: Nov", "Line 1\nLine 2 & more");
    expect(url).toBe("mailto:?subject=GST%20%26%20ITC%3A%20Nov&body=Line%201%0D%0ALine%202%20%26%20more");
  });
});

describe("Supplier reminders", () => {
  it("drafts from a row, shows the message and marks it sent when copied", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    const { calls } = setup({
      "POST /api/runs/7/supplier-messages": { status: 201, body: MESSAGE },
      "PATCH /api/supplier-messages/55": { ...MESSAGE, status: "COPIED", channel: "WHATSAPP", sent_at: "2026-12-12T10:00:00Z" },
    }); // prettier-ignore
    renderPage();
    const drawer = await openRow();
    fireEvent.click(within(drawer).getByRole("button", { name: "Remind supplier" }));

    const reminder = await screen.findByRole("complementary", {
      name: "Supplier reminder",
    });
    expect(bodyOf(calls, "POST /api/runs/7/supplier-messages")).toEqual({
      row_ids: [1],
      supplier_gstin: null,
      include_quarterly: false,
    });
    expect(await within(reminder).findByLabelText(/WhatsApp message/)).toHaveValue(MESSAGE.whatsapp_text);
    expect(within(reminder).getByText(/Reminded before:/).parentElement).toHaveTextContent(
      "21-11-2026 (1 invoice(s), 2026-10)",
    );
    const link = within(reminder).getByRole("link", {
      name: "Open in WhatsApp",
    });
    expect(link).toHaveAttribute("href", whatsappUrl(MESSAGE.whatsapp_text));
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(reminder).getByRole("link", { name: "Download invoice list" })).toHaveAttribute(
      "href",
      "/api/supplier-messages/55/invoices.xlsx",
    );

    fireEvent.click(within(reminder).getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(MESSAGE.whatsapp_text));
    await within(reminder).findByText(/Copied\./);
    expect(bodyOf(calls, "PATCH /api/supplier-messages/55")).toEqual({
      channel: "WHATSAPP",
      status: "COPIED",
    });
    expect(within(reminder).getByText(/^Sent on 12-12-2026/)).toBeInTheDocument();
  });

  it("saves edited email text", async () => {
    const withReminder = {
      ...RED,
      reminder: {
        id: 55,
        status: "DRAFTED" as const,
        created_at: "2026-12-12T09:00:00Z",
      },
    };
    const { calls } = setup({
      "GET /api/runs/7/rows": page([withReminder]),
      "GET /api/runs/7/rows/1": {
        ...withReminder,
        facts: {},
        issue_details: [],
        decision_history: [],
      },
      "PATCH /api/supplier-messages/55": (init: RequestInit | undefined) => ({
        body: { ...MESSAGE, ...JSON.parse(String(init?.body)), edited: true },
      }),
    });
    renderPage();
    expect(await screen.findByText("Reminder drafted")).toBeInTheDocument();
    const drawer = await openRow();
    fireEvent.click(within(drawer).getByRole("button", { name: "Open reminder" }));
    const reminder = await screen.findByRole("complementary", {
      name: "Supplier reminder",
    });
    fireEvent.click(await within(reminder).findByRole("tab", { name: "Email" }));
    const body = within(reminder).getByLabelText("Email");
    fireEvent.change(body, {
      target: { value: `${MESSAGE.email_body}\nRegards, Priya` },
    });
    expect(within(reminder).getByRole("link", { name: "Open in email" }).getAttribute("href")).toContain(
      "Regards%2C%20Priya",
    );
    fireEvent.click(within(reminder).getByRole("button", { name: "Save changes" }));
    await within(reminder).findByText("Saved.");
    expect(bodyOf(calls, "PATCH /api/supplier-messages/55")).toEqual({
      whatsapp_text: MESSAGE.whatsapp_text,
      email_subject: MESSAGE.email_subject,
      email_body: `${MESSAGE.email_body}\nRegards, Priya`,
    });
  });

  it("asks before reminding a quarterly supplier mid-quarter", async () => {
    let attempts = 0;
    const { calls } = setup({
      "POST /api/runs/7/supplier-messages": () => {
        attempts += 1;
        return attempts === 1
          ? {
              status: 409,
              body: {
                error: {
                  code: "QUARTERLY_SUPPLIER",
                  message: "This supplier files quarterly.",
                },
              },
            }
          : { status: 201, body: MESSAGE };
      },
    });
    renderPage();
    const drawer = await openRow();
    fireEvent.click(
      within(drawer).getByRole("button", {
        name: "Remind about all open issues from this supplier",
      }),
    );
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("This supplier files quarterly.");
    fireEvent.click(within(dialog).getByRole("button", { name: "Remind anyway" }));
    await screen.findByRole("complementary", { name: "Supplier reminder" });
    expect(bodyOf(calls, "POST /api/runs/7/supplier-messages")).toEqual({
      row_ids: null,
      supplier_gstin: GSTIN,
      include_quarterly: true,
    });
  });

  it("says when a reminder is no longer needed", async () => {
    const withReminder = {
      ...RED,
      reminder: {
        id: 55,
        status: "COPIED" as const,
        created_at: "2026-12-12T09:00:00Z",
      },
    };
    setup({
      "GET /api/runs/7/rows": page([withReminder]),
      "GET /api/runs/7/rows/1": {
        ...withReminder,
        facts: {},
        issue_details: [],
        decision_history: [],
      },
      "GET /api/supplier-messages/55": {
        ...MESSAGE,
        status: "NOT_NEEDED",
        open_count: 0,
      },
    });
    renderPage();
    expect(await screen.findByText("Supplier reminded")).toBeInTheDocument();
    const drawer = await openRow();
    fireEvent.click(within(drawer).getByRole("button", { name: "Open reminder" }));
    const reminder = await screen.findByRole("complementary", {
      name: "Supplier reminder",
    });
    expect(await within(reminder).findByRole("status")).toHaveTextContent(
      "Every issue in this reminder is now resolved",
    );
  });
});
