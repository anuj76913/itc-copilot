import { apiGet, apiSend } from "./client";

export type Channel = "WHATSAPP" | "EMAIL";
export type MessageStatus = "DRAFTED" | "COPIED" | "RESOLVED" | "NOT_NEEDED";

export interface MessageItem {
  row_id: number;
  type: string;
  invoice_no: string;
  date: string;
  tax: string;
  open: boolean;
}

export interface PreviousReminder {
  id: number;
  period: string;
  created_at: string;
  sent_at: string | null;
  status: MessageStatus;
  invoice_numbers: string[];
}

export interface SupplierMessage {
  id: number;
  run_id: number;
  supplier_gstin: string;
  supplier_name: string | null;
  status: MessageStatus;
  source: "AI" | "TEMPLATE";
  fallback_reason: string | null;
  model: string | null;
  channel: Channel | null;
  invoice_count: number;
  open_count: number;
  listed_count: number;
  total_tax: string;
  whatsapp_text: string;
  email_subject: string;
  email_body: string;
  edited: boolean;
  items: MessageItem[];
  has_full_list: boolean;
  created_at: string;
  sent_at: string | null;
  previous_reminders: PreviousReminder[];
}

/** What to remind about: some rows, all open issues of a supplier, or an existing draft. */
export type ReminderTarget =
  | { rowIds: number[]; includeQuarterly?: boolean }
  | { supplierGstin: string; includeQuarterly?: boolean }
  | { messageId: number };

export interface MessageUpdate {
  whatsapp_text?: string;
  email_subject?: string;
  email_body?: string;
  channel?: Channel;
  status?: "DRAFTED" | "COPIED" | "RESOLVED";
}

export function draftReminder(runId: number, target: Exclude<ReminderTarget, { messageId: number }>) {
  return apiSend<SupplierMessage>("POST", `/runs/${runId}/supplier-messages`, {
    row_ids: "rowIds" in target ? target.rowIds : null,
    supplier_gstin: "supplierGstin" in target ? target.supplierGstin : null,
    include_quarterly: Boolean(target.includeQuarterly),
  });
}

export const getReminder = (messageId: number, signal?: AbortSignal) =>
  apiGet<SupplierMessage>(`/supplier-messages/${messageId}`, { signal });

export const updateReminder = (messageId: number, changes: MessageUpdate) =>
  apiSend<SupplierMessage>("PATCH", `/supplier-messages/${messageId}`, changes);

export const invoiceListUrl = (messageId: number) => `/api/supplier-messages/${messageId}/invoices.xlsx`;

/** WhatsApp "click to chat" link with the text pre-filled; the user picks the contact. */
export const whatsappUrl = (text: string) => `https://wa.me/?text=${encodeURIComponent(text)}`;

/** mailto: link; the user adds the address in their mail app. Line breaks become CRLF. */
export function mailtoUrl(subject: string, body: string): string {
  const crlf = body.replace(/\r?\n/g, "\r\n");
  return `mailto:?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(crlf)}`;
}

export interface SupplierProfile {
  supplier_gstin: string;
  name: string | null;
  files_quarterly: boolean;
  last_reminder_at: string | null;
  previous_reminders: PreviousReminder[];
}

export const updateSupplier = (gstin: string, changes: { files_quarterly?: boolean; name?: string }) =>
  apiSend<SupplierProfile>("PATCH", `/suppliers/${encodeURIComponent(gstin)}`, changes);
