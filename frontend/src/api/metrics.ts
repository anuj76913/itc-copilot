import { apiGet, apiSend } from "./client";

export interface RunTiming {
  run_id: number;
  period: string;
  version: number;
  elapsed_hours: number | null;
  active_review_minutes: number;
  locked: boolean;
}

export interface Metrics {
  since: string | null;
  generated_at: string;
  time_to_reconcile: {
    locked_runs: number;
    median_active_review_minutes: number | null;
    runs_under_60_minutes: number;
    median_elapsed_hours: number | null;
    per_run: RunTiming[];
  };
  suggestions_followed: {
    decided: number;
    followed_rate: number | null;
    ai: { decided?: number; followed_rate?: number | null; target?: number };
    template: { decided?: number; followed_rate?: number | null };
  };
  recovered_after_reminders: {
    reminders: number;
    reminders_sent?: number;
    resolved_same_month_items?: number;
    same_month_tax: string;
    matched_later_items?: number;
    later_month_tax: string;
    total_tax?: string;
  };
  ai: Record<string, unknown>;
  review: Record<string, unknown>;
  files: Record<string, unknown>;
}

export interface ReviewedSuggestion {
  suggestion_id: number;
  run_id: number;
  row_id: number;
  type: string;
  model: string | null;
  prompt_version: string | null;
  explanation: string;
  comment?: string | null;
  flagged_by?: string;
  flagged_at?: string;
}

export interface AiReview {
  since: string;
  not_helpful: ReviewedSuggestion[];
  guardrail_overrides: ReviewedSuggestion[];
  fallbacks: { count: number; by_type: Record<string, number>; by_reason: Record<string, number> };
}

export interface Organisation {
  name: string;
  buyer_gstins: string[];
}

const query = (since: string | null) => (since ? `?since=${since}` : "");

export const getMetrics = (since: string | null, signal?: AbortSignal) =>
  apiGet<Metrics>(`/metrics${query(since)}`, { signal });

export const getAiReview = (since: string | null, signal?: AbortSignal) =>
  apiGet<AiReview>(`/metrics/ai-review${query(since)}`, { signal });

export const getOrganisation = (signal?: AbortSignal) => apiGet<Organisation>("/organisation", { signal });

export const updateOrganisation = (name: string) => apiSend<Organisation>("PATCH", "/organisation", { name });
