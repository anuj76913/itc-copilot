import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiGet } from "./client";

function mockFetch(impl: () => Promise<Response>) {
  vi.stubGlobal("fetch", vi.fn(impl));
}

afterEach(() => vi.unstubAllGlobals());

describe("apiGet", () => {
  it("returns parsed JSON on success", async () => {
    mockFetch(async () => new Response(JSON.stringify({ status: "ok" }), { status: 200 }));
    await expect(apiGet<{ status: string }>("/health")).resolves.toEqual({
      status: "ok",
    });
    expect(fetch).toHaveBeenCalledWith("/api/health", expect.any(Object));
  });

  it("turns the backend error shape into an ApiError", async () => {
    const body = {
      error: {
        code: "not_found",
        message: "Run not found",
        details: { id: 9 },
      },
    };
    mockFetch(async () => new Response(JSON.stringify(body), { status: 404 }));
    const error = await apiGet("/runs/9").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 404,
      code: "not_found",
      message: "Run not found",
      details: { id: 9 },
    });
  });

  it("handles non-JSON error bodies", async () => {
    mockFetch(async () => new Response("<html>Bad gateway</html>", { status: 502 }));
    await expect(apiGet("/health")).rejects.toMatchObject({
      status: 502,
      code: "http_error",
    });
  });

  it("reports network failures clearly", async () => {
    mockFetch(async () => {
      throw new TypeError("Failed to fetch");
    });
    await expect(apiGet("/health")).rejects.toMatchObject({
      status: 0,
      code: "network_error",
    });
  });
});
