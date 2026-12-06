import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { listDashboards } from "../api/dashboards";
import { useAuth } from "../auth/AuthContext";
import { ImportDashboardDialog, NewDashboardDialog } from "../dashboard/NewDashboardDialog";
import { usePageTitle } from "../hooks/usePageTitle";
import { EmptyState } from "../ui/EmptyState";
import { ErrorNotice } from "../ui/ErrorNotice";

export function DashboardsPage() {
  usePageTitle("Dashboards");
  const auth = useAuth();
  const canEdit = auth.can("analyst");
  const [search, setSearch] = useState("");
  const [newOpen, setNewOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const dashboards = useQuery({ queryKey: ["dashboards", "all"], queryFn: ({ signal }) => listDashboards(undefined, signal) });
  const matches = (dashboards.data ?? []).filter((dashboard) =>
    `${dashboard.title} ${dashboard.description}`.toLowerCase().includes(search.trim().toLowerCase()),
  );
  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Dashboards</h1>
          <p className="lead">Collections of saved charts, shared with your organisation once published.</p>
        </div>
        {canEdit && (
          <div className="actions">
            <button type="button" className="button" onClick={() => setImportOpen(true)}>Import YAML</button>
            <button type="button" className="button primary" onClick={() => setNewOpen(true)}>New dashboard</button>
          </div>
        )}
      </header>
      <div className="toolbar">
        <label htmlFor="dashboard-search" className="visually-hidden">Search dashboards</label>
        <input id="dashboard-search" type="search" placeholder="Search dashboards" value={search} onChange={(event) => setSearch(event.currentTarget.value)} />
      </div>
      {dashboards.error && <ErrorNotice error={dashboards.error} action="see dashboards" onRetry={() => void dashboards.refetch()} />}
      {dashboards.isPending && <p role="status">Loading dashboards…</p>}
      {dashboards.data?.length === 0 && (
        <EmptyState
          title="No dashboards yet"
          action={canEdit ? <button type="button" className="button primary" onClick={() => setNewOpen(true)}>New dashboard</button> : undefined}
        >
          Dashboards bring saved charts together with shared filters, so everyone reads the same numbers.
        </EmptyState>
      )}
      {dashboards.data && dashboards.data.length > 0 && matches.length === 0 && <p>No dashboards match “{search}”.</p>}
      {matches.length > 0 && (
        <table className="data-table list-table">
          <caption className="visually-hidden">Dashboards</caption>
          <thead>
            <tr><th scope="col">Title</th><th scope="col">Status</th><th scope="col">Owner</th><th scope="col">Updated</th></tr>
          </thead>
          <tbody>
            {matches.map((dashboard) => (
              <tr key={dashboard.id}>
                <td>
                  <Link to={`/dashboards/${dashboard.id}`}>{dashboard.title}</Link>
                  {dashboard.description && <div className="hint">{dashboard.description}</div>}
                </td>
                <td><span className={`badge ${dashboard.status}`}>{dashboard.status === "published" ? "Published" : "Draft"}</span></td>
                <td>{dashboard.owner}</td>
                <td>{formatDate(dashboard.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <NewDashboardDialog open={newOpen} onOpenChange={setNewOpen} />
      <ImportDashboardDialog open={importOpen} onOpenChange={setImportOpen} />
    </div>
  );
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
