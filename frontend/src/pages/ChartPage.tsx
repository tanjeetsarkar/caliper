import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { getChart } from "../api/charts";
import { addChartToDashboard, listDashboards } from "../api/dashboards";
import { useAuth } from "../auth/AuthContext";
import { usePageTitle } from "../hooks/usePageTitle";
import { Dialog } from "../ui/Dialog";
import { ErrorNotice } from "../ui/ErrorNotice";
import { useToast } from "../ui/Toast";
import { ChartCard } from "../viz/ChartCard";

export function ChartPage() {
  const { id = "" } = useParams();
  const auth = useAuth();
  const toast = useToast();
  const chart = useQuery({ queryKey: ["chart", id], queryFn: ({ signal }) => getChart(id, signal) });
  usePageTitle(chart.data?.title ?? "Chart");
  const [addOpen, setAddOpen] = useState(false);
  const [target, setTarget] = useState("");
  const dashboards = useQuery({ queryKey: ["dashboards", "all"], queryFn: ({ signal }) => listDashboards(undefined, signal), enabled: addOpen });
  const add = useMutation({
    mutationFn: () => addChartToDashboard(target, id),
    onSuccess: (dashboard) => {
      setAddOpen(false);
      toast({ title: "Added to dashboard", description: dashboard.title });
    },
  });

  if (chart.error) return <div className="page"><ErrorNotice error={chart.error} action="open this chart" onRetry={() => void chart.refetch()} /></div>;
  if (!chart.data) return <p className="page" role="status">Loading chart…</p>;
  return (
    <div className="page">
      <header className="page-header">
        <div>
          <p className="breadcrumb"><Link to="/charts">Charts</Link></p>
          <h1>{chart.data.title}</h1>
          {chart.data.description && <p className="lead">{chart.data.description}</p>}
        </div>
        {auth.can("analyst") && (
          <div className="actions">
            <Link className="button" to={`/explore?chart=${id}`}>Edit in Explore</Link>
            <button type="button" className="button primary" onClick={() => setAddOpen(true)}>Add to dashboard</button>
          </div>
        )}
      </header>
      <ChartCard
        title={chart.data.title}
        vizType={chart.data.viz_type}
        query={chart.data.query}
        options={chart.data.viz_options}
        height={420}
        headingLevel={2}
      />
      <Dialog
        open={addOpen}
        onOpenChange={setAddOpen}
        title="Add to dashboard"
        footer={
          <>
            <button type="button" className="button" onClick={() => setAddOpen(false)}>Cancel</button>
            <button type="button" className="button primary" disabled={!target || add.isPending} onClick={() => add.mutate()}>
              {add.isPending ? "Adding…" : "Add"}
            </button>
          </>
        }
      >
        <div className="field">
          <label htmlFor="chart-add-dashboard">Dashboard</label>
          <select id="chart-add-dashboard" value={target} onChange={(event) => setTarget(event.currentTarget.value)}>
            <option value="">Choose a dashboard</option>
            {dashboards.data?.map((dashboard) => <option key={dashboard.id} value={dashboard.id}>{dashboard.title}</option>)}
          </select>
        </div>
        {dashboards.error && <ErrorNotice error={dashboards.error} action="see dashboards" />}
        {add.error && <ErrorNotice error={add.error} action="edit this dashboard" role="Analyst" />}
      </Dialog>
    </div>
  );
}
