import { useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";

import { ROLE_LABELS, type Role } from "../api/auth";
import { useAuth } from "../auth/AuthContext";
import { startOidcSignIn } from "../auth/oidc";
import { usePageTitle } from "../hooks/usePageTitle";
import { ErrorNotice } from "../ui/ErrorNotice";

export const ROLE_DESCRIPTIONS: Record<Role, string> = {
  viewer: "Open published dashboards, filter them and see how each number is calculated.",
  analyst: "Everything a viewer can do, plus build charts and dashboards, download CSV files and draft new metrics.",
  steward: "Everything an analyst can do, plus review metric versions and make them live.",
  admin: "Everything a steward can do, plus check data connections, Git and the setup checklist.",
};

export function SignInPage() {
  usePageTitle("Sign in");
  const auth = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  if (auth.signedIn && auth.user) return <Navigate to={next} replace />;

  const pick = async (persona: string) => {
    setPending(persona);
    setError(null);
    try {
      await auth.signInWithPersona(persona);
      navigate(next, { replace: true });
    } catch (caught) {
      setError(caught);
    } finally {
      setPending(null);
    }
  };

  const oidc = async () => {
    if (!auth.config?.oidc) return;
    setPending("oidc");
    try {
      await startOidcSignIn(auth.config.oidc, next);
    } catch (caught) {
      setError(caught);
      setPending(null);
    }
  };

  return (
    <main id="main" className="sign-in">
      <h1>Sign in to Caliper</h1>
      <p className="lead">Trusted numbers from your organisation's shared metric definitions.</p>
      {auth.configError ? <ErrorNotice error={auth.configError} onRetry={auth.retryConfig} /> : null}
      {!auth.config && !auth.configError && <p role="status">Loading sign-in options…</p>}
      {error ? <ErrorNotice error={error} /> : null}
      {auth.config?.mode === "oidc" && (
        <button type="button" className="button primary large" onClick={() => void oidc()} disabled={pending !== null}>
          {pending === "oidc" ? "Redirecting…" : "Sign in with your organisation"}
        </button>
      )}
      {auth.config?.mode === "local" && (
        <section aria-labelledby="persona-heading">
          <h2 id="persona-heading">Demo mode: choose who you want to be</h2>
          <p className="hint">Each persona has a different role, so you can see what each kind of user can do.</p>
          <ul className="persona-grid">
            {auth.config.personas.map((persona) => (
              <li key={persona.id}>
                <button type="button" className="persona-card" onClick={() => void pick(persona.id)} disabled={pending !== null}>
                  <span className="persona-name">{persona.label}</span>
                  <span className="badge">{ROLE_LABELS[persona.role] ?? persona.role}</span>
                  <span className="persona-description">{persona.description || ROLE_DESCRIPTIONS[persona.role]}</span>
                  <span className="hint">{ROLE_DESCRIPTIONS[persona.role]}</span>
                  {pending === persona.id && <span role="status">Signing in…</span>}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}

function safeNext(value: string | null): string {
  return value && value.startsWith("/") && !value.startsWith("//") ? value : "/";
}
