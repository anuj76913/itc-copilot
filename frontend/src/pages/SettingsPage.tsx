import { useEffect, useState, type FormEvent } from "react";

import { ApiError } from "../api/client";
import { getOrganisation, updateOrganisation, type Organisation } from "../api/metrics";
import { AutoImportSettings } from "../components/AutoImportSettings";
import { useSession } from "../components/Session";

/** Organisation settings and the AI disclosure (Phase 7 pilot onboarding). */
export function SettingsPage() {
  const me = useSession();
  const [org, setOrg] = useState<Organisation | null>(null);
  const [name, setName] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getOrganisation(controller.signal)
      .then((loaded) => {
        setOrg(loaded);
        setName(loaded.name);
      })
      .catch(() => {});
    return () => controller.abort();
  }, []);

  async function save(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    try {
      const saved = await updateOrganisation(name.trim());
      setOrg(saved);
      setMessage("Saved. New supplier reminders use this name.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save.");
    }
  }

  const isAdmin = me?.role === "ADMIN";
  return (
    <section>
      <h1>Settings</h1>
      <form className="card form" onSubmit={(e) => void save(e)} aria-label="Organisation">
        <h2>Organisation</h2>
        <label>
          Business name (shown to suppliers in reminders)
          <input value={name} maxLength={200} disabled={!isAdmin} onChange={(e) => setName(e.target.value)} />
        </label>
        {isAdmin && (
          <button type="submit" disabled={name.trim().length < 2 || name.trim() === org?.name}>
            Save
          </button>
        )}
        {!isAdmin && me && <p className="small">Only an admin can change this.</p>}
        {org && org.buyer_gstins.length > 0 && <p className="small">GSTINs: {org.buyer_gstins.join(", ")}</p>}
        {message && (
          <p className="good" role="status">
            {message}
          </p>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </form>

      {isAdmin && <AutoImportSettings />}

      <section className="card" aria-label="How AI is used">
        <h2>How AI is used</h2>
        <p>
          When AI explanations are switched on, the facts of each row that needs review are sent to a third-party AI
          provider (Groq) to write a plain-English explanation and to draft supplier reminders: supplier names and
          GSTINs, invoice numbers, dates, amounts and the portal&apos;s flags. Your files, bank details, addresses and
          user details are never sent.
        </p>
        <p>
          The AI never decides: the suggested action always comes from fixed rules, every number in its text is checked
          against your data, and you make every decision. Without AI, rule-based explanations are shown instead.
        </p>
      </section>
    </section>
  );
}
