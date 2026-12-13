import { useEffect, useState, type FormEvent } from "react";

import { ApiError } from "../api/client";
import {
  createImportToken,
  listImportTokens,
  revokeImportToken,
  type ImportToken,
  type NewImportToken,
} from "../api/importTokens";
import { formatDateTime } from "../format";

/** Import tokens for the pickup agent that sends Tally / SAP exports (Phase 8). Admins only. */
export function AutoImportSettings() {
  const [tokens, setTokens] = useState<ImportToken[]>([]);
  const [name, setName] = useState("");
  const [created, setCreated] = useState<NewImportToken | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    listImportTokens(controller.signal)
      .then(setTokens)
      .catch(() => setTokens([]));
    return () => controller.abort();
  }, [version]);

  async function create(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      setCreated(await createImportToken(name.trim()));
      setCopied(false);
      setName("");
      setVersion((v) => v + 1);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create the token.");
    }
  }

  async function revoke(token: ImportToken) {
    setError(null);
    try {
      await revokeImportToken(token.id);
      if (created?.id === token.id) setCreated(null);
      setVersion((v) => v + 1);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not revoke the token.");
    }
  }

  const origin = window.location.origin;
  return (
    <section className="card" aria-label="Automatic import">
      <h2>Automatic import (Tally / SAP)</h2>
      <p>
        The ITC Copilot agent runs on the computer with Tally or your export folder and sends each month&apos;s Purchase
        Register and GSTR-2B here. Files go into the right month, and matching runs when both are in. Give each computer
        its own token.
      </p>
      <form className="form" onSubmit={(e) => void create(e)}>
        <label>
          Name of the computer or job
          <input value={name} maxLength={100} placeholder="Accounts PC" onChange={(e) => setName(e.target.value)} />
        </label>
        <button type="submit" disabled={name.trim().length < 2}>
          Create token
        </button>
      </form>

      {created && (
        <div className="notice" role="status">
          <p>
            <strong>Copy this token now; it is not shown again.</strong>
          </p>
          <p>
            <code className="token">{created.token}</code>{" "}
            <button
              type="button"
              className="button--secondary"
              onClick={() => {
                void navigator.clipboard
                  .writeText(created.token)
                  .then(() => setCopied(true))
                  .catch(() => setError("Could not copy. Select the token and copy it yourself."));
              }}
            >
              {copied ? "Copied" : "Copy"}
            </button>
          </p>
          <p className="small">On that computer (Windows), then schedule the last command daily:</p>
          <pre className="commands">
            {`set ITC_URL=${origin}
set ITC_TOKEN=<the token>
python itc_agent.py ping
python itc_agent.py watch "D:\\Exports" --gstin <your GSTIN> --match --once
python itc_agent.py tally --gstin <your GSTIN> --period 2026-11 --match`}
          </pre>
        </div>
      )}

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {tokens.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Token starts with</th>
              <th>Created</th>
              <th>Last used</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {tokens.map((token) => (
              <tr key={token.id}>
                <td>{token.name}</td>
                <td>
                  <code>{token.prefix}…</code>
                </td>
                <td>
                  {formatDateTime(token.created_at)}
                  {token.created_by && <div className="small">by {token.created_by}</div>}
                </td>
                <td>{token.last_used_at ? formatDateTime(token.last_used_at) : "Never"}</td>
                <td>
                  {token.revoked_at ? (
                    <span className="small">Revoked {formatDateTime(token.revoked_at)}</span>
                  ) : (
                    <button type="button" className="button--secondary" onClick={() => void revoke(token)}>
                      Revoke
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
