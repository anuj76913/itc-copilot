import { useEffect, useState } from "react";

import { ApiError } from "../api/client";
import { getHealth, type Health } from "../api/health";

type State = { kind: "loading" } | { kind: "ok"; health: Health } | { kind: "error"; message: string };

export function BackendStatus() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    getHealth(controller.signal)
      .then((health) => setState({ kind: "ok", health }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        const message = error instanceof ApiError ? error.message : "Unknown error";
        setState({ kind: "error", message });
      });
    return () => controller.abort();
  }, []);

  if (state.kind === "loading") {
    return <span className="status status--muted">Checking server…</span>;
  }
  if (state.kind === "error") {
    return <span className="status status--bad">Server not reachable: {state.message}</span>;
  }
  const { health } = state;
  const healthy = health.status === "ok";
  return (
    <span className={`status ${healthy ? "status--good" : "status--bad"}`}>
      {healthy ? "Server OK" : "Server degraded"} · v{health.version} · {health.environment}
      {health.database !== "ok" && " · database unreachable"}
    </span>
  );
}
