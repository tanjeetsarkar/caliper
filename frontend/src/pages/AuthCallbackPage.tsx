import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthContext";
import { completeOidcSignIn } from "../auth/oidc";
import { ErrorNotice } from "../ui/ErrorNotice";

export function AuthCallbackPage() {
  const auth = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<unknown>(null);
  const started = useRef(false);

  useEffect(() => {
    const oidc = auth.config?.oidc;
    if (!oidc || started.current) return;
    started.current = true;
    completeOidcSignIn(oidc)
      .then(({ token, returnTo }) => {
        auth.acceptToken(token);
        navigate(returnTo.startsWith("/") ? returnTo : "/", { replace: true });
      })
      .catch(setError);
  }, [auth, navigate]);

  return (
    <main id="main" className="centered">
      {error ? (
        <>
          <ErrorNotice error={error} />
          <Link className="button" to="/sign-in">Back to sign in</Link>
        </>
      ) : (
        <p role="status">Finishing sign-in…</p>
      )}
    </main>
  );
}
