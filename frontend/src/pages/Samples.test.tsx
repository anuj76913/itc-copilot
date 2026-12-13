import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { HEALTH, mockApi } from "../test/fetchMock";

afterEach(() => vi.unstubAllGlobals());

const SETS = {
  enabled: true,
  sets: [
    {
      id: "core",
      title: "One month, every kind of case",
      description: "Matched invoices, amount differences and more.",
      periods: ["2026-11"],
      buyer_gstin: "27ZZZCB0001B1Z1",
      files: [
        { name: "purchase_register.csv", kind: "PURCHASE_REGISTER", period: "2026-11", size_bytes: 3200, url: "/api/samples/core/purchase_register.csv" },
        { name: "gstr2b.json", kind: "GSTR2B", period: "2026-11", size_bytes: 22240, url: "/api/samples/core/gstr2b.json" },
      ],
    },
  ],
}; // prettier-ignore

function renderHome() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <App />
    </MemoryRouter>,
  );
}

describe("Sample data", () => {
  it("offers downloads and a one-click load that opens the month", async () => {
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/runs": [],
      "GET /api/samples": SETS,
      "POST /api/samples/core/load": { run_ids: [12], open_run_id: 12, message: "Loaded" },
      "GET /api/runs/12/match": { run_id: 12, status: "MATCHING", progress: 0, matched_at: null, rule_table_version: null, stats: {}, sanity_warning: null, sanity_acknowledged: false, error: null }, // prettier-ignore
    });
    renderHome();
    const card = await screen.findByRole("region", { name: "Sample data" });
    const set = within(card).getByRole("article", { name: "One month, every kind of case" });
    expect(within(set).getByRole("link", { name: "purchase_register.csv" })).toHaveAttribute(
      "href",
      "/api/samples/core/purchase_register.csv",
    );
    expect(within(set).getByText(/November 2026 · GSTIN 27ZZZCB0001B1Z1/)).toBeInTheDocument();
    expect(within(set).getByText(/GSTR-2B · 21.7 KB/)).toBeInTheDocument();

    fireEvent.click(within(set).getByRole("button", { name: "Load this sample" }));
    await waitFor(() => expect(calls.some((c) => c.key === "POST /api/samples/core/load")).toBe(true));
    expect(await screen.findByRole("heading", { name: "Reconciliation" })).toBeInTheDocument();
  });

  it("is hidden when the server has no samples", async () => {
    mockApi({ "GET /api/health": HEALTH, "GET /api/runs": [], "GET /api/samples": { enabled: false, sets: [] } });
    renderHome();
    expect(await screen.findByRole("heading", { name: "Import" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("region", { name: "Sample data" })).not.toBeInTheDocument());
  });
});
