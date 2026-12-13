import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { HEALTH, mockApi } from "../test/fetchMock";

afterEach(() => vi.unstubAllGlobals());

const ADMIN = { name: "Priya", email: "p@a.example", role: "ADMIN", organisation: "Acme", auth_enabled: false };
const TOKEN: {
  id: number;
  name: string;
  prefix: string;
  created_by: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
} = {
  id: 3,
  name: "Accounts PC",
  prefix: "itc_AbCdEfGh",
  created_by: "Priya",
  created_at: "2026-12-12T06:00:00Z",
  last_used_at: null,
  revoked_at: null,
};

function renderSettings() {
  return render(
    <MemoryRouter initialEntries={["/settings"]}>
      <App />
    </MemoryRouter>,
  );
}

describe("Automatic import settings", () => {
  it("creates a token, shows it once with the agent commands, and revokes it", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    let tokens: (typeof TOKEN)[] = [];
    const { calls } = mockApi({
      "GET /api/health": HEALTH,
      "GET /api/auth/me": ADMIN,
      "GET /api/organisation": { name: "Acme", buyer_gstins: [] },
      "GET /api/import-tokens": () => ({ body: tokens }),
      "POST /api/import-tokens": () => {
        tokens = [TOKEN];
        return { status: 201, body: { ...TOKEN, token: "itc_AbCdEfGh-secret-value" } };
      },
      "DELETE /api/import-tokens/3": () => {
        tokens = [{ ...TOKEN, revoked_at: "2026-12-12T07:00:00Z" }];
        return { status: 204, body: null };
      },
    });
    renderSettings();
    const section = await screen.findByRole("region", { name: "Automatic import" });
    const create = within(section).getByRole("button", { name: "Create token" });
    expect(create).toBeDisabled();
    fireEvent.change(within(section).getByLabelText(/Name of the computer/), { target: { value: "Accounts PC" } });
    fireEvent.click(create);

    expect(await within(section).findByText("itc_AbCdEfGh-secret-value")).toBeInTheDocument();
    expect(within(section).getByText(/python itc_agent.py watch/)).toBeInTheDocument();
    fireEvent.click(within(section).getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("itc_AbCdEfGh-secret-value"));
    expect(await within(section).findByRole("button", { name: "Copied" })).toBeInTheDocument();
    const body = JSON.parse(String(calls.find((c) => c.key === "POST /api/import-tokens")?.init?.body));
    expect(body).toEqual({ name: "Accounts PC" });

    const row = (await within(section).findByText("itc_AbCdEfGh…")).closest("tr") as HTMLElement;
    expect(within(row).getByText("Never")).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: "Revoke" }));
    expect(await within(section).findByText(/^Revoked/)).toBeInTheDocument();
    expect(within(section).queryByText("itc_AbCdEfGh-secret-value")).not.toBeInTheDocument();
  });

  it("is not shown to users who are not admins", async () => {
    mockApi({
      "GET /api/health": HEALTH,
      "GET /api/auth/me": { ...ADMIN, role: "USER" },
      "GET /api/organisation": { name: "Acme", buyer_gstins: [] },
    });
    renderSettings();
    expect(await screen.findByText("Only an admin can change this.")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Automatic import" })).not.toBeInTheDocument();
  });
});
