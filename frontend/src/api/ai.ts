import { apiGet, apiSend, CLIENT_HEADER } from "./client";
import type { Row } from "./matching";

export interface AiStatus {
  run_id: number;
  enabled: boolean;
  status: "OFF" | "WAITING" | "QUEUED" | "RUNNING" | "PAUSED" | "DONE" | "FAILED";
  total: number;
  done: number;
  message: string | null;
  prompt_version: string;
  model: string | null;
}

export const getAiStatus = (runId: number, signal?: AbortSignal) => apiGet<AiStatus>(`/runs/${runId}/ai`, { signal });

export const startAi = (runId: number) => apiSend<AiStatus>("POST", `/runs/${runId}/ai/start`, {});

export const retryAi = (runId: number, rowId: number) =>
  apiSend<Row>("POST", `/runs/${runId}/rows/${rowId}/ai-retry`, {});

export async function sendFeedback(suggestionId: number, comment?: string): Promise<void> {
  const response = await fetch(`/api/suggestions/${suggestionId}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json", ...CLIENT_HEADER },
    body: JSON.stringify({ verdict: "NOT_HELPFUL", comment: comment || null }),
  });
  if (!response.ok) throw new Error("Could not send feedback");
}
