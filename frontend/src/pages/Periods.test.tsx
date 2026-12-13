import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { MatchStatus, Row, RowPage } from "../api/matching";
import type { Summary } from "../api/review";
import { HEALTH, mockApi } from "../test/fetchMock";

afterEach(() => vi.unstubAllGlobals());

const GSTIN = "27ZZZCA0001A1Z4";
const ME = { name: "Priya", email: "priya@a.example", role: "ADMIN", organisation: "Acme", auth_enabled: true };

const inv = (id: number, side: "BOOKS" | "PORTAL") => ({
  id, side, file_name: "f", source_row_ref: "line:2", supplier_gstin: GSTIN, supplier_name: "Alpha Steel",
  invoice_no_raw: "INV-2", invoice_date: "2026-03-14", doc_type: "INVOICE", portal_section: null,
  taxable_value: "2000.00", igst: "0.00", cgst: "180.00", sgst: "180.00", cess: "0.00", total_tax: "360.00",
}); // prettier-ignore

const RED: Row = {
  id: 1, status: "RED", type: "AMOUNT_DIFF_BIG", rule_action: "PENDING", allowed_actions: ["ACCEPT", "PENDING", "REJECT"],
  matched_via: "EXACT", supplier_gstin: GSTIN, supplier_name: "Alpha Steel", taxable_diff: "500.00", tax_diff: "90.00",
  portal_lower: true, needs_review: false, row_version: 1, origin: "ENGINE", decision: null, suggestion: null,
  issues: ["AMOUNT_DIFF_BIG"], info: ["DEADLINE_NEAR"], books: [inv(11, "BOOKS")], portal: [inv(12, "PORTAL")],
  candidates: [], superseded: [], hint: null, can_remind: true, reminder: null,
  deadline: { deadline: "2026-11-30", days_left: -12 },
}; // prettier-ignore

const SUMMARY: Summary = {
  run_id: 7, matched: true, total_itc: "270.00", safe_to_claim: "0.00", at_risk: "270.00", needs_action: 1,
  review_again: 0, awaiting_supplier: 0, awaiting_supplier_tax: "0.00", not_applicable: 0, rows: 1, decided: 0,
  green_to_accept: 0, green_to_accept_tax: "0.00", deadline_near: 1, deadline_near_tax: "360.00",
}; // prettier-ignore

const status = (s: string): MatchStatus => ({
  run_id: 7, status: s, progress: 100, matched_at: "2026-12-12T00:00:00Z", rule_table_version: "draft-1",
  stats: { by_type: { AMOUNT_DIFF_BIG: 1 }, unconfirmed_mappings: [] }, sanity_warning: null,
  sanity_acknowledged: false, error: null,
}); // prettier-ignore

const RUN = {
  id: 7, buyer_gstin: "27ZZZCB0001B1Z1", return_period: "2026-11", version: 2, previous_run_id: 5,
  status: "MATCHED", created_at: "2026-12-01T00:00:00Z", locked_at: null, unlocked_at: null, unlock_reason: null,
}; // prettier-ignore

const OPEN_ITEM = {
  id: 3, from_period: "2026-10", mismatch_type: "MISSING_ON_PORTAL", decision: "DEFER", status: "OPEN",
  matched_row_id: 1, supplier_gstin: GSTIN, supplier_name: "Alpha Steel", invoice_no: "BP-801",
  invoice_date: "2026-10-28", total_tax: "4680.00", file_name: "books.csv",
}; // prettier-ignore

function page(items: Row[]): RowPage {
  return { total: items.length, page: 1, page_size: 50, counts: { RED: 1, AMBER: 0, GREEN: 0, GREY: 0 }, items };
}

function setup(matchStatus = "MATCHED", extra: Record<string, unknown> = {}) {
  return mockApi({
    "GET /api/health": HEALTH,
    "GET /api/auth/me": ME,
    "GET /api/runs/7/match": status(matchStatus),
    "GET /api/runs/7": { ...RUN, status: matchStatus },
    "GET /api/runs/7/rows": page([RED]),
    "GET /api/runs/7/summary": SUMMARY,
    "GET /api/runs/7/ai": { run_id: 7, enabled: false, status: "OFF", total: 0, done: 0, message: null, prompt_version: "explain-v3", model: null }, // prettier-ignore
    "GET /api/runs/7/open-items": [OPEN_ITEM],
    "GET /api/runs/7/reusable-decisions": { previous_run_id: 5, count: 0 },
    ...extra,
  });
}

function renderPage(path = "/runs/7/reconciliation") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

const bodyOf = (calls: { key: string; init?: RequestInit }[], key: string) =>
  JSON.parse(String(calls.filter((c) => c.key === key).at(-1)?.init?.body));

describe("Sign-in", () => {
  it("asks to sign in after a 401 and sends the client header", async () => {
    let signedIn = false;
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/auth/me": () =>
        signedIn
          ? { body: ME }
          : { status: 401, body: { error: { code: "NOT_SIGNED_IN", message: "Please sign in." } } },
      "POST /api/auth/login": (init: RequestInit | undefined) => {
        const body = JSON.parse(String(init?.body));
        if (body.password !== "correct horse battery")
          return { status: 401, body: { error: { code: "SIGN_IN_FAILED", message: "E-mail or password is wrong." } } };
        signedIn = true;
        return { body: ME };
      },
      "GET /api/runs": [],
    });
    renderPage("/");
    const form = await screen.findByRole("form", { name: "Sign in" });
    fireEvent.change(within(form).getByLabelText("E-mail"), { target: { value: "priya@a.example" } });
    fireEvent.change(within(form).getByLabelText("Password"), { target: { value: "wrong" } });
    fireEvent.click(within(form).getByRole("button", { name: "Sign in" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("E-mail or password is wrong.");
    expect(within(form).getByLabelText("Password")).toHaveValue("");

    fireEvent.change(within(form).getByLabelText("Password"), { target: { value: "correct horse battery" } });
    fireEvent.click(within(form).getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Priya · Acme")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    const login = calls.find((c) => c.key === "POST /api/auth/login");
    expect((login?.init?.headers as Record<string, string>)["X-ITC-Client"]).toBe("web");
  });
});

describe("Month lock and carry-forward", () => {
  it("locks after showing what is carried forward", async () => {
    const { calls } = setup("MATCHED", {
      "GET /api/runs/7/lock": {
        run_id: 7, status: "MATCHED", undecided: 1, to_carry_forward: 1, to_carry_forward_tax: "360.00",
        matched_from_earlier: 1,
      }, // prettier-ignore
      "POST /api/runs/7/lock": {
        run_id: 7, status: "LOCKED", undecided: 1, to_carry_forward: 1, to_carry_forward_tax: "360.00",
        matched_from_earlier: 1, carried_forward: 1, run: { ...RUN, status: "LOCKED", locked_at: "2026-12-12T10:00:00Z" },
      }, // prettier-ignore
    });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Lock month" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("1 row(s) are still undecided");
    expect(dialog).toHaveTextContent("Rs 360.00");
    fireEvent.click(within(dialog).getByRole("button", { name: "Lock anyway" }));
    await waitFor(() => expect(calls.some((c) => c.key === "POST /api/runs/7/lock")).toBe(true));
    expect(bodyOf(calls, "POST /api/runs/7/lock")).toEqual({ allow_undecided: true });
  });

  it("shows a locked month read-only and lets an admin unlock with a reason", async () => {
    const { calls } = setup("LOCKED", {
      "GET /api/runs/7": { ...RUN, status: "LOCKED", locked_at: "2026-12-12T10:00:00Z" },
      "POST /api/runs/7/unlock": { ...RUN, status: "MATCHED", unlocked_at: "2026-12-12T11:00:00Z", unlock_reason: "Supplier sent a fix" }, // prettier-ignore
    });
    renderPage();
    expect(await screen.findByText(/This month is locked/)).toBeInTheDocument();
    expect(await screen.findByText(/Locked on 12-12-2026, 15:30 IST/)).toBeInTheDocument();
    const row = document.getElementById("row-1") as HTMLElement;
    expect(within(row).queryByRole("button", { name: "Keep pending" })).not.toBeInTheDocument();
    expect(within(row).getByText("Not decided")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Accept all matched/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Lock month" })).not.toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: "Unlock" }));
    const dialog = await screen.findByRole("alertdialog");
    const confirm = within(dialog).getByRole("button", { name: "Unlock" });
    expect(confirm).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Supplier sent a fix" } });
    fireEvent.click(confirm);
    await waitFor(() => expect(calls.some((c) => c.key === "POST /api/runs/7/unlock")).toBe(true));
    expect(bodyOf(calls, "POST /api/runs/7/unlock")).toEqual({ reason: "Supplier sent a fix" });
  });

  it("offers to reuse decisions, lists carried items, and links the export", async () => {
    const { calls } = setup("MATCHED", {
      "GET /api/runs/7/reusable-decisions": { previous_run_id: 5, count: 4 },
      "POST /api/runs/7/reuse-decisions": { previous_run_id: 5, count: 4 },
    });
    renderPage();
    expect(await screen.findByText(/2026-11 · version 2/)).toBeInTheDocument();
    await screen.findByText("BP-801");
    const banner = await screen.findByText(/4 decision\(s\) from the previous version/);
    fireEvent.click(within(banner).getByRole("button", { name: "Reuse them" }));
    await waitFor(() => expect(calls.some((c) => c.key === "POST /api/runs/7/reuse-decisions")).toBe(true));

    expect(screen.getByText(/Carried from earlier months: 1 invoice\(s\), 1 found/)).toBeInTheDocument();
    expect(screen.getByText("BP-801")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Export to Excel" })).toHaveAttribute("href", "/api/runs/7/export");
    expect(screen.getByText(/blocked credits/)).toBeInTheDocument();
    const row = document.getElementById("row-1") as HTMLElement;
    expect(within(row).getByText("Claim deadline near")).toBeInTheDocument();
  });
});
