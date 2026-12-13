import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { ApiError } from "../api/client";
import { listSamples, loadSample, type SampleSet } from "../api/samples";
import { formatPeriod } from "../labels";

function size(bytes: number): string {
  return bytes < 1024 ? `${bytes} B` : `${(bytes / 1024).toFixed(1)} KB`;
}

/** Synthetic sample data: load a sample month in one click, or download the files and upload
 * them yourself. Shown when the server offers samples (not in production by default). */
export function SampleData() {
  const navigate = useNavigate();
  const [sets, setSets] = useState<SampleSet[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    listSamples(controller.signal)
      .then((body) => setSets(body.enabled ? body.sets : []))
      .catch(() => setSets([]));
    return () => controller.abort();
  }, []);

  if (sets.length === 0) return null;

  async function load(id: string) {
    setBusy(id);
    setError(null);
    try {
      const result = await loadSample(id);
      navigate(`/runs/${result.open_run_id}/reconciliation`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the sample.");
      setBusy(null);
    }
  }

  return (
    <section className="card samples" aria-label="Sample data">
      <h2>Try it with sample data</h2>
      <p className="muted">
        Synthetic files (no real businesses). Load a sample in one click, or download the files, start the month below
        and upload them yourself.
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="samples__grid">
        {sets.map((set) => (
          <article className="samples__set" key={set.id} aria-label={set.title}>
            <h3>{set.title}</h3>
            <p className="small">{set.description}</p>
            <p className="small">
              {set.periods.map(formatPeriod).join(" and ")} · GSTIN {set.buyer_gstin}
            </p>
            <ul className="samples__files">
              {set.files.map((file) => (
                <li key={file.url}>
                  <a href={file.url} download={file.name}>
                    {file.name}
                  </a>{" "}
                  <span className="small">
                    {file.kind === "GSTR2B" ? "GSTR-2B" : "Purchase Register"} · {size(file.size_bytes)}
                  </span>
                </li>
              ))}
            </ul>
            <button type="button" disabled={busy !== null} onClick={() => void load(set.id)}>
              {busy === set.id ? "Loading…" : "Load this sample"}
            </button>
          </article>
        ))}
      </div>
    </section>
  );
}
