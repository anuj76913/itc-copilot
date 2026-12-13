/** Plain-language text for codes the backend returns (arch 10: plain-language labels). */

export const ROW_REASONS: Record<string, string> = {
  TITLE_ROW: "Title row above the column headings",
  BLANK_ROW: "Blank row",
  TOTAL_ROW: "Total or subtotal row",
  OTHER_BUYER_GSTIN: "Belongs to another GSTIN of your business",
  GSTIN_INVALID: "Supplier GSTIN is not valid",
  SUPPLIER_IS_BUYER: "Supplier GSTIN is your own GSTIN",
  INVOICE_NO_MISSING: "Invoice number is missing",
  INVOICE_NO_TOO_LONG: "Invoice number is too long",
  INVOICE_NO_UNUSABLE: 'Invoice number has no usable characters (for example only "INV")',
  DATE_MISSING: "Invoice date is missing",
  DATE_INVALID: "Invoice date could not be read",
  AMOUNT_INVALID: "An amount could not be read",
  TAXABLE_VALUE_MISSING: "Taxable value is missing",
  RATE_INVALID: "Tax rate could not be read",
  EXCEL_ERROR_CELL: "A cell shows an Excel error such as #N/A",
  CELL_TOO_LONG: "A cell has too much text",
};

export const WARNINGS: Record<string, string> = {
  INVOICE_NO_FORMAT: "Invoice number is longer than 16 characters or has unusual characters",
  DATE_IN_FUTURE: "Invoice date is in the future",
  DATE_AFTER_PERIOD: "Invoice is dated after this month",
  DATE_BEFORE_PREVIOUS_FY: "Invoice is from an older financial year: check the ITC claim deadline",
  AMBIGUOUS_DATE: "Date could be read two ways; it was read as day-month-year",
  IGST_AND_CGST_SGST: "Has both IGST and CGST/SGST",
  NEGATIVE_ON_INVOICE: "Negative amount on an invoice: is it a credit note?",
  CGST_SGST_UNEQUAL: "CGST and SGST are not equal",
  ZERO_TAX: "No tax on this invoice, so no ITC",
  TAX_TOTAL_MISMATCH: "Tax columns do not add up to the total tax",
  HIDDEN_ROW: "Row is hidden in Excel",
  TAX_COMPUTED: "Tax was computed from the tax rate",
};

export const FILE_STATUS: Record<string, string> = {
  PARSED: "Imported",
  NEEDS_MAPPING: "Needs column mapping",
};

export const label = (map: Record<string, string>, code: string) => map[code] ?? code;

export function formatPeriod(period: string): string {
  const [year, month] = period.split("-").map(Number);
  if (!year || !month) return period;
  return new Date(year, month - 1, 1).toLocaleDateString("en-IN", {
    month: "long",
    year: "numeric",
  });
}

/** Row status (arch 6.4). Colour is never the only signal (UX-01). */
export const STATUS_LABELS: Record<string, string> = {
  RED: "Problem",
  AMBER: "Needs review",
  GREEN: "Matched",
  GREY: "Not applicable",
};

export const STATUS_ICONS: Record<string, string> = {
  RED: "✖",
  AMBER: "!",
  GREEN: "✔",
  GREY: "–",
};

export const TYPE_LABELS: Record<string, string> = {
  MATCHED: "Matched",
  INVOICE_NO_FORMAT: "Invoice number written differently",
  SPLIT_BOOKING: "Booked as several entries",
  AMOUNT_DIFF_SMALL: "Small amount difference",
  AMOUNT_DIFF_BIG: "Large amount difference",
  AMBIGUOUS: "More than one possible match",
  POSSIBLE_TYPO: "Possible typo",
  RCM: "Reverse charge",
  TAX_HEAD_MISMATCH: "Tax type differs (IGST vs CGST+SGST)",
  MISSING_ON_PORTAL: "Not on the portal",
  MISSING_IN_BOOKS: "Not in your books",
  CN_MISSING_ON_PORTAL: "Credit note not on the portal",
  CN_MISSING_IN_BOOKS: "Credit note not in your books",
  GSTIN_MISMATCH: "Supplier used another GSTIN",
  ITC_NOT_AVAILABLE: "Portal says ITC not available",
  DUPLICATE_IN_BOOKS: "Duplicate in your books",
  DUPLICATE_ON_PORTAL: "Reported twice on the portal",
  NOT_APPLICABLE: "Not applicable for ITC",
};

export const INFO_LABELS: Record<string, string> = {
  DATE_DIFF: "Dates differ",
  AMENDED: "Amended by supplier",
  CARRIED_FORWARD: "Carried forward",
  BOOKED_EARLIER_PERIOD: "Booked in an earlier month",
  MANUAL_MATCH: "Matched by hand",
  HEADS_UNKNOWN: "Tax split unknown",
  QUARTERLY_SUPPLIER: "Quarterly supplier",
  DEADLINE_NEAR: "Claim deadline near",
};

export const HINT_LABELS: Record<string, string> = {
  GSTIN_TYPO: "Possible GSTIN typo in your books",
  NUMBER_TYPO: "Possible invoice-number typo",
  DOC_TYPE: "Possible wrong document type",
};

/** Where an explanation came from (arch 8.5, 10). */
export function suggestionSource(s: {
  source: string;
  confidence: string | null;
  guardrail_override: boolean;
}): string {
  if (s.source === "AI" && s.guardrail_override) return "AI explanation · action set by the rules";
  if (s.source === "AI") return `AI · ${s.confidence ?? "unknown"} confidence`;
  return "Rule-based explanation";
}

export const ACTION_LABELS: Record<string, string> = {
  ACCEPT: "Accept",
  REJECT: "Reject",
  PENDING: "Keep pending",
  DEFER: "Don't claim this month",
  NONE: "—",
};

export const MESSAGE_STATUS_LABELS: Record<string, string> = {
  DRAFTED: "Drafted, not sent yet",
  COPIED: "Sent",
  RESOLVED: "Resolved",
  NOT_NEEDED: "No longer needed",
};

export const EVENT_LABELS: Record<string, string> = {
  RUN_CREATED: "Month started",
  RUN_VERSION_CREATED: "New version started",
  FILE_UPLOADED: "File uploaded",
  FILE_REPLACED: "File replaced",
  MAPPING_CHANGED: "Columns mapped",
  RUN_MATCHED: "Matched",
  WARNING_SHOWN: "Warning shown",
  WARNING_ACKNOWLEDGED: "Warning acknowledged",
  HINT_CONFIRMED: "Hint confirmed",
  HINT_DISMISSED: "Hint dismissed",
  MANUAL_PAIR: "Matched by hand",
  UNPAIR: "Unpaired",
  AI_SUGGESTION: "AI explanation",
  GUARDRAIL_OVERRIDE: "AI action replaced by the rules",
  DECISION: "Decision",
  DECISIONS_REUSED: "Decisions reused",
  UNDO: "Undone",
  FACTS_CHANGED: "Data changed: review again",
  MESSAGE_DRAFTED: "Reminder drafted",
  MESSAGE_UPDATED: "Reminder updated",
  MESSAGE_CLOSED: "Reminder no longer needed",
  RUN_LOCKED: "Month locked",
  RUN_UNLOCKED: "Month unlocked",
  EXPORTED: "Exported",
};
