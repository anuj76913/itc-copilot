import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { ApiError } from "../api/client";
import { getAiReview, getMetrics, type AiReview, type Metrics } from "../api/metrics";
import { formatDateTime, formatMoney } from "../format";
import { label, TYPE_LABELS } from "../labels";

type Range = "30" | "90" | "all";
const RANGES: { value: Range; text: string }[] = [
  { value: "30", text: "Last 30 days" },
  { value: "90", text: "Last 90 days" },
  { value: "all", text: "All time" },
];

const AI_LABELS: Record<string, string> = {
  attempted_rows: "Rows sent to AI",
  ai_explained: "Explained by AI",
  template_fallback_rate: "Fell back to rule-based text",
  guardrail_override_rate: "AI action replaced by the rules",
  number_check_failures: "Rejected for invented numbers",
  secondary_model_rate: "Answered by the backup model",
  rate_limited_calls: "Rate-limited calls",
  daily_limit_pauses: "Paused at the daily limit",
  not_helpful_rate: "Marked not helpful",
  cache_reuse_rate: "Reused from cache",
  prompt_cache_hit_rate: "Prompt tokens served from Groq's cache",
  tokens_per_run: "Tokens per month",
  latency_ms_mean: "Average answer time (ms)",
};
const REVIEW_LABELS: Record<string, string> = {
  runs: "Months started",
  matched_runs: "Months matched",
  sanity_warning_rate: "Matched with a 'many unmatched' warning",
  hints_confirmed: "Hints confirmed",
  hints_dismissed: "Hints dismissed",
  hint_confirm_rate: "Hint confirm rate",
  manual_pairs: "Matched by hand",
  unpairs: "Unpaired",
  carried_forward_items: "Invoices carried forward",
  carry_forward_match_rate: "Carry-forward match rate",
  unlocks: "Months unlocked",
};
const RATE_KEYS = /_rate$/;

function since(days: number | null): string | null {
  if (days === null) return null;
  return new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10);
}

function percent(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${Math.round(value * 100)}%`;
}

function show(key: string, value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (RATE_KEYS.test(key) && typeof value === "number") return percent(value);
  if (typeof value === "object")
    return (
      Object.entries(value)
        .map(([k, v]) => `${k}: ${v}`)
        .join(", ") || "none"
    );
  return typeof value === "number" ? value.toLocaleString("en-IN") : String(value);
}

/** A headline figure with its target: state shown by icon and words, not colour alone. */
function Tile(props: { title: string; value: string; detail: string; met?: boolean | null; target?: string }) {
  return (
    <div className="tile">
      <span className="tile__title">{props.title}</span>
      <span className="tile__value">{props.value}</span>
      {props.target && (
        <span className="tile__target">
          {props.target}
          {props.met === true && <span className="status-flag status-flag--good"> ✓ Target met</span>}
          {props.met === false && <span className="status-flag status-flag--warning"> ! Not met yet</span>}
        </span>
      )}
      <span className="small">{props.detail}</span>
    </div>
  );
}

function KeyValues({
  caption,
  data,
  labels,
}: {
  caption: string;
  data: Record<string, unknown>;
  labels: Record<string, string>;
}) {
  const keys = Object.keys(labels).filter((k) => k in data);
  if (keys.length === 0) return <p className="muted">No data yet.</p>;
  return (
    <table className="table kv">
      <caption>{caption}</caption>
      <tbody>
        {keys.map((key) => (
          <tr key={key}>
            <th scope="row">{labels[key]}</th>
            <td className="num">{show(key, data[key])}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Pilot dashboard (arch 12): success metrics, operations and the weekly AI review. Admins only. */
export function InsightsPage() {
  const [range, setRange] = useState<Range>("90");
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [review, setReview] = useState<AiReview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getMetrics(since(range === "all" ? null : Number(range)), controller.signal)
      .then((m) => {
        setMetrics(m);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(err instanceof ApiError ? err.message : "Could not load the figures.");
      });
    return () => controller.abort();
  }, [range]);

  useEffect(() => {
    const controller = new AbortController();
    getAiReview(since(7), controller.signal)
      .then(setReview)
      .catch(() => setReview(null));
    return () => controller.abort();
  }, []);

  if (error) {
    return (
      <section>
        <h1>Insights</h1>
        <p className="error" role="alert">
          {error}
        </p>
      </section>
    );
  }
  if (!metrics) return <p className="muted">Loading…</p>;

  const timing = metrics.time_to_reconcile;
  const followed = metrics.suggestions_followed;
  const recovered = metrics.recovered_after_reminders;
  const minutes = timing.median_active_review_minutes;
  const aiRate = followed.ai.followed_rate ?? null;
  const carried = metrics.review.carry_forward_match_rate as number | null | undefined;

  return (
    <section>
      <h1>Insights</h1>
      <div className="tabs" role="group" aria-label="Period">
        {RANGES.map((r) => (
          <button
            key={r.value}
            type="button"
            className={range === r.value ? "tab tab--active" : "tab"}
            aria-pressed={range === r.value}
            onClick={() => setRange(r.value)}
          >
            {r.text}
          </button>
        ))}
      </div>

      <div className="tiles">
        <Tile
          title="Review time per month (median)"
          value={minutes === null ? "—" : `${minutes} min`}
          target="Target: under 60 minutes."
          met={minutes === null ? null : minutes <= 60}
          detail={`${timing.locked_runs} locked month(s); ${timing.runs_under_60_minutes} under an hour.`}
        />
        <Tile
          title="AI suggestions followed"
          value={percent(aiRate)}
          target="Target: over 80%."
          met={aiRate === null ? null : aiRate > 0.8}
          detail={
            followed.ai.decided
              ? `${followed.ai.decided} decided row(s) explained by AI; ${percent(followed.followed_rate)} of all decided rows.`
              : "No decided rows explained by AI yet."
          }
        />
        <Tile
          title="ITC recovered after reminders"
          value={formatMoney(recovered.total_tax ?? "0")}
          detail={`${recovered.reminders_sent ?? 0} reminder(s) sent; ${formatMoney(recovered.same_month_tax)} fixed the same month, ${formatMoney(recovered.later_month_tax)} in later months.`}
        />
        <Tile
          title="Carried invoices later found"
          value={percent(carried)}
          detail={`${show("n", metrics.review.carried_forward_items)} invoice(s) carried forward.`}
        />
      </div>

      <h2>Months</h2>
      {timing.per_run.length === 0 ? (
        <p className="muted">No months in this period.</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Month</th>
              <th>Version</th>
              <th className="num">Active review (min)</th>
              <th className="num">Start to lock (hours)</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {timing.per_run.map((run) => (
              <tr key={run.run_id}>
                <td>
                  <Link to={`/runs/${run.run_id}/reconciliation`}>{run.period}</Link>
                </td>
                <td>{run.version}</td>
                <td className="num">{run.active_review_minutes}</td>
                <td className="num">{run.elapsed_hours ?? "—"}</td>
                <td>{run.locked ? "Locked" : "Open"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <div className="columns">
        <KeyValues caption="AI" data={metrics.ai} labels={AI_LABELS} />
        <KeyValues caption="Review" data={metrics.review} labels={REVIEW_LABELS} />
        <KeyValues
          caption="Uploaded files (limits: 25 MB, 50,000 rows)"
          data={metrics.files}
          labels={{ files: "Files", largest_mb: "Largest (MB)", most_rows: "Most rows", formats: "Formats" }}
        />
      </div>

      <h2>This week&apos;s AI review</h2>
      {!review ? (
        <p className="muted">Not available.</p>
      ) : (
        <>
          <p className="small">
            Since {review.since}: {review.not_helpful.length} marked not helpful, {review.guardrail_overrides.length}{" "}
            replaced by the rules, {review.fallbacks.count} fell back to rule-based text
            {review.fallbacks.count > 0 && ` (${show("reasons", review.fallbacks.by_reason)})`}.
          </p>
          {review.not_helpful.length > 0 && (
            <table className="table">
              <caption>Marked not helpful</caption>
              <thead>
                <tr>
                  <th>Row</th>
                  <th>Type</th>
                  <th>Explanation</th>
                  <th>Comment</th>
                  <th>By</th>
                </tr>
              </thead>
              <tbody>
                {review.not_helpful.map((item) => (
                  <tr key={`${item.suggestion_id}-${item.flagged_at}`}>
                    <td>
                      <Link to={`/runs/${item.run_id}/reconciliation`}>Row {item.row_id}</Link>
                    </td>
                    <td>{label(TYPE_LABELS, item.type)}</td>
                    <td>{item.explanation}</td>
                    <td>{item.comment ?? "—"}</td>
                    <td>
                      {item.flagged_by}
                      <div className="small">{formatDateTime(item.flagged_at)}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
      <p className="small">
        Figures use draft definitions (architecture section 12). Generated {formatDateTime(metrics.generated_at)}.
      </p>
    </section>
  );
}
