import { apiGet, apiSend } from "./client";
import type { Row, RowDetail } from "./matching";

export type Action = "ACCEPT" | "REJECT" | "PENDING" | "DEFER";

export interface Summary {
  run_id: number;
  matched: boolean;
  total_itc: string;
  safe_to_claim: string;
  at_risk: string;
  needs_action: number;
  review_again: number;
  awaiting_supplier: number;
  awaiting_supplier_tax: string;
  deadline_near?: number;
  deadline_near_tax?: string;
  not_applicable: number;
  rows: number;
  decided: number;
  green_to_accept: number;
  green_to_accept_tax: string;
}

export interface DecisionResult {
  batch_id: string | null;
  rows: Row[];
  summary: Summary;
}

export interface BulkResult {
  count: number;
  batch_id: string;
  summary: Summary;
}

export interface CorrectionResult {
  rows: Row[];
  summary: Summary;
}

export function decide(
  runId: number,
  rows: Row[],
  action: Action,
  note?: string,
  patternConfirmed = false,
): Promise<DecisionResult> {
  return apiSend<DecisionResult>("POST", `/runs/${runId}/decisions`, {
    row_ids: rows.map((r) => r.id),
    action,
    note: note || null,
    row_versions: Object.fromEntries(rows.map((r) => [r.id, r.row_version])),
    pattern_confirmed: patternConfirmed,
  });
}

export const acceptAllGreen = (runId: number, expectedCount: number) =>
  apiSend<BulkResult>("POST", `/runs/${runId}/decisions/accept-all-green`, {
    expected_count: expectedCount,
  });

export const undoLastBulk = (runId: number) => apiSend<BulkResult>("POST", `/runs/${runId}/decisions/undo`, {});

export const getSummary = (runId: number, signal?: AbortSignal) =>
  apiGet<Summary>(`/runs/${runId}/summary`, { signal });

export const getRowDetail = (runId: number, rowId: number, signal?: AbortSignal) =>
  apiGet<RowDetail>(`/runs/${runId}/rows/${rowId}`, { signal });

export const getPairCandidates = (runId: number, rowId: number, signal?: AbortSignal) =>
  apiGet<Row[]>(`/runs/${runId}/rows/${rowId}/pair-candidates`, { signal });

export const pairInvoices = (runId: number, rowId: number, invoiceIds: number[], note: string) =>
  apiSend<CorrectionResult>("POST", `/runs/${runId}/rows/${rowId}/pair`, {
    invoice_ids: invoiceIds,
    note,
  });

export const unpairRow = (runId: number, rowId: number) =>
  apiSend<CorrectionResult>("POST", `/runs/${runId}/rows/${rowId}/unpair`, {});

export const resolveHint = (runId: number, hintId: number, confirm: boolean) =>
  apiSend<CorrectionResult>("POST", `/runs/${runId}/hints/${hintId}`, {
    confirm,
  });

/** Tell the summary panel (and other listeners) that a run's data changed. */
export function notifyChanged(runId: number, summary?: Summary) {
  window.dispatchEvent(new CustomEvent("itc:changed", { detail: { runId, summary } }));
}
