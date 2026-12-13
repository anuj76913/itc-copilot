import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { ApiError } from "../api/client";
import { createRun, listRuns, type Run } from "../api/imports";
import { SampleData } from "../components/SampleData";
import { formatPeriod } from "../labels";

function previousMonth(today = new Date()): string {
  const d = new Date(today.getFullYear(), today.getMonth() - 1, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function currentMonth(today = new Date()): string {
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}`;
}

/** Start a reconciliation for a month, or open an earlier one. */
export function ImportPage() {
  const navigate = useNavigate();
  const [runs, setRuns] = useState<Run[]>([]);
  const [period, setPeriod] = useState(previousMonth());
  const [gstin, setGstin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    listRuns(controller.signal)
      .then((all) => {
        setRuns(all);
        if (all[0]) setGstin((g) => g || all[0]!.buyer_gstin);
      })
      .catch(() => {
        /* list is optional; the footer shows if the server is down */
      });
    return () => controller.abort();
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const run = await createRun(period, gstin);
      navigate(`/runs/${run.id}/import`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start the reconciliation.");
      setBusy(false);
    }
  }

  return (
    <section>
      <h1>Import</h1>
      <SampleData />
      <form className="card form" onSubmit={(e) => void submit(e)} aria-label="New reconciliation">
        <h2>Start a reconciliation</h2>
        <label>
          Month
          <input
            type="month"
            required
            max={currentMonth()}
            value={period}
            onChange={(e) => setPeriod(e.target.value)}
          />
        </label>
        <label>
          Your GSTIN
          <input
            required
            placeholder="15-character GSTIN"
            maxLength={20}
            value={gstin}
            onChange={(e) => setGstin(e.target.value.toUpperCase())}
          />
        </label>
        <button type="submit" disabled={busy}>
          {busy ? "Starting…" : "Start"}
        </button>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </form>

      {runs.length > 0 && (
        <div className="card">
          <h2>Earlier reconciliations</h2>
          <table className="table">
            <thead>
              <tr>
                <th>Month</th>
                <th>GSTIN</th>
                <th>Version</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id}>
                  <td>{formatPeriod(run.return_period)}</td>
                  <td>{run.buyer_gstin}</td>
                  <td>{run.version}</td>
                  <td>
                    <Link to={`/runs/${run.id}/import`}>Open</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
