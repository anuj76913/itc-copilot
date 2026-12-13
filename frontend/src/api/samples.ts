import { apiGet, apiSend } from "./client";

export interface SampleFile {
  name: string;
  kind: "PURCHASE_REGISTER" | "GSTR2B";
  period: string;
  size_bytes: number;
  url: string;
}

export interface SampleSet {
  id: string;
  title: string;
  description: string;
  periods: string[];
  buyer_gstin: string;
  files: SampleFile[];
}

export const listSamples = (signal?: AbortSignal) =>
  apiGet<{ enabled: boolean; sets: SampleSet[] }>("/samples", { signal });

export const loadSample = (id: string) =>
  apiSend<{ run_ids: number[]; open_run_id: number; message: string }>("POST", `/samples/${id}/load`, {});
