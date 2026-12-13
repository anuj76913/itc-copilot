import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";

import { getAiStatus, startAi, type AiStatus } from "../api/ai";
import { ApiError } from "../api/client";
import {
  continueAfterWarning,
  getMatchStatus,
  listRows,
  startMatching,
  type MatchStatus,
  type Row,
  type RowFilters,
  type RowPage,
} from "../api/matching";
import { acceptAllGreen, getSummary, notifyChanged, undoLastBulk, type Action, type Summary } from "../api/review";
import { getRun, type Run } from "../api/imports";
import {
  exportUrl,
  getLockPreview,
  getOpenItems,
  getReusable,
  lockRun,
  reuseDecisions,
  unlockRun,
  type LockPreview,
  type OpenItem,
} from "../api/periods";
import { draftReminder, type ReminderTarget } from "../api/reminders";
import { ReminderDrawer } from "../components/ReminderDrawer";
import { RowDrawer } from "../components/RowDrawer";
import { RowsGrid } from "../components/RowsGrid";
import { useSession } from "../components/Session";
import { formatDate, formatDateTime, formatMoney } from "../format";
import { label, STATUS_LABELS, TYPE_LABELS } from "../labels";

type Tab = "ALL" | "RED" | "AMBER" | "GREEN" | "GREY";
const TABS: Tab[] = ["ALL", "RED", "AMBER", "GREEN", "GREY"];
const TAB_FILTERS: Record<Tab, RowFilters> = {
  ALL: {},
  RED: { status: "RED" },
  AMBER: { status: "AMBER" },
  GREEN: { status: "GREEN" },
  GREY: { status: "GREY" },
};
const PAGE_SIZE = 50;
const KEY_ACTIONS: Record<string, Action> = {
  a: "ACCEPT",
  r: "REJECT",
  p: "PENDING",
  d: "DEFER",
};

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable;
}

/** Steps 2-3 of the flow: classified rows, decisions and corrections (Phases 2-3). */
export function RunReconciliationPage() {
  const runId = Number(useParams().runId);
  const [match, setMatch] = useState<MatchStatus | null>(null);
  const [page, setPage] = useState<RowPage | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [tab, setTab] = useState<Tab>("ALL");
  const [filters, setFilters] = useState<RowFilters>({
    page: 1,
    page_size: PAGE_SIZE,
  });
  const [supplierInput, setSupplierInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0);
  const [rowsVersion, setRowsVersion] = useState(0);
  const [openRow, setOpenRow] = useState<number | null>(null);
  const [focused, setFocused] = useState<number | null>(null);
  const [shortcut, setShortcut] = useState<{
    rowId: number;
    action: Action;
    nonce: number;
  } | null>(null);
  const [confirmGreen, setConfirmGreen] = useState(false);
  const [canUndo, setCanUndo] = useState(false);
  const [run, setRun] = useState<Run | null>(null);
  const [lockPreview, setLockPreview] = useState<LockPreview | null>(null);
  const [unlocking, setUnlocking] = useState(false);
  const [unlockReason, setUnlockReason] = useState("");
  const [openItems, setOpenItems] = useState<OpenItem[]>([]);
  const [reusable, setReusable] = useState(0);
  const me = useSession();
  const [ai, setAi] = useState<AiStatus | null>(null);
  const [aiVersion, setAiVersion] = useState(0);
  const [reminderId, setReminderId] = useState<number | null>(null);
  const [quarterly, setQuarterly] = useState<{
    target: ReminderTarget;
    message: string;
  } | null>(null);
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  const reloadRows = useCallback(() => setRowsVersion((v) => v + 1), []);

  // Matching status; poll while a background run is in progress.
  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    const load = () =>
      getMatchStatus(runId, controller.signal)
        .then((status) => {
          setMatch(status);
          if (status.status === "MATCHING") timer = window.setTimeout(() => void load(), 1000);
        })
        .catch((err: unknown) => {
          if (!controller.signal.aborted) setError(err instanceof ApiError ? err.message : "Could not load.");
        });
    void load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [runId, version]);

  // A locked month still shows its rows, read-only (DEC-07).
  const matched = match?.status === "MATCHED" || match?.status === "LOCKED";
  const locked = match?.status === "LOCKED";

  // Month details: version, lock state, carried items and reusable decisions (Phase 6).
  useEffect(() => {
    if (!matched) return;
    const controller = new AbortController();
    getRun(runId, controller.signal)
      .then(setRun)
      .catch(() => {});
    getOpenItems(runId, controller.signal)
      .then(setOpenItems)
      .catch(() => setOpenItems([]));
    getReusable(runId, controller.signal)
      .then((r) => setReusable(r.count))
      .catch(() => setReusable(0));
    return () => controller.abort();
  }, [runId, matched, locked, rowsVersion]);
  useEffect(() => {
    if (!matched) return;
    const controller = new AbortController();
    listRows(runId, { ...filters, ...TAB_FILTERS[tab] }, controller.signal)
      .then((loaded) => {
        setPage(loaded);
        setFocused((current) =>
          current !== null && loaded.items.some((r) => r.id === current) ? current : (loaded.items[0]?.id ?? null),
        );
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(err instanceof ApiError ? err.message : "Could not load rows.");
      });
    getSummary(runId, controller.signal)
      .then(setSummary)
      .catch(() => {});
    return () => controller.abort();
  }, [runId, filters, tab, matched, rowsVersion]);

  // AI progress (Phase 4): poll while explanations are being written; reload rows as they land.
  useEffect(() => {
    if (!matched) return;
    const controller = new AbortController();
    let timer: number | undefined;
    let lastDone = -1;
    const load = () =>
      getAiStatus(runId, controller.signal)
        .then((status) => {
          setAi(status);
          if (lastDone !== -1 && status.done !== lastDone) setRowsVersion((v) => v + 1);
          lastDone = status.done;
          if (status.status === "RUNNING" || status.status === "QUEUED")
            timer = window.setTimeout(() => void load(), 2000);
          else if (lastDone !== -1) setRowsVersion((v) => v + 1);
        })
        .catch(() => {});
    void load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [runId, matched, aiVersion]);

  async function resumeAi() {
    try {
      setAi(await startAi(runId));
      setAiVersion((v) => v + 1);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start AI.");
    }
  }

  // Keep counts and buttons in step with the summary panel and with other tabs.
  useEffect(() => {
    const onChanged = (event: Event) => {
      const detail = (event as CustomEvent<{ runId: number; summary?: Summary }>).detail;
      if (detail?.runId === runId && detail.summary) setSummary(detail.summary);
    };
    const onRemote = (event: Event) => {
      if ((event as CustomEvent<{ runId: number }>).detail?.runId === runId) {
        reloadRows();
        reload(); // the month may have been locked or unlocked elsewhere (DEC-07)
      }
    };
    window.addEventListener("itc:changed", onChanged);
    window.addEventListener("itc:remote-change", onRemote);
    return () => {
      window.removeEventListener("itc:changed", onChanged);
      window.removeEventListener("itc:remote-change", onRemote);
    };
  }, [runId, reloadRows, reload]);

  // Keyboard shortcuts (UX-06): J/K move, A/R/P/D decide; ignored while typing.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (isTyping(event.target) || event.ctrlKey || event.metaKey || event.altKey || !page) return;
      const key = event.key.toLowerCase();
      const items = page.items;
      const index = items.findIndex((r) => r.id === focused);
      if (key === "j" || key === "k") {
        const next = items[Math.min(items.length - 1, Math.max(0, index + (key === "j" ? 1 : -1)))];
        if (next) {
          setFocused(next.id);
          document.getElementById(`row-${next.id}`)?.scrollIntoView?.({ block: "nearest" });
        }
      } else if (key in KEY_ACTIONS && focused !== null) {
        setShortcut((s) => ({
          rowId: focused,
          action: KEY_ACTIONS[key]!,
          nonce: (s?.nonce ?? 0) + 1,
        }));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [page, focused]);

  function rowUpdated(row: Row) {
    setPage((current) =>
      current
        ? {
            ...current,
            items: current.items.map((r) => (r.id === row.id ? row : r)),
          }
        : current,
    );
  }

  async function runMatching() {
    setBusy(true);
    setError(null);
    try {
      setMatch(await startMatching(runId));
      reload();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Matching failed.");
    } finally {
      setBusy(false);
    }
  }

  async function acknowledge() {
    try {
      setMatch(await continueAfterWarning(runId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not continue.");
    }
  }

  async function acceptGreen() {
    if (!summary) return;
    setBusy(true);
    setError(null);
    try {
      const result = await acceptAllGreen(runId, summary.green_to_accept);
      setSummary(result.summary);
      notifyChanged(runId, result.summary);
      setCanUndo(true);
      reloadRows();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not accept.");
      reloadRows();
    } finally {
      setBusy(false);
      setConfirmGreen(false);
    }
  }

  async function undo() {
    setBusy(true);
    try {
      const result = await undoLastBulk(runId);
      setSummary(result.summary);
      notifyChanged(runId, result.summary);
      setCanUndo(false);
      reloadRows();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not undo.");
    } finally {
      setBusy(false);
    }
  }

  /** Draft a supplier reminder (or open an existing one) and show it (Phase 5). */
  async function remind(target: ReminderTarget) {
    setQuarterly(null);
    if ("messageId" in target) {
      setOpenRow(null);
      setReminderId(target.messageId);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const message = await draftReminder(runId, target);
      setOpenRow(null);
      setReminderId(message.id);
      notifyChanged(runId);
      reloadRows();
    } catch (err) {
      if (err instanceof ApiError && err.code === "QUARTERLY_SUPPLIER") {
        setQuarterly({ target, message: err.message });
      } else {
        setError(err instanceof ApiError ? err.message : "Could not draft the reminder.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function openLockDialog() {
    setError(null);
    try {
      setLockPreview(await getLockPreview(runId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not prepare the lock.");
    }
  }

  async function lock(preview: LockPreview) {
    setBusy(true);
    setError(null);
    try {
      const result = await lockRun(runId, preview.undecided > 0);
      setRun(result.run);
      notifyChanged(runId);
      reload();
      reloadRows();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not lock the month.");
    } finally {
      setLockPreview(null);
      setBusy(false);
    }
  }

  async function unlock() {
    setBusy(true);
    setError(null);
    try {
      setRun(await unlockRun(runId, unlockReason.trim()));
      setUnlocking(false);
      setUnlockReason("");
      notifyChanged(runId);
      reload();
      reloadRows();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not unlock the month.");
    } finally {
      setBusy(false);
    }
  }

  async function reuse() {
    setBusy(true);
    try {
      await reuseDecisions(runId);
      setReusable(0);
      notifyChanged(runId);
      reloadRows();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reuse the decisions.");
    } finally {
      setBusy(false);
    }
  }

  function search(event: FormEvent) {
    event.preventDefault();
    setFilters((f) => ({ ...f, supplier: supplierInput.trim(), page: 1 }));
  }

  if (!match)
    return error ? (
      <p className="error" role="alert">
        {error}
      </p>
    ) : (
      <p className="muted">Loading…</p>
    );

  const counts = page?.counts;
  const total = counts ? Object.values(counts).reduce((a, b) => a + b, 0) : 0;
  const tabCount = (t: Tab): number | string => {
    if (t === "ALL") return total;
    return counts?.[t] ?? 0;
  };
  const tabLabel = (t: Tab) => (t === "ALL" ? "All" : label(STATUS_LABELS, t));
  const types = Object.keys(match.stats.by_type ?? {});
  const currentPage = filters.page ?? 1;
  const pages = page ? Math.max(1, Math.ceil(page.total / PAGE_SIZE)) : 1;
  const greenLeft = summary?.green_to_accept ?? 0;
  // A supplier search that shows one supplier with open issues: offer one reminder for all of them.
  const shownSuppliers = new Set(page?.items.map((r) => r.supplier_gstin) ?? []);
  const supplierRow =
    filters.supplier && shownSuppliers.size === 1
      ? page?.items.find((r) => r.can_remind && r.supplier_gstin)
      : undefined;

  return (
    <section>
      <h1>Reconciliation</h1>
      <p>
        <Link to={`/runs/${runId}/import`}>Back to import</Link>
      </p>
      <p className="notice" role="note">
        <strong>Decisions here are not sent to the GST portal.</strong> Take the same actions on IMS. Records you do not
        act on in IMS are treated as accepted.
      </p>
      <p className="disclaimer">
        Not checked here: blocked credits (Section 17(5)), cancelled supplier GSTINs, and the 180-day rule for paying
        suppliers.
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {matched && ai && (ai.status === "RUNNING" || ai.status === "QUEUED") && (
        <p className="notice" aria-live="polite">
          Writing AI explanations… {ai.done} of {ai.total} rows. Rule-based explanations are shown until each one is
          ready; you can start deciding now.
        </p>
      )}
      {matched && ai?.status === "PAUSED" && (
        <div className="notice" role="status">
          <strong>AI explanations paused.</strong> {ai.message}{" "}
          <button type="button" className="button--secondary" onClick={() => void resumeAi()}>
            Try AI again
          </button>
        </div>
      )}
      {matched && ai && (ai.status === "WAITING" || ai.status === "FAILED") && ai.message && (
        <p className="notice">{ai.message}</p>
      )}

      {match.status === "MATCHING" && (
        <div className="card" aria-live="polite">
          <p>Matching invoices… {match.progress}%</p>
          <div className="progress">
            <div className="progress__bar" style={{ width: `${match.progress}%` }} />
          </div>
        </div>
      )}

      {!matched && match.status !== "MATCHING" && (
        <div className="card">
          <p>{match.error ?? "Both files are imported. Match them to see every invoice's status."}</p>
          <button type="button" disabled={busy} onClick={() => void runMatching()}>
            {busy ? "Matching…" : "Run matching"}
          </button>
        </div>
      )}

      {matched && match.sanity_warning && !match.sanity_acknowledged && (
        <div className="dialog-backdrop">
          <div className="dialog" role="alertdialog" aria-labelledby="sanity-title">
            <h2 id="sanity-title">Many invoices did not match</h2>
            <p>{match.sanity_warning.message}</p>
            <div className="dialog__actions">
              <Link className="button--secondary" to={`/runs/${runId}/import`}>
                Go back to import
              </Link>
              <button type="button" onClick={() => void acknowledge()}>
                Continue anyway
              </button>
            </div>
          </div>
        </div>
      )}

      {lockPreview && (
        <div className="dialog-backdrop">
          <div className="dialog" role="alertdialog" aria-labelledby="lock-title">
            <h2 id="lock-title">Lock {run?.return_period ?? "this month"}?</h2>
            <p>Nobody can change decisions or files in a locked month. An admin can unlock it with a reason.</p>
            {lockPreview.undecided > 0 && (
              <p className="bad">
                {lockPreview.undecided} row(s) are still undecided; they will be carried forward as open.
              </p>
            )}
            <p>
              {lockPreview.to_carry_forward} invoice(s) with {formatMoney(lockPreview.to_carry_forward_tax)} of tax are
              still waiting for suppliers and will be checked again next month.
            </p>
            <div className="dialog__actions">
              <button type="button" className="button--secondary" onClick={() => setLockPreview(null)}>
                Cancel
              </button>
              <button type="button" disabled={busy} onClick={() => void lock(lockPreview)}>
                {lockPreview.undecided > 0 ? "Lock anyway" : "Lock month"}
              </button>
            </div>
          </div>
        </div>
      )}

      {unlocking && (
        <div className="dialog-backdrop">
          <div className="dialog" role="alertdialog" aria-labelledby="unlock-title">
            <h2 id="unlock-title">Unlock {run?.return_period ?? "this month"}?</h2>
            <p>Changes made after unlocking are marked in the history.</p>
            <label>
              Reason (required)
              <textarea
                rows={3}
                maxLength={500}
                value={unlockReason}
                onChange={(e) => setUnlockReason(e.target.value)}
              />
            </label>
            <div className="dialog__actions">
              <button type="button" className="button--secondary" onClick={() => setUnlocking(false)}>
                Cancel
              </button>
              <button type="button" disabled={busy || unlockReason.trim().length < 10} onClick={() => void unlock()}>
                Unlock
              </button>
            </div>
          </div>
        </div>
      )}

      {quarterly && (
        <div className="dialog-backdrop">
          <div className="dialog" role="alertdialog" aria-labelledby="quarterly-title">
            <h2 id="quarterly-title">This supplier files quarterly</h2>
            <p>{quarterly.message}</p>
            <div className="dialog__actions">
              <button type="button" className="button--secondary" onClick={() => setQuarterly(null)}>
                Wait for the quarter
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void remind({
                    ...quarterly.target,
                    includeQuarterly: true,
                  } as ReminderTarget)
                }
              >
                Remind anyway
              </button>
            </div>
          </div>
        </div>
      )}

      {confirmGreen && summary && (
        <div className="dialog-backdrop">
          <div className="dialog" role="alertdialog" aria-labelledby="green-title">
            <h2 id="green-title">Accept all matched invoices?</h2>
            <p>
              {summary.green_to_accept} invoice(s) with {formatMoney(summary.green_to_accept_tax)} of tax will be
              accepted. You can undo this.
            </p>
            <div className="dialog__actions">
              <button type="button" className="button--secondary" onClick={() => setConfirmGreen(false)}>
                Cancel
              </button>
              <button type="button" disabled={busy} onClick={() => void acceptGreen()}>
                Accept {summary.green_to_accept}
              </button>
            </div>
          </div>
        </div>
      )}

      {matched && (
        <>
          {(match.stats.unconfirmed_mappings?.length ?? 0) > 0 && (
            <p className="notice">
              Some Purchase Register columns were matched automatically and not yet confirmed.{" "}
              <Link to={`/runs/${runId}/import`}>Check the mapping</Link>.
            </p>
          )}
          <div className="monthbar">
            {run && (
              <span className="small">
                {run.return_period} · version {run.version}
              </span>
            )}
            {locked ? (
              <span className="chip chip--locked" role="status">
                Locked{run?.locked_at ? ` on ${formatDateTime(run.locked_at)}` : ""}
              </span>
            ) : (
              run?.unlocked_at && (
                <span className="small">
                  Unlocked on {formatDateTime(run.unlocked_at)}: {run.unlock_reason}
                </span>
              )
            )}
            <a className="button-link button-link--secondary" href={exportUrl(runId)} download>
              Export to Excel
            </a>
            {!locked && (
              <button type="button" className="button--secondary" disabled={busy} onClick={() => void openLockDialog()}>
                Lock month
              </button>
            )}
            {locked && me?.role === "ADMIN" && (
              <button type="button" className="button--secondary" onClick={() => setUnlocking(true)}>
                Unlock
              </button>
            )}
          </div>
          {locked && (
            <p className="notice" role="note">
              This month is locked. Rows are read-only; supplier reminders can still be sent.
            </p>
          )}
          {!locked && reusable > 0 && (
            <div className="notice" role="status">
              {reusable} decision(s) from the previous version fit rows that have not changed.{" "}
              <button type="button" className="button--secondary" disabled={busy} onClick={() => void reuse()}>
                Reuse them
              </button>
            </div>
          )}
          {openItems.length > 0 && (
            <details className="card">
              <summary>
                Carried from earlier months: {openItems.length} invoice(s),{" "}
                {openItems.filter((i) => i.matched_row_id).length} found on this month&apos;s GSTR-2B
              </summary>
              <table className="table">
                <thead>
                  <tr>
                    <th>From</th>
                    <th>Supplier</th>
                    <th>Invoice no.</th>
                    <th>Date</th>
                    <th className="num">Tax</th>
                    <th>This month</th>
                  </tr>
                </thead>
                <tbody>
                  {openItems.map((item) => (
                    <tr key={item.id}>
                      <td>{item.from_period}</td>
                      <td>{item.supplier_name ?? item.supplier_gstin}</td>
                      <td>{item.invoice_no}</td>
                      <td>{formatDate(item.invoice_date)}</td>
                      <td className="num">{formatMoney(item.total_tax)}</td>
                      <td>
                        {item.matched_row_id ? (
                          <button type="button" className="link" onClick={() => setOpenRow(item.matched_row_id)}>
                            Found: open row
                          </button>
                        ) : (
                          "Still waiting"
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          )}
          <div className="toolbar">
            {!locked && (
              <button
                type="button"
                disabled={busy || greenLeft === 0}
                title={greenLeft === 0 ? "No matched invoices are waiting for a decision" : undefined}
                onClick={() => setConfirmGreen(true)}
              >
                Accept all matched ({greenLeft})
              </button>
            )}
            {!locked && greenLeft === 0 && (
              <span className="small">No matched invoices are waiting for a decision.</span>
            )}
            {!locked && greenLeft > 0 && tab !== "GREEN" && (
              <span className="small">
                {greenLeft} matched invoice(s) are waiting in the{" "}
                <button
                  type="button"
                  className="link"
                  onClick={() => {
                    setTab("GREEN");
                    setFilters((f) => ({ ...f, page: 1 }));
                  }}
                >
                  Matched
                </button>{" "}
                tab.
              </span>
            )}
            {canUndo && !locked && (
              <button type="button" className="button--secondary" disabled={busy} onClick={() => void undo()}>
                Undo last bulk accept
              </button>
            )}
            {supplierRow && (
              <button
                type="button"
                className="button--secondary"
                disabled={busy}
                onClick={() => void remind({ supplierGstin: supplierRow.supplier_gstin! })}
              >
                Remind {supplierRow.supplier_name ?? supplierRow.supplier_gstin} about all open issues
              </button>
            )}
            <span className="small">Keys: J/K move · A accept · P pending · R reject · D don&apos;t claim</span>
          </div>
          <div className="tabs" role="tablist">
            {TABS.map((t) => (
              <button
                key={t}
                type="button"
                role="tab"
                aria-selected={tab === t}
                className={`tab${tab === t ? " tab--active" : ""}`}
                onClick={() => {
                  setTab(t);
                  setFilters((f) => ({ ...f, page: 1 }));
                }}
              >
                {tabLabel(t)} ({tabCount(t)})
              </button>
            ))}
          </div>
          <div className="filters">
            <label>
              Type
              <select
                value={filters.type ?? ""}
                onChange={(e) => setFilters((f) => ({ ...f, type: e.target.value, page: 1 }))}
              >
                <option value="">All types</option>
                {types.map((t) => (
                  <option key={t} value={t}>
                    {label(TYPE_LABELS, t)}
                  </option>
                ))}
              </select>
            </label>
            <form onSubmit={search} className="filters">
              <label>
                Supplier
                <input
                  placeholder="Name or GSTIN"
                  value={supplierInput}
                  onChange={(e) => setSupplierInput(e.target.value)}
                />
              </label>
              <button type="submit">Search</button>
            </form>
          </div>
          {page && (
            <>
              <RowsGrid
                rows={page.items}
                runId={runId}
                focusedId={focused}
                shortcut={shortcut}
                onFocus={setFocused}
                onOpenRow={setOpenRow}
                onUpdated={rowUpdated}
                aiRunning={ai?.status === "RUNNING" || ai?.status === "QUEUED"}
                readOnly={locked}
              />
              <div className="pager">
                <button
                  type="button"
                  disabled={currentPage <= 1}
                  onClick={() => setFilters((f) => ({ ...f, page: currentPage - 1 }))}
                >
                  Previous
                </button>
                <span>
                  Page {currentPage} of {pages} · {page.total} row(s)
                </span>
                <button
                  type="button"
                  disabled={currentPage >= pages}
                  onClick={() => setFilters((f) => ({ ...f, page: currentPage + 1 }))}
                >
                  Next
                </button>
              </div>
            </>
          )}
        </>
      )}

      {openRow !== null && (
        <RowDrawer
          runId={runId}
          rowId={openRow}
          onClose={() => setOpenRow(null)}
          onChanged={reloadRows}
          aiEnabled={Boolean(ai?.enabled)}
          onRemind={(target) => void remind(target)}
          readOnly={locked}
        />
      )}
      {reminderId !== null && (
        <ReminderDrawer messageId={reminderId} onClose={() => setReminderId(null)} onChanged={reloadRows} />
      )}
    </section>
  );
}
