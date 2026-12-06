import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { deleteChart, listCharts, type Chart } from "../api/charts";
import { useAuth } from "../auth/AuthContext";
import { usePageTitle } from "../hooks/usePageTitle";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState } from "../ui/EmptyState";
import { ErrorNotice } from "../ui/ErrorNotice";
import { useToast } from "../ui/Toast";
import { getViz } from "../viz/registry";
import { formatDate } from "./DashboardsPage";

export function ChartsPage() {
  usePageTitle("Charts");
  const auth = useAuth();
  const canEdit = auth.can("analyst");
  const toast = useToast();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [toDelete, setToDelete] = useState<Chart | null>(null);
  const charts = useQuery({ queryKey: ["charts"], queryFn: ({ signal }) => listCharts(signal) });
  const remove = useMutation({
    mutationFn: (chart: Chart) => deleteChart(chart.id),
    onSuccess: (_, chart) => {
      void queryClient.invalidateQueries({ queryKey: ["charts"] });
      setToDelete(null);
      toast({ title: "Chart deleted", description: chart.title });
    },
  });
  const matches = (charts.data ?? []).filter((chart) =>
    `${chart.title} ${chart.description} ${chart.query.metrics.join(" ")}`.toLowerCase().includes(search.trim().toLowerCase()),
  );
  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Charts</h1>
          <p className="lead">Saved charts built from governed metrics. Add them to any dashboard.</p>
        </div>
        {canEdit && <div className="actions"><Link className="button primary" to="/explore">New chart</Link></div>}
      </header>
      <div className="toolbar">
        <label htmlFor="chart-search" className="visually-hidden">Search charts</label>
        <input id="chart-search" type="search" placeholder="Search charts" value={search} onChange={(event) => setSearch(event.currentTarget.value)} />
      </div>
      {charts.error && <ErrorNotice error={charts.error} action="see charts" onRetry={() => void charts.refetch()} />}
      {charts.isPending && <p role="status">Loading charts…</p>}
      {charts.data?.length === 0 && (
        <EmptyState title="No saved charts yet" action={canEdit ? <Link className="button primary" to="/explore">New chart</Link> : undefined}>
          Charts turn a governed metric into a picture you can reuse on dashboards.
        </EmptyState>
      )}
      {charts.data && charts.data.length > 0 && matches.length === 0 && <p>No charts match “{search}”.</p>}
      {matches.length > 0 && (
        <table className="data-table list-table">
          <caption className="visually-hidden">Saved charts</caption>
          <thead>
            <tr><th scope="col">Title</th><th scope="col">Type</th><th scope="col">Owner</th><th scope="col">Updated</th>{canEdit && <th scope="col"><span className="visually-hidden">Actions</span></th>}</tr>
          </thead>
          <tbody>
            {matches.map((chart) => (
              <tr key={chart.id}>
                <td>
                  <Link to={`/charts/${chart.id}`}>{chart.title}</Link>
                  {chart.description && <div className="hint">{chart.description}</div>}
                </td>
                <td>{getViz(chart.viz_type).label}</td>
                <td>{chart.owner}</td>
                <td>{formatDate(chart.updated_at)}</td>
                {canEdit && (
                  <td className="row-actions">
                    <Link className="button small" to={`/explore?chart=${chart.id}`}>Edit</Link>
                    <button type="button" className="button small" onClick={() => { remove.reset(); setToDelete(chart); }} aria-label={`Delete ${chart.title}`}>
                      Delete
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ConfirmDialog
        open={toDelete !== null}
        onOpenChange={(open) => !open && setToDelete(null)}
        title="Delete this chart?"
        confirmLabel="Delete chart"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => toDelete && remove.mutate(toDelete)}
      >
        <p>“{toDelete?.title}” will be deleted. Charts that are still on a dashboard can't be deleted; remove them from the dashboard first.</p>
      </ConfirmDialog>
    </div>
  );
}
