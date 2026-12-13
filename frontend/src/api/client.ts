/**
 * Thin API client. Every backend error uses the shape
 * {"error": {"code", "message", "details"}} (arch section 9); it is turned into an ApiError.
 */

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

interface ErrorBody {
  error?: { code?: string; message?: string; details?: unknown };
}

async function toApiError(response: Response): Promise<ApiError> {
  let body: ErrorBody | null = null;
  try {
    body = (await response.json()) as ErrorBody;
  } catch {
    // Not JSON (e.g. proxy error page); fall through to a generic error.
  }
  const error = body?.error;
  return new ApiError(
    response.status,
    error?.code ?? "http_error",
    error?.message ?? `Request failed with status ${response.status}`,
    error?.details ?? null,
  );
}

/** Sent on every request; the server refuses changes without it (CSRF protection). */
export const CLIENT_HEADER = { "X-ITC-Client": "web" } as const;

/** The session ended or never started: the app shows the sign-in page. */
export const SIGNED_OUT_EVENT = "itc:signed-out";

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      headers: { Accept: "application/json", ...CLIENT_HEADER, ...init.headers },
    });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new ApiError(0, "network_error", "Cannot reach the server. Check your connection.");
  }
  if (!response.ok) {
    const error = await toApiError(response);
    if (response.status === 401 && path !== "/auth/login") {
      window.dispatchEvent(new CustomEvent(SIGNED_OUT_EVENT));
    }
    throw error;
  }
  if (response.status === 204) return null as T;
  return (await response.json()) as T;
}

export function apiGet<T>(path: string, init?: RequestInit): Promise<T> {
  return request<T>(path, init);
}

export function apiSend<T>(method: "POST" | "PUT" | "PATCH" | "DELETE", path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function apiUpload<T>(method: "POST" | "PUT", path: string, form: FormData): Promise<T> {
  return request<T>(path, { method, body: form });
}
