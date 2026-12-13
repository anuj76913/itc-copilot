import { useEffect, useState } from "react";
import { useMatch } from "react-router-dom";

import { getSummary, type Summary } from "../api/review";
import { formatMoney } from "../format";

/**
 * Always-visible ITC summary (arch 6.8, 10). Follows the run in the URL; refreshes when a
 * decision is made in this tab ("itc:changed") and on server-sent events from other tabs.
 */
export function SummaryPanel() {
  const match = useMatch("/runs/:runId/*");
  const runId = match?.params.runId ? Number(match.params.runId) : null;
  const [summary, setSummary] = useState<Summary | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (runId === null) return;
    const controller = new AbortController();
    getSummary(runId, controller.signal)
      .then(setSummary)
      .catch(() => {
        /* the page shows errors; the panel just stays empty */
      });
    return () => controller.abort();
  }, [runId, version]);

  useEffect(() => {
    if (runId === null) return;
    const onChanged = (event: Event) => {
      const detail = (event as CustomEvent<{ runId: number; summary?: Summary }>).detail;
      if (detail?.runId !== runId) return;
      if (detail.summary) setSummary(detail.summary);
      else setVersion((v) => v + 1);
    };
    window.addEventListener("itc:changed", onChanged);
    let source: EventSource | null = null;
    if (typeof EventSource !== "undefined") {
      source = new EventSource(`/api/runs/${runId}/events`);
      // On (re)connect and on every change, reload: the server state is the truth (PRF-05).
      source.addEventListener("ready", () => setVersion((v) => v + 1));
      source.addEventListener("changed", () => {
        setVersion((v) => v + 1);
        window.dispatchEvent(new CustomEvent("itc:remote-change", { detail: { runId } }));
      });
    }
    return () => {
      window.removeEventListener("itc:changed", onChanged);
      source?.close();
    };
  }, [runId]);

  const shown = runId !== null && summary?.run_id === runId && summary.matched ? summary : null;
  const metrics: { label: string; value: string; hint: string }[] = [
    {
      label: "Total ITC",
      value: shown ? formatMoney(shown.total_itc) : "—",
      hint: "Tax on all invoices in scope",
    },
    {
      label: "Safe to claim",
      value: shown ? formatMoney(shown.safe_to_claim) : "—",
      hint: "Accepted invoices that are on the portal with ITC available",
    },
    {
      label: "At risk",
      value: shown ? formatMoney(shown.at_risk) : "—",
      hint: "Problems and reviews that are open, pending, deferred or rejected",
    },
    {
      label: "Needs action",
      value: shown ? String(shown.needs_action) : "—",
      hint: "Rows still to decide",
    },
    {
      label: "Awaiting supplier",
      value: shown ? String(shown.awaiting_supplier) : "—",
      hint: shown
        ? `Open issues in a supplier reminder: ${formatMoney(shown.awaiting_supplier_tax ?? "0")} of tax`
        : "Open issues in a supplier reminder",
    },
    {
      label: "Claim deadline near",
      value: shown ? String(shown.deadline_near ?? 0) : "—",
      hint: shown
        ? `Previous-year invoices still open near the ITC claim deadline: ${formatMoney(shown.deadline_near_tax ?? "0")} of tax`
        : "Previous-year invoices still open near the ITC claim deadline",
    },
    {
      label: "Not applicable",
      value: shown ? String(shown.not_applicable) : "—",
      hint: "No ITC on these rows",
    },
  ];

  // The figures belong to one month: no month open, no panel.
  if (runId === null) return null;
  return (
    <section className="summary" aria-label="ITC summary">
      {metrics.map((metric) => (
        <div className="summary__item" key={metric.label} title={metric.hint}>
          <span className="summary__label">{metric.label}</span>
          <span className="summary__value">{metric.value}</span>
        </div>
      ))}
    </section>
  );
}
