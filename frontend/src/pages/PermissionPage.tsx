import { Link } from "react-router-dom";

import { ROLE_LABELS, type Role } from "../api/auth";
import { usePageTitle } from "../hooks/usePageTitle";
import { EmptyState } from "../ui/EmptyState";

export function PermissionPage({ role, action }: { role: Role; action: string }) {
  usePageTitle("Permission needed");
  return (
    <EmptyState title="Permission needed" action={<Link className="button" to="/">Go to Home</Link>}>
      You don't have permission to {action}. Ask an admin for the {ROLE_LABELS[role]} role.
    </EmptyState>
  );
}
