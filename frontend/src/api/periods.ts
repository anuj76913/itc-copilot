import { apiGet, apiSend } from "./client";
import type { Run } from "./imports";

export interface LockPreview {
  run_id: number;
  status: string;
  undecided: number;
  to_carry_forward: number;
  to_carry_forward_tax: string;
  matched_from_earlier: number;
}

export interface LockResult extends LockPreview {
  carried_forward: number;
  run: Run;
}

export interface OpenItem {
  id: number;
  from_period: string;
  mismatch_type: string;
  decision: string | null;
  status: "OPEN" | "MATCHED" | "CLOSED";
  matched_row_id: number | null;
  supplier_gstin: string | null;
  supplier_name: string | null;
  invoice_no: string;
  invoice_date: string;
  total_tax: string;
  file_name: string;
}

export interface AuditEvent {
  id: number;
  event_type: string;
  actor: string | null;
  run_id: number | null;
  identity_key: string | null;
  payload: Record<string, unknown>;
  created_at: string;
}

export const getLockPreview = (runId: number, signal?: AbortSignal) =>
  apiGet<LockPreview>(`/runs/${runId}/lock`, { signal });

export const lockRun = (runId: number, allowUndecided: boolean) =>
  apiSend<LockResult>("POST", `/runs/${runId}/lock`, { allow_undecided: allowUndecided });

export const unlockRun = (runId: number, reason: string) => apiSend<Run>("POST", `/runs/${runId}/unlock`, { reason });

export const getOpenItems = (runId: number, signal?: AbortSignal) =>
  apiGet<OpenItem[]>(`/runs/${runId}/open-items`, { signal });

export const getReusable = (runId: number, signal?: AbortSignal) =>
  apiGet<{ previous_run_id: number | null; count: number }>(`/runs/${runId}/reusable-decisions`, { signal });

export const reuseDecisions = (runId: number) =>
  apiSend<{ previous_run_id: number | null; count: number }>("POST", `/runs/${runId}/reuse-decisions`, {});

export const getRowActivity = (runId: number, rowId: number, signal?: AbortSignal) =>
  apiGet<AuditEvent[]>(`/runs/${runId}/audit?row_id=${rowId}`, { signal });

export const exportUrl = (runId: number) => `/api/runs/${runId}/export`;
