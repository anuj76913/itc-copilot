import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("App shell", () => {
  it("shows the app shell and the import page (no month summary until a month is open)", async () => {
    const health = {
      status: "ok",
      version: "0.1.0",
      environment: "test",
      database: "ok",
      ai_enabled: false,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify(health), { status: 200 })),
    );

    renderAt("/");

    expect(screen.getByText("ITC Copilot")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Import" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "ITC summary" })).not.toBeInTheDocument();
    expect(await screen.findByText(/Server OK/)).toBeInTheDocument();
  });

  it("shows a clear message when the server is down", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
    );

    renderAt("/reconciliation");

    expect(screen.getByRole("heading", { name: "Reconciliation" })).toBeInTheDocument();
    expect(await screen.findByText(/Server not reachable/)).toBeInTheDocument();
  });

  it("shows not-found page for unknown routes", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>(() => {})),
    );
    renderAt("/nope");
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
