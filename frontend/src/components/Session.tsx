import { createContext, useContext, useEffect, useState, type FormEvent, type ReactNode } from "react";

import { getMe, signIn, type Me } from "../api/auth";
import { ApiError, SIGNED_OUT_EVENT } from "../api/client";

const SessionContext = createContext<Me | null>(null);

/** The signed-in user, or null while unknown (or on servers without sign-in checks). */
export function useSession(): Me | null {
  return useContext(SessionContext);
}

/**
 * Shows the app at once and asks for sign-in only when the server says so (401).
 * The server enforces access; this only decides what to show (SEC-04).
 */
export function SessionGate({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [signedOut, setSignedOut] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    getMe(controller.signal)
      .then(setMe)
      .catch(() => {}); // 401 arrives as the signed-out event; anything else: keep going
    const onSignedOut = () => {
      setMe(null);
      setSignedOut(true);
    };
    window.addEventListener(SIGNED_OUT_EVENT, onSignedOut);
    return () => {
      controller.abort();
      window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut);
    };
  }, []);

  if (signedOut) {
    return (
      <SignInPage
        onSignedIn={(user) => {
          setMe(user);
          setSignedOut(false);
        }}
      />
    );
  }
  return <SessionContext.Provider value={me}>{children}</SessionContext.Provider>;
}

function SignInPage({ onSignedIn }: { onSignedIn: (me: Me) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onSignedIn(await signIn(email.trim(), password));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not sign in.");
    } finally {
      setBusy(false);
      setPassword("");
    }
  }

  return (
    <main className="signin">
      <form className="card signin__form" onSubmit={(e) => void submit(e)} aria-label="Sign in">
        <h1>ITC Copilot</h1>
        <p className="muted">Sign in to continue.</p>
        <label>
          E-mail
          <input
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </main>
  );
}
