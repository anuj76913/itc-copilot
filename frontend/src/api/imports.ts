import { apiGet, apiSend, apiUpload } from "./client";

export type FileKind = "PURCHASE_REGISTER" | "GSTR2B";
export type TaxMode = "HEADS" | "COMBINED" | "TOTAL" | "RATE";

export interface Run {
  id: number;
  buyer_gstin: string;
  return_period: string;
  version: number;
  previous_run_id: number | null;
  status: string;
  created_at: string;
  locked_at?: string | null;
  unlocked_at?: string | null;
  unlock_reason?: string | null;
}

export interface RowRef {
  ref: string;
  reason: string;
}

export interface InvalidRow extends RowRef {
  reasons: string[];
  values: Record<string, string>;
}

export interface FileReport {
  sheets?: string[];
  sheet?: string | null;
  header_row?: number | null;
  header_guessed?: boolean;
  headers?: string[];
  preview?: { row: number; cells: string[] }[];
  tax_mode?: TaxMode | null;
  template?: { id: number; name: string } | null;
  missing_required?: string[];
  notes?: string[];
  counts?: Partial<
    Record<"data_rows" | "invoices" | "invalid" | "skipped" | "left_out" | "warnings" | "not_applicable", number>
  >;
  skipped_rows?: RowRef[];
  invalid_rows?: InvalidRow[];
  left_out_rows?: RowRef[];
  warnings?: { ref: string; code: string }[];
  portal?: {
    period: string;
    buyer_gstin: string;
    sections: Record<string, number>;
    not_reconciled: Record<string, number>;
  };
}

export interface SourceFile {
  id: number;
  kind: FileKind;
  original_name: string;
  file_format: string;
  size_bytes: number;
  status: "PARSED" | "NEEDS_MAPPING";
  sheet_name: string | null;
  header_row: number | null;
  encoding: string | null;
  delimiter: string | null;
  mapping: Record<string, string>;
  options: { tax_mode?: TaxMode; group_lines?: boolean };
  mapping_confirmed: boolean;
  replaced_by_id: number | null;
  uploaded_at: string;
  report: FileReport;
}

export interface ImportReport {
  run: Run;
  files: SourceFile[];
  replaced_files: {
    id: number;
    kind: FileKind;
    original_name: string;
    replaced_by_id: number | null;
  }[];
  totals: {
    books_invoices: number;
    portal_invoices: number;
    invalid_rows: number;
    files_needing_mapping: number[];
    unconfirmed_mappings: number[];
  };
  ready_for_matching: boolean;
}

export interface MappingField {
  name: string;
  label: string;
  required: boolean;
}

export interface MappingInput {
  file_id: number;
  mapping: Record<string, string>;
  sheet?: string | null;
  header_row?: number | null;
  options: { tax_mode?: TaxMode | null; group_lines: boolean };
  save_template: boolean;
  template_name?: string | null;
}

export const listRuns = (signal?: AbortSignal) => apiGet<Run[]>("/runs", { signal });

export const createRun = (return_period: string, buyer_gstin: string) =>
  apiSend<Run>("POST", "/runs", { return_period, buyer_gstin });

export const getImportReport = (runId: number, signal?: AbortSignal) =>
  apiGet<ImportReport>(`/runs/${runId}/import-report`, { signal });

export const getMappingFields = (signal?: AbortSignal) => apiGet<MappingField[]>("/import/fields", { signal });

export function uploadFile(runId: number, kind: FileKind, file: File): Promise<SourceFile> {
  const form = new FormData();
  form.append("kind", kind);
  form.append("file", file);
  return apiUpload<SourceFile>("POST", `/runs/${runId}/files`, form);
}

export function replaceFile(runId: number, fileId: number, file: File): Promise<SourceFile> {
  const form = new FormData();
  form.append("file", file);
  return apiUpload<SourceFile>("PUT", `/runs/${runId}/files/${fileId}`, form);
}

export const saveMapping = (runId: number, input: MappingInput) =>
  apiSend<SourceFile>("PUT", `/runs/${runId}/column-mapping`, input);

export const getRun = (runId: number, signal?: AbortSignal) => apiGet<Run>(`/runs/${runId}`, { signal });
