import type { Row, RowInvoice } from "../api/matching";
import type { Action } from "../api/review";
import { formatDate, formatMoney } from "../format";
import {
  ACTION_LABELS,
  HINT_LABELS,
  INFO_LABELS,
  label,
  STATUS_ICONS,
  STATUS_LABELS,
  suggestionSource,
  TYPE_LABELS,
} from "../labels";
import { DecisionCell } from "./DecisionCell";

const CHIP_CLASS: Record<string, string> = {
  GREEN: "chip--green",
  AMBER: "chip--amber",
  RED: "chip--red",
  GREY: "chip--grey",
};

export function StatusChip({ status }: { status: string }) {
  return (
    <span className={`chip ${CHIP_CLASS[status] ?? ""}`}>
      <span aria-hidden="true">{STATUS_ICONS[status]} </span>
      {label(STATUS_LABELS, status)}
    </span>
  );
}

function sum(invoices: RowInvoice[], key: "taxable_value" | "total_tax"): number | null {
  if (invoices.length === 0) return null;
  return invoices.reduce((total, inv) => total + Number(inv[key]), 0);
}

function Numbers({ invoices }: { invoices: RowInvoice[] }) {
  if (invoices.length === 0) return <span className="small">—</span>;
  return (
    <>
      {invoices.map((inv) => (
        <div key={inv.id}>
          {inv.invoice_no_raw}
          {inv.doc_type !== "INVOICE" && (
            <span className="small"> ({inv.doc_type === "CREDIT_NOTE" ? "credit note" : "debit note"})</span>
          )}
        </div>
      ))}
    </>
  );
}

function Amount({ value }: { value: number | null }) {
  return <>{value === null ? <span className="small">—</span> : formatMoney(value)}</>;
}

interface Props {
  rows: Row[];
  runId?: number;
  focusedId?: number | null;
  shortcut?: { rowId: number; action: Action; nonce: number } | null;
  onFocus?: (id: number) => void;
  onOpenRow?: (id: number) => void;
  onUpdated?: (row: Row) => void;
  /** AI explanations are being written for this run right now. */
  aiRunning?: boolean;
  /** The month is locked: decisions are shown, not editable. */
  readOnly?: boolean;
}

/** Reconciliation grid. With `runId` it shows decision buttons (Phase 3). */
export function RowsGrid({
  rows,
  runId,
  focusedId,
  shortcut,
  onFocus,
  onOpenRow,
  onUpdated,
  aiRunning,
  readOnly = false,
}: Props) {
  if (rows.length === 0) return <p className="muted">No rows here.</p>;
  return (
    <table className="table grid">
      <thead>
        <tr>
          <th>Status</th>
          <th>Supplier</th>
          <th>Invoice no. (books / portal)</th>
          <th>Date</th>
          <th className="num">Tax (books / portal)</th>
          <th className="num">Tax difference</th>
          <th>What we found</th>
          <th>Suggested</th>
          {runId !== undefined && <th>Your decision</th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const portalSide = row.portal.length > 0 ? row.portal : row.candidates;
          const date = row.books[0]?.invoice_date ?? portalSide[0]?.invoice_date;
          return (
            <tr
              key={row.id}
              id={`row-${row.id}`}
              className={row.id === focusedId ? "grid__row--focused" : undefined}
              onClick={() => onFocus?.(row.id)}
            >
              <td>
                <StatusChip status={row.status} />
                {row.needs_review && <div className="badge badge--hint">Review again</div>}
              </td>
              <td>
                {row.supplier_name ?? <span className="small">Unknown supplier</span>}
                <div className="small">{row.supplier_gstin ?? "No GSTIN"}</div>
              </td>
              <td>
                <Numbers invoices={row.books} />
                <div className="small">portal:</div>
                <Numbers invoices={portalSide} />
                {row.candidates.length > 0 && <div className="small">{row.candidates.length} possible matches</div>}
              </td>
              <td className="nowrap">{formatDate(date)}</td>
              <td className="num">
                <Amount value={sum(row.books, "total_tax")} />
                <div>
                  <Amount value={sum(portalSide, "total_tax")} />
                </div>
              </td>
              <td className="num">
                {row.tax_diff !== null && Number(row.tax_diff) !== 0 ? formatMoney(row.tax_diff) : ""}
              </td>
              <td>
                {label(TYPE_LABELS, row.type)}
                <div>
                  {row.issues
                    .filter((t) => t !== row.type)
                    .map((t) => (
                      <span className="badge" key={t}>
                        {label(TYPE_LABELS, t)}
                      </span>
                    ))}
                  {row.info.map((t) => (
                    <span className="badge" key={t}>
                      {label(INFO_LABELS, t)}
                    </span>
                  ))}
                  {row.reminder && (
                    <span className="badge badge--reminder">
                      {row.reminder.status === "COPIED" ? "Supplier reminded" : "Reminder drafted"}
                    </span>
                  )}
                  {row.hint && (
                    <button type="button" className="badge badge--hint" onClick={() => onOpenRow?.(row.id)}>
                      {label(HINT_LABELS, row.hint.hint_type)}
                    </button>
                  )}
                </div>
                {row.suggestion && <div className="small">{row.suggestion.reason}</div>}
                {row.suggestion && (row.status === "AMBER" || row.status === "RED") && (
                  <div className="small source">
                    {aiRunning && row.suggestion.source === "TEMPLATE" && !row.suggestion.fallback_reason
                      ? "AI explanation coming…"
                      : suggestionSource(row.suggestion)}
                  </div>
                )}
                {onOpenRow && (
                  <button type="button" className="link" onClick={() => onOpenRow(row.id)}>
                    Details
                  </button>
                )}
              </td>
              <td>{label(ACTION_LABELS, row.rule_action)}</td>
              {runId !== undefined && onUpdated && (
                <td>
                  <DecisionCell
                    runId={runId}
                    row={row}
                    onUpdated={onUpdated}
                    shortcut={shortcut && shortcut.rowId === row.id ? shortcut : null}
                    readOnly={readOnly}
                  />
                </td>
              )}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
