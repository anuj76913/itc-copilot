import { vi } from "vitest";

type Spec = { status?: number; body: unknown };
type Handler = (init: RequestInit | undefined) => Spec;

/** A route value written as {status, body} is a response spec; anything else is the body. */
function isResponseSpec(value: unknown): value is Spec {
  return (
    typeof value === "object" &&
    value !== null &&
    "status" in value &&
    "body" in value &&
    Object.keys(value).length === 2
  );
}

/** Route fetch calls by "METHOD /api/path" (query string ignored). Unknown routes -> 404. */
export function mockApi(routes: Record<string, Handler | unknown>) {
  const calls: { key: string; url: string; init: RequestInit | undefined }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const key = `${init?.method ?? "GET"} ${url.split("?")[0]}`;
    calls.push({ key, url, init });
    const route = routes[key];
    if (route === undefined) {
      return new Response(JSON.stringify({ error: { code: "not_found", message: key } }), {
        status: 404,
      });
    }
    const { status = 200, body } =
      typeof route === "function" ? (route as Handler)(init) : isResponseSpec(route) ? route : { body: route };
    // 204 / 205 responses must not have a body.
    return new Response(status === 204 || status === 205 ? null : JSON.stringify(body), { status });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

export const HEALTH = {
  status: "ok",
  version: "0.1.0",
  environment: "test",
  database: "ok",
  ai_enabled: false,
};
