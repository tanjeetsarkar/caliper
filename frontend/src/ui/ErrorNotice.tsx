import { Link } from "react-router-dom";

import { humanError } from "../api/errors";

interface ErrorNoticeProps {
  error: unknown;
  /** Completes "You don't have permission to …". */
  action?: string;
  role?: string;
  onRetry?: () => void;
}

export function ErrorNotice({ error, action, role, onRetry }: ErrorNoticeProps) {
  const human = humanError(error, action, role);
  return (
    <div className="notice error" role="alert">
      <strong>{human.title}</strong>
      <p>{human.message}</p>
      {human.signIn && <Link className="button" to="/sign-in">Sign in</Link>}
      {human.retryable && onRetry && (
        <button type="button" className="button" onClick={onRetry}>Retry</button>
      )}
    </div>
  );
}
