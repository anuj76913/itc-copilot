import { apiGet, apiSend } from "./client";

export interface ImportToken {
  id: number;
  name: string;
  prefix: string;
  created_by: string | null;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface NewImportToken extends ImportToken {
  /** Shown once; only its hash is kept on the server. */
  token: string;
}

export const listImportTokens = (signal?: AbortSignal) => apiGet<ImportToken[]>("/import-tokens", { signal });

export const createImportToken = (name: string) => apiSend<NewImportToken>("POST", "/import-tokens", { name });

export const revokeImportToken = (id: number) => apiSend<null>("DELETE", `/import-tokens/${id}`, undefined);
