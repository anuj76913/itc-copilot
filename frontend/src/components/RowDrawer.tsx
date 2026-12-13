import { useEffect, useState } from "react";

import { retryAi, sendFeedback } from "../api/ai";
import { ApiError } from "../api/client";
import type { ReminderTarget } from "../api/reminders";
import { listRows, type Row, type RowDetail, type RowInvoice } from "../api/matching";
import {
  decide,
  getPairCandidates,
  getRowDetail,
  notifyChanged,
  pairInvoices,
  resolveHint,
  unpairRow,
} from "../api/review";
import { getRowActivity, type AuditEvent } from "../api/periods";
import { formatDate, formatDateTime, formatMoney } from "../format";
import { ACTION_LABELS, EVENT_LABELS, HINT_LABELS, label, suggestionSource, TYPE_LABELS } from "../labels";
import { StatusChip } from "./RowsGrid";

interface Props {
  runId: number;
  rowId: number;
  onClose: () => void;
  /** Rows were rebuilt (pair/unpair/hint) or decided in bulk: reload the grid. */
  onChanged: () => void;
  /** AI is switched on for this deployment (shows "Retry AI"). */
  aiEnabled?: boolean;
  /** Draft or open a supplier reminder (Phase 5). */
  onRemind?: (target: ReminderTarget) => void;
  /** The month is locked: no corrections or AI retries (DEC-07). */
  readOnly?: boolean;
}

const HEADS = ["taxable_value", "igst", "cgst", "sgst", "cess", "total_tax"] as const;
const HEAD_LABELS: Record<(typeof HEADS)[number], string> = {
  taxable_value: "Taxable value",
  igst: "IGST",
  cgst: "CGST",
  sgst: "SGST",
  cess: "Cess",
  total_tax: "Total tax",
};

function total(invoices: RowInvoice[], key: (typeof HEADS)[number]): number {
  return invoices.reduce((sum, inv) => sum + Number(inv[key]), 0);
}

/** Side-by-side comparison and corrections for one row (arch 10, MAT-09 to MAT-11). */
export function RowDrawer({ runId, rowId, onClose, onChanged, aiEnabled = false, onRemind, readOnly = false }: Props) {
  const [row, setRow] = useState<RowDetail | null>(null);
  const [candidates, setCandidates] = useState<Row[]>([]);
  const [chosen, setChosen] = useState<number[]>([]);
  const [note, setNote] = useState("");
  const [pattern, setPattern] = useState<Row[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [feedbackSent, setFeedbackSent] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [activity, setActivity] = useState<AuditEvent[] | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getRowDetail(runId, rowId, controller.signal)
      .then((detail) => {
        setRow(detail);
        setChosen([...detail.books, ...detail.portal].map((i) => i.id));
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(err instanceof ApiError ? err.message : "Could not load.");
      });
    getPairCandidates(runId, rowId, controller.signal)
      .then(setCandidates)
      .catch(() => setCandidates([]));
    getRowActivity(runId, rowId, controller.signal)
      .then(setActivity)
      .catch(() => setActivity(null));
    return () => controller.abort();
  }, [runId, rowId]);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      notifyChanged(runId);
      onChanged();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That did not work. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function loadPattern(detail: RowDetail) {
    const page = await listRows(runId, {
      type: "INVOICE_NO_FORMAT",
      supplier: detail.supplier_gstin ?? "",
      page_size: 500,
    });
    setPattern(page.items.filter((r) => r.supplier_gstin === detail.supplier_gstin));
  }

  if (!row) {
    return (
      <aside className="drawer" aria-label="Row details">
        <button type="button" className="drawer__close" onClick={onClose}>
          Close
        </button>
        {error ? <p className="error">{error}</p> : <p className="muted">Loading…</p>}
      </aside>
    );
  }

  const portalSide = row.portal.length > 0 ? row.portal : row.candidates;
  const unmatched = ["MISSING_ON_PORTAL", "MISSING_IN_BOOKS", "CN_MISSING_ON_PORTAL", "CN_MISSING_IN_BOOKS",
    "POSSIBLE_TYPO", "AMBIGUOUS"].includes(row.type); // prettier-ignore
  const paired = !unmatched && row.status !== "GREY";
  const selectable = [
    ...row.books,
    ...row.portal,
    ...row.candidates,
    ...candidates.flatMap((c) => [...c.books, ...c.portal]),
  ];

  return (
    <aside className="drawer" aria-label="Row details">
      <header className="drawer__header">
        <div>
          <StatusChip status={row.status} /> <strong>{label(TYPE_LABELS, row.type)}</strong>
          <div className="small">
            {row.supplier_name} · {row.supplier_gstin}
          </div>
        </div>
        <button type="button" className="drawer__close" onClick={onClose}>
          Close
        </button>
      </header>

      {row.suggestion && (
        <section className="card">
          <p>{row.suggestion.explanation}</p>
          <p>
            <strong>Suggested: {label(ACTION_LABELS, row.suggestion.suggested_action)}.</strong> {row.suggestion.reason}
          </p>
          {row.suggestion.supplier_action_needed && (
            <p className="muted">Supplier needs to: {row.suggestion.supplier_action_needed}</p>
          )}
          <p className="small">{suggestionSource(row.suggestion)}</p>
          <div className="drawer__ai">
            {aiEnabled && !readOnly && (row.status === "AMBER" || row.status === "RED") && (
              <button
                type="button"
                className="button--secondary"
                disabled={aiBusy}
                onClick={() => {
                  setAiBusy(true);
                  setError(null);
                  retryAi(runId, row.id)
                    .then((updated) => {
                      setRow((current) => (current ? { ...current, suggestion: updated.suggestion } : current));
                      setFeedbackSent(false);
                      onChanged();
                    })
                    .catch((err: unknown) =>
                      setError(err instanceof ApiError ? err.message : "AI could not explain this row now."),
                    )
                    .finally(() => setAiBusy(false));
                }}
              >
                {aiBusy ? "Asking AI…" : "Retry AI"}
              </button>
            )}
            {row.suggestion.source === "AI" &&
              (feedbackSent ? (
                <span className="small">Thanks, noted.</span>
              ) : (
                <button
                  type="button"
                  className="button--secondary"
                  onClick={() => {
                    sendFeedback(row.suggestion!.id)
                      .then(() => setFeedbackSent(true))
                      .catch(() => setError("Could not send feedback."));
                  }}
                >
                  Not helpful
                </button>
              ))}
          </div>
        </section>
      )}

      <table className="table compare">
        <thead>
          <tr>
            <th />
            <th>Your books</th>
            <th>
              {row.portal.length > 0 ? "Portal" : row.candidates.length > 0 ? "Possible portal matches" : "Portal"}
            </th>
            <th>Difference</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Invoice no.</td>
            <td>{row.books.map((i) => i.invoice_no_raw).join(", ") || "—"}</td>
            <td>{portalSide.map((i) => i.invoice_no_raw).join(", ") || "—"}</td>
            <td />
          </tr>
          <tr>
            <td>Date</td>
            <td>{row.books.map((i) => formatDate(i.invoice_date)).join(", ") || "—"}</td>
            <td>{portalSide.map((i) => formatDate(i.invoice_date)).join(", ") || "—"}</td>
            <td />
          </tr>
          <tr>
            <td>GSTIN</td>
            <td>{[...new Set(row.books.map((i) => i.supplier_gstin))].join(", ") || "—"}</td>
            <td>{[...new Set(portalSide.map((i) => i.supplier_gstin))].join(", ") || "—"}</td>
            <td />
          </tr>
          {HEADS.map((head) => {
            const b = row.books.length ? total(row.books, head) : null;
            const p = row.portal.length ? total(row.portal, head) : null;
            const diff = b !== null && p !== null ? b - p : null;
            return (
              <tr key={head} className={diff !== null && Math.abs(diff) > 10 ? "compare--diff" : undefined}>
                <td>{HEAD_LABELS[head]}</td>
                <td className="num">{b === null ? "—" : formatMoney(b)}</td>
                <td className="num">{p === null ? "—" : formatMoney(p)}</td>
                <td className="num">{diff ? formatMoney(diff) : ""}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {row.books.length > 1 && <p className="small">{row.books.length} entries in your books are shown together.</p>}

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {row.deadline && (
        <p className="notice" role="note">
          <strong>Claim deadline {row.deadline.days_left < 0 ? "passed" : "near"}:</strong> ITC on this invoice can be
          claimed until {formatDate(row.deadline.deadline)}
          {row.deadline.days_left >= 0 ? ` (${row.deadline.days_left} days left)` : ""}. Decide it soon.
        </p>
      )}
      {readOnly && <p className="muted">This month is locked; the row cannot be changed.</p>}

      <section className="drawer__actions">
        {onRemind && row.can_remind && row.supplier_gstin && (
          <div className="card">
            <p>
              <strong>The supplier needs to act on this.</strong>{" "}
              {row.reminder
                ? `A reminder was ${row.reminder.status === "COPIED" ? "sent" : "drafted"} on ${formatDate(row.reminder.created_at)}.`
                : "Ask them with a WhatsApp message or email."}
            </p>
            <div className="toolbar">
              {row.reminder && (
                <button type="button" onClick={() => onRemind({ messageId: row.reminder!.id })}>
                  Open reminder
                </button>
              )}
              <button
                type="button"
                className={row.reminder ? "button--secondary" : undefined}
                onClick={() => onRemind({ rowIds: [row.id] })}
              >
                {row.reminder ? "New reminder for this invoice" : "Remind supplier"}
              </button>
              <button
                type="button"
                className="button--secondary"
                onClick={() => onRemind({ supplierGstin: row.supplier_gstin! })}
              >
                Remind about all open issues from this supplier
              </button>
            </div>
          </div>
        )}

        {!readOnly && row.hint && (
          <div className="card">
            <p>
              <strong>{label(HINT_LABELS, row.hint.hint_type)}.</strong> Is it the same invoice?
            </p>
            <button
              type="button"
              disabled={busy}
              onClick={() => void run(() => resolveHint(runId, row.hint!.id, true))}
            >
              Yes, match them
            </button>{" "}
            <button
              type="button"
              className="button--secondary"
              disabled={busy}
              onClick={() => void run(() => resolveHint(runId, row.hint!.id, false))}
            >
              No, they are different
            </button>
          </div>
        )}

        {!readOnly && paired && (
          <button
            type="button"
            className="button--secondary"
            disabled={busy}
            onClick={() => void run(() => unpairRow(runId, row.id))}
          >
            Unpair (these are not the same invoice)
          </button>
        )}

        {!readOnly && row.type === "INVOICE_NO_FORMAT" && (
          <div className="card">
            {pattern === null ? (
              <button type="button" className="button--secondary" onClick={() => void loadPattern(row)}>
                Accept all format-only rows from this supplier…
              </button>
            ) : (
              <>
                <p>
                  Accept these {pattern.length} invoices from {row.supplier_name}?
                </p>
                <ul>
                  {pattern.map((r) => (
                    <li key={r.id}>
                      {r.books.map((i) => i.invoice_no_raw).join(", ")} ={" "}
                      {r.portal.map((i) => i.invoice_no_raw).join(", ")}
                    </li>
                  ))}
                </ul>
                <button
                  type="button"
                  disabled={busy || pattern.length < 2}
                  onClick={() => void run(() => decide(runId, pattern, "ACCEPT", undefined, true))}
                >
                  Accept all {pattern.length}
                </button>
              </>
            )}
          </div>
        )}

        {!readOnly && unmatched && row.status !== "GREY" && selectable.length > 1 && (
          <div className="card">
            <p>
              <strong>Match by hand.</strong> Tick one portal record and the matching invoice(s) from your books.
            </p>
            <ul className="pick">
              {selectable.map((inv) => (
                <li key={inv.id}>
                  <label className="checkbox">
                    <input
                      type="checkbox"
                      checked={chosen.includes(inv.id)}
                      onChange={(e) =>
                        setChosen((ids) => (e.target.checked ? [...ids, inv.id] : ids.filter((i) => i !== inv.id)))
                      }
                    />
                    {inv.side === "BOOKS" ? "Books" : "Portal"}: {inv.invoice_no_raw} · {formatDate(inv.invoice_date)} ·{" "}
                    {formatMoney(inv.total_tax)} tax · {inv.supplier_gstin}
                  </label>
                </li>
              ))}
            </ul>
            <label>
              Note (required)
              <input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
            </label>
            <button
              type="button"
              disabled={busy || !note.trim() || chosen.length < 2}
              onClick={() => void run(() => pairInvoices(runId, row.id, chosen, note.trim()))}
            >
              Match selected
            </button>
          </div>
        )}
      </section>

      {row.decision_history.filter(Boolean).length > 0 && (
        <section>
          <h3>Decision history</h3>
          <ul className="small">
            {row.decision_history.filter(Boolean).map((d) => (
              <li key={d!.id}>
                {label(ACTION_LABELS, d!.action)} by {d!.decided_by} on {formatDate(d!.decided_at)}
                {d!.kind !== "SINGLE" && ` (${d!.kind.toLowerCase()})`}
                {d!.after_unlock && " · after unlock"}
                {d!.note && ` · "${d!.note}"`}
              </li>
            ))}
          </ul>
        </section>
      )}

      {activity && activity.length > 0 && (
        <section>
          <h3>Activity</h3>
          <ul className="activity">
            {activity.map((event) => (
              <li key={event.id}>
                {formatDateTime(event.created_at)} · {label(EVENT_LABELS, event.event_type)}
                {event.actor && ` by ${event.actor}`}
                {typeof event.payload.action === "string" && `: ${label(ACTION_LABELS, event.payload.action)}`}
                {typeof event.payload.model === "string" && ` (${event.payload.model})`}
              </li>
            ))}
          </ul>
        </section>
      )}
    </aside>
  );
}
