import { useEffect, useState } from "react";

import { ApiError } from "../api/client";
import type { Row } from "../api/matching";
import { decide, notifyChanged, type Action } from "../api/review";
import { ACTION_LABELS, label } from "../labels";

const ACTIONS: Action[] = ["ACCEPT", "PENDING", "REJECT", "DEFER"];
const SHORTCUT: Record<Action, string> = {
  ACCEPT: "A",
  PENDING: "P",
  REJECT: "R",
  DEFER: "D",
};

const NOT_ALLOWED: Record<string, string> = {
  MISSING_ON_PORTAL: "Not on the portal, so it cannot be accepted or rejected",
  CN_MISSING_ON_PORTAL: "The credit note is not on the portal yet",
  DUPLICATE_IN_BOOKS: "An extra copy in your books can only be left unclaimed",
  ITC_NOT_AVAILABLE: "The portal says ITC is not available",
  AMBIGUOUS: "Pick the correct match first (Details)",
  POSSIBLE_TYPO: "Confirm or dismiss the possible match first (Details)",
  NOT_APPLICABLE: "Not part of ITC",
};

type SaveState =
  { kind: "idle" } | { kind: "saving" } | { kind: "saved" } | { kind: "error"; message: string; retry: () => void };

interface Props {
  runId: number;
  row: Row;
  onUpdated: (row: Row) => void;
  /** Keyboard shortcut request from the page: {action, nonce}. */
  shortcut?: { action: Action; nonce: number } | null;
  /** The month is locked: show the decision only (DEC-07). */
  readOnly?: boolean;
}

/** Decision buttons for one row: only allowed actions are enabled; going against the
 * suggestion asks for a note (DEC-03, DEC-04); save state is always visible (UX-02). */
export function DecisionCell({ runId, row, onUpdated, shortcut, readOnly = false }: Props) {
  const [noteFor, setNoteFor] = useState<Action | null>(null);
  const [note, setNote] = useState("");
  const [state, setState] = useState<SaveState>({ kind: "idle" });

  async function save(action: Action, withNote?: string) {
    setState({ kind: "saving" });
    try {
      const result = await decide(runId, [row], action, withNote);
      const updated = result.rows[0];
      if (updated) onUpdated(updated);
      notifyChanged(runId, result.summary);
      setNoteFor(null);
      setNote("");
      setState({ kind: "saved" });
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.code === "ROW_CHANGED"
            ? "Someone else changed this row. Reload the page to see it."
            : err.message
          : "Not saved. Check your connection.";
      setState({
        kind: "error",
        message,
        retry: () => void save(action, withNote),
      });
    }
  }

  function choose(action: Action) {
    if (!row.allowed_actions.includes(action)) return;
    if (action === row.rule_action) void save(action);
    else {
      setNoteFor(action);
      setNote("");
    }
  }

  useEffect(() => {
    if (!shortcut || readOnly) return;
    // Handle the key press outside the render cycle; only a new press (nonce) counts.
    const timer = window.setTimeout(() => choose(shortcut.action), 0);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shortcut?.nonce]);

  const reason = NOT_ALLOWED[row.type] ?? "Not possible for this row";
  const current = row.decision?.action;

  if (readOnly) {
    return (
      <div className="decision">
        <span className="small">
          {row.decision
            ? `${label(ACTION_LABELS, row.decision.action)} by ${row.decision.decided_by ?? "—"}`
            : "Not decided"}
          {row.decision?.note && ` · "${row.decision.note}"`}
        </span>
      </div>
    );
  }

  return (
    <div className="decision">
      <div className="decision__buttons" role="group" aria-label={`Decision for row ${row.id}`}>
        {ACTIONS.map((action) => {
          const allowed = row.allowed_actions.includes(action);
          return (
            <button
              key={action}
              type="button"
              className={`decision__button${current === action ? " decision__button--current" : ""}`}
              disabled={!allowed || state.kind === "saving"}
              aria-pressed={current === action}
              title={allowed ? `${label(ACTION_LABELS, action)} (${SHORTCUT[action]})` : reason}
              onClick={() => choose(action)}
            >
              {label(ACTION_LABELS, action)}
            </button>
          );
        })}
      </div>
      {noteFor && (
        <form
          className="decision__note"
          onSubmit={(e) => {
            e.preventDefault();
            if (note.trim()) void save(noteFor, note.trim());
          }}
        >
          <label>
            Why not &quot;{label(ACTION_LABELS, row.rule_action)}&quot;? (required)
            <input autoFocus value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
          </label>
          <button type="submit" disabled={!note.trim()}>
            Save {label(ACTION_LABELS, noteFor)}
          </button>
          <button type="button" className="button--secondary" onClick={() => setNoteFor(null)}>
            Cancel
          </button>
        </form>
      )}
      <div className="decision__state" aria-live="polite">
        {state.kind === "saving" && <span className="muted">Saving…</span>}
        {state.kind === "saved" && <span className="good">Saved</span>}
        {state.kind === "error" && (
          <span className="bad">
            Not saved: {state.message}{" "}
            <button type="button" className="link" onClick={state.retry}>
              Retry
            </button>
          </span>
        )}
        {state.kind === "idle" && row.decision && (
          <span className="small">
            {label(ACTION_LABELS, row.decision.action)} by {row.decision.decided_by}
            {row.decision.note && ` · "${row.decision.note}"`}
          </span>
        )}
      </div>
    </div>
  );
}
