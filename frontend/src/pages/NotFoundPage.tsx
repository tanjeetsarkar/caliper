import { Link } from "react-router-dom";

import { usePageTitle } from "../hooks/usePageTitle";
import { EmptyState } from "../ui/EmptyState";

export function NotFoundPage() {
  usePageTitle("Page not found");
  return (
    <EmptyState title="Page not found" action={<Link className="button primary" to="/">Go to Home</Link>}>
      The link may be old, or the item was deleted.
    </EmptyState>
  );
}
