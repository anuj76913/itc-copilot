import { apiGet } from "./client";

export interface Health {
  status: "ok" | "degraded";
  version: string;
  environment: string;
  database: "ok" | "unreachable";
  ai_enabled: boolean;
}

export function getHealth(signal?: AbortSignal): Promise<Health> {
  return apiGet<Health>("/health", { signal });
}
