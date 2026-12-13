import { apiGet, apiSend } from "./client";

export type RowStatus = "GREEN" | "AMBER" | "RED" | "GREY";

export interface MatchStatus {
  run_id: number;
  status: string; // IMPORTED | MATCHING | MATCHED | LOCKED
  progress: number;
  matched_at: string | null;
  rule_table_version: string | null;
  stats: {
    rows?: number;
    by_status?: Record<RowStatus, number>;
    by_type?: Record<string, number>;
    unconfirmed_mappings?: number[];
  };
  sanity_warning: {
    message: string;
    books_unmatched_share: number;
    portal_unmatched_share: number;
  } | null;
  sanity_acknowledged: boolean;
  error: string | null;
}

export interface RowInvoice {
  id: number;
  side: "BOOKS" | "PORTAL";
  file_name: string;
  source_row_ref: string;
  supplier_gstin: string | null;
  supplier_name: string | null;
  invoice_no_raw: string;
  invoice_date: string;
  doc_type: string;
  portal_section: string | null;
  taxable_value: string;
  igst: string;
  cgst: string;
  sgst: string;
  cess: string;
  total_tax: string;
}

export interface RowDecision {
  id: number;
  action: string;
  note: string | null;
  followed_suggestion: boolean;
  kind: string;
  decided_by: string | null;
  decided_at: string;
  /** Made after the month was unlocked (PER-08). */
  after_unlock?: boolean;
}

export interface RowSuggestion {
  id: number;
  guardrail_override: boolean;
  fallback_reason: string | null;
  model: string | null;
  explanation: string;
  reason: string;
  supplier_action_needed: string | null;
  suggested_action: string;
  source: "AI" | "TEMPLATE";
  confidence: string | null;
  confidence_display: string;
}

export interface Row {
  id: number;
  status: RowStatus;
  type: string;
  rule_action: string;
  allowed_actions: string[];
  matched_via: string | null;
  supplier_gstin: string | null;
  supplier_name: string | null;
  taxable_diff: string | null;
  tax_diff: string | null;
  portal_lower: boolean | null;
  needs_review: boolean;
  row_version: number;
  origin: string;
  decision: RowDecision | null;
  suggestion: RowSuggestion | null;
  issues: string[];
  info: string[];
  books: RowInvoice[];
  portal: RowInvoice[];
  candidates: RowInvoice[];
  superseded: RowInvoice[];
  hint: {
    id: number;
    hint_type: string;
    status: string;
    other_row_id: number;
  } | null;
  /** The supplier must act (amend/upload) for this row: a reminder can be drafted. */
  can_remind: boolean;
  /** Open reminder covering this row, if any. */
  reminder: {
    id: number;
    status: "DRAFTED" | "COPIED";
    created_at: string;
  } | null;
  /** Claim deadline near or passed (PER-05); missing in older fixtures. */
  deadline?: { deadline: string; days_left: number } | null;
}

export interface RowDetail extends Row {
  facts: Record<string, unknown>;
  issue_details: {
    type: string;
    severity: string;
    details: Record<string, unknown>;
  }[];
  decision_history: (RowDecision | null)[];
}

export interface RowPage {
  total: number;
  page: number;
  page_size: number;
  counts: Record<RowStatus, number>;
  items: Row[];
}

export interface RowFilters {
  status?: RowStatus | "";
  type?: string;
  supplier?: string;
  needs_action?: boolean;
  needs_review?: boolean;
  page?: number;
  page_size?: number;
}

export const startMatching = (runId: number) => apiSend<MatchStatus>("POST", `/runs/${runId}/match`, {});

export const getMatchStatus = (runId: number, signal?: AbortSignal) =>
  apiGet<MatchStatus>(`/runs/${runId}/match`, { signal });

export const continueAfterWarning = (runId: number) => apiSend<MatchStatus>("POST", `/runs/${runId}/continue`, {});

export function listRows(runId: number, filters: RowFilters, signal?: AbortSignal): Promise<RowPage> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  const query = params.toString();
  return apiGet<RowPage>(`/runs/${runId}/rows${query ? `?${query}` : ""}`, {
    signal,
  });
}
