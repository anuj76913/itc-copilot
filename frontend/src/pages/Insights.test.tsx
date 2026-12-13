import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { AiReview, Metrics } from "../api/metrics";
import { HEALTH, mockApi } from "../test/fetchMock";

afterEach(() => vi.unstubAllGlobals());

const ADMIN = { name: "Priya", email: "p@a.example", role: "ADMIN", organisation: "Acme", auth_enabled: false };

const METRICS: Metrics = {
  since: null,
  generated_at: "2026-12-12T10:00:00Z",
  time_to_reconcile: {
    locked_runs: 2, median_active_review_minutes: 42.5, runs_under_60_minutes: 2, median_elapsed_hours: 30,
    per_run: [
      { run_id: 7, period: "2026-10", version: 1, elapsed_hours: 26, active_review_minutes: 38, locked: true },
      { run_id: 8, period: "2026-11", version: 1, elapsed_hours: null, active_review_minutes: 12, locked: false },
    ],
  },
  suggestions_followed: {
    decided: 40, followed_rate: 0.7, ai: { decided: 30, followed_rate: 0.75, target: 0.8 },
    template: { decided: 10, followed_rate: 0.6 },
  },
  recovered_after_reminders: {
    reminders: 5, reminders_sent: 4, resolved_same_month_items: 2, same_month_tax: "10800.00",
    matched_later_items: 1, later_month_tax: "4680.00", total_tax: "15480.00",
  },
  ai: { attempted_rows: 34, ai_explained: 30, template_fallback_rate: 0.118, guardrail_override_rate: 0 },
  review: { runs: 2, carried_forward_items: 4, carry_forward_match_rate: 0.5, hints_confirmed: 3 },
  files: { files: 4, largest_mb: 0.3, most_rows: 1200, formats: { CSV: 2, JSON: 2 } },
}; // prettier-ignore

const REVIEW: AiReview = {
  since: "2026-12-05",
  not_helpful: [
    {
      suggestion_id: 1, run_id: 8, row_id: 41, type: "AMOUNT_DIFF_BIG", model: "openai/gpt-oss-120b",
      prompt_version: "explain-v3", explanation: "Your books show more tax.", comment: "Too vague",
      flagged_by: "Ravi", flagged_at: "2026-12-10T05:00:00Z",
    },
  ],
  guardrail_overrides: [],
  fallbacks: { count: 4, by_type: { POSSIBLE_TYPO: 4 }, by_reason: { NUMBER_CHECK: 3, TIMEOUT: 1 } },
}; // prettier-ignore

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe("Insights dashboard", () => {
  it("shows the success metrics against their targets, with words not just colour", async () => {
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/auth/me": ADMIN,
      "GET /api/runs": [],
      "GET /api/metrics": METRICS,
      "GET /api/metrics/ai-review": REVIEW,
    });
    renderAt("/insights");
    expect(await screen.findByText("42.5 min")).toBeInTheDocument();
    const review = screen.getByText("Review time per month (median)").closest(".tile") as HTMLElement;
    expect(within(review).getByText(/Target met/)).toBeInTheDocument();
    const ai = screen.getByText("AI suggestions followed").closest(".tile") as HTMLElement;
    expect(within(ai).getByText("75%")).toBeInTheDocument();
    expect(within(ai).getByText(/Not met yet/)).toBeInTheDocument();
    expect(screen.getByText("Rs 15,480.00")).toBeInTheDocument();
    const carried = screen.getByText("Carried invoices later found").closest(".tile") as HTMLElement;
    expect(within(carried).getByText("50%")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "2026-10" })).toHaveAttribute("href", "/runs/7/reconciliation");
    expect(screen.getByText("Fell back to rule-based text").nextSibling).toHaveTextContent("12%");
    expect(screen.getByText("Too vague")).toBeInTheDocument();
    expect(screen.getByText(/NUMBER_CHECK: 3/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Insights" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "All time" }));
    await waitFor(() => expect(calls.filter((c) => c.key === "GET /api/metrics").at(-1)?.url).toBe("/api/metrics"));
    fireEvent.click(screen.getByRole("button", { name: "Last 30 days" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.key === "GET /api/metrics").at(-1)?.url).toMatch(/since=\d{4}-\d{2}-\d{2}$/),
    );
  });

  it("is hidden from non-admins and explains a refusal", async () => {
    mockApi({
      "GET /api/health": HEALTH,
      "GET /api/auth/me": { ...ADMIN, role: "USER" },
      "GET /api/runs": [],
      "GET /api/metrics": {
        status: 403,
        body: { error: { code: "ADMIN_ONLY", message: "Only an admin can do this." } },
      },
      "GET /api/metrics/ai-review": { status: 403, body: { error: { code: "ADMIN_ONLY", message: "x" } } },
    });
    renderAt("/insights");
    expect(await screen.findByRole("alert")).toHaveTextContent("Only an admin can do this.");
    expect(screen.queryByRole("link", { name: "Insights" })).not.toBeInTheDocument();
  });
});

describe("Settings", () => {
  it("lets an admin set the business name and explains AI use", async () => {
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/auth/me": ADMIN,
      "GET /api/organisation": { name: "Default organisation", buyer_gstins: ["27ZZZCB0001B1Z1"] },
      "PATCH /api/organisation": { name: "Acme Traders", buyer_gstins: ["27ZZZCB0001B1Z1"] },
    });
    renderAt("/settings");
    const input = await screen.findByLabelText(/Business name/);
    await waitFor(() => expect(input).toHaveValue("Default organisation"));
    fireEvent.change(input, { target: { value: "Acme Traders" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("status")).toHaveTextContent("New supplier reminders use this name");
    const body = JSON.parse(String(calls.find((c) => c.key === "PATCH /api/organisation")?.init?.body));
    expect(body).toEqual({ name: "Acme Traders" });
    expect(screen.getByRole("region", { name: "How AI is used" })).toHaveTextContent("third-party AI provider (Groq)");
  });
});
