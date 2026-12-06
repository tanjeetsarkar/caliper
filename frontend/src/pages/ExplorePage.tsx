import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { createChart, getChart, updateChart, type Chart, type ChartQuery, type VizType } from "../api/charts";
import { addChartToDashboard, listDashboards } from "../api/dashboards";
import { metricSummary, type CatalogModel, type TimeRange } from "../api/query";
import { useCatalog } from "../hooks/useCatalog";
import { usePageTitle } from "../hooks/usePageTitle";
import { Dialog } from "../ui/Dialog";
import { EmptyState } from "../ui/EmptyState";
import { ErrorNotice } from "../ui/ErrorNotice";
import { useToast } from "../ui/Toast";
import { TIME_PRESETS } from "../dashboard/filters";
import { ChartCard } from "../viz/ChartCard";
import { humanize } from "../viz/data";
import { allViz, getViz, selectionProblem } from "../viz/registry";

const GRAINS = ["day", "week", "month", "quarter", "year"];

interface Selection {
  model: string;
  metrics: string[];
  dimensions: string[];
  grain: string;
  preset: string;
  viz: VizType;
  vizChosen: boolean;
}

export function recommendViz(model: CatalogModel | undefined, dimensions: string[]): VizType {
  if (dimensions.length === 0) return "kpi";
  const first = model?.dimensions.find((dimension) => dimension.name === dimensions[0]);
  return first?.type === "time" ? "line" : "bar";
}

export function toChartQuery(selection: Selection, model: CatalogModel | undefined): ChartQuery {
  const timeDimension = model?.dimensions.find((dimension) => dimension.type === "time");
  const time_range: TimeRange | null = selection.preset && timeDimension
    ? { dimension: timeDimension.name, timezone: "UTC", preset: selection.preset as TimeRange["preset"], start_date: null, end_date: null }
    : null;
  return {
    model: selection.model,
    metrics: selection.metrics,
    dimensions: selection.dimensions.map((name) => {
      const time = model?.dimensions.find((dimension) => dimension.name === name)?.type === "time";
      return { name, granularity: time ? selection.grain : null };
    }),
    time_range,
    comparison: { enabled: Boolean(time_range) },
    filters: [],
    order_by: [],
    limit: 500,
  };
}

function fromChart(chart: Chart): Selection {
  return {
    model: chart.query.model,
    metrics: chart.query.metrics,
    dimensions: chart.query.dimensions.map((dimension) => dimension.name),
    grain: chart.query.dimensions.find((dimension) => dimension.granularity)?.granularity ?? "month",
    preset: chart.query.time_range?.preset ?? "",
    viz: chart.viz_type,
    vizChosen: true,
  };
}

export function ExplorePage() {
  usePageTitle("Explore");
  const [params, setParams] = useSearchParams();
  const chartId = params.get("chart");
  const catalog = useCatalog();
  const existing = useQuery({ queryKey: ["chart", chartId], queryFn: ({ signal }) => getChart(chartId ?? "", signal), enabled: Boolean(chartId) });
  const [selection, setSelection] = useState<Selection | null>(null);
  const [saveOpen, setSaveOpen] = useState(false);

  useEffect(() => {
    if (selection) return;
    if (chartId) {
      if (existing.data) setSelection(fromChart(existing.data));
      return;
    }
    const models = catalog.data?.models;
    if (!models?.length) return;
    const model = models.find((entry) => entry.name === params.get("model")) ?? models[0];
    const metric = params.get("metric");
    setSelection({
      model: model.name,
      metrics: metric && model.metrics.some((entry) => entry.name === metric) ? [metric] : [],
      dimensions: [],
      grain: "month",
      preset: "",
      viz: "kpi",
      vizChosen: false,
    });
  }, [catalog.data, chartId, existing.data, params, selection]);

  if (catalog.error) return <div className="page"><ErrorNotice error={catalog.error} action="see the metric catalog" onRetry={() => void catalog.refetch()} /></div>;
  if (existing.error) return <div className="page"><ErrorNotice error={existing.error} action="open this chart" /></div>;
  if (catalog.data && catalog.data.models.length === 0) {
    return (
      <div className="page">
        <EmptyState title="No metrics yet">Charts are built from governed metrics. Ask a steward to add a metric version, or draft one on the Changes page.</EmptyState>
      </div>
    );
  }
  if (!catalog.data || !selection) return <p className="page" role="status">Loading metrics…</p>;

  const model = catalog.data.models.find((entry) => entry.name === selection.model);
  const query = toChartQuery(selection, model);
  const plugin = getViz(selection.viz);
  const problem = selectionProblem(plugin, selection.metrics, selection.dimensions, model);

  const update = (patch: Partial<Selection>) => {
    const next = { ...selection, ...patch };
    if (!next.vizChosen || selectionProblem(getViz(next.viz), next.metrics, next.dimensions, model)) {
      next.viz = recommendViz(model, next.dimensions);
    }
    setSelection(next);
  };
  const toggle = (list: string[], name: string) => (list.includes(name) ? list.filter((item) => item !== name) : [...list, name]);
  const hasTime = selection.dimensions.some((name) => model?.dimensions.find((dimension) => dimension.name === name)?.type === "time");
  const title = existing.data?.title ?? (selection.metrics.map((name) => model?.metrics.find((metric) => metric.name === name)?.label ?? humanize(name)).join(", ")
    + (selection.dimensions.length ? ` by ${selection.dimensions.map(humanize).join(", ")}` : ""));

  return (
    <div className="page explore">
      <header className="page-header">
        <div>
          <h1>{existing.data ? `Edit “${existing.data.title}”` : "Explore"}</h1>
          <p className="lead">Pick a metric to see it right away. Add a dimension to break it down.</p>
        </div>
        <div className="actions">
          <button type="button" className="button primary" disabled={Boolean(problem)} onClick={() => setSaveOpen(true)}>
            {existing.data ? "Save changes" : "Save chart"}
          </button>
        </div>
      </header>
      <div className="explore-layout">
        <aside className="explore-controls" aria-label="Chart settings">
          <div className="field">
            <label htmlFor="explore-model">Data set</label>
            <select
              id="explore-model"
              value={selection.model}
              onChange={(event) => update({ model: event.currentTarget.value, metrics: [], dimensions: [], preset: "", vizChosen: false })}
              aria-describedby="explore-model-hint"
            >
              {catalog.data.models.map((entry) => <option key={entry.name} value={entry.name}>{entry.label}</option>)}
            </select>
            <p className="hint" id="explore-model-hint">{model?.description}</p>
          </div>
          <fieldset>
            <legend>Metrics</legend>
            {model?.metrics.map((metric) => (
              <label className="check described" key={metric.name}>
                <input type="checkbox" checked={selection.metrics.includes(metric.name)} onChange={() => update({ metrics: toggle(selection.metrics, metric.name) })} />
                <span>
                  {metric.label}
                  <span className="hint">{metricSummary(metric)}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <fieldset>
            <legend>Break down by</legend>
            {model?.dimensions.filter((dimension) => !dimension.name.startsWith("__")).map((dimension) => (
              <label className="check" key={dimension.name}>
                <input
                  type="checkbox"
                  checked={selection.dimensions.includes(dimension.name)}
                  onChange={() => update({ dimensions: toggle(selection.dimensions, dimension.name) })}
                />
                {humanize(dimension.name)} {dimension.type === "time" && <span className="hint">(date)</span>}
              </label>
            ))}
          </fieldset>
          {hasTime && plugin.controls.timeGrain && (
            <div className="field">
              <label htmlFor="explore-grain">Group dates by</label>
              <select id="explore-grain" value={selection.grain} onChange={(event) => update({ grain: event.currentTarget.value })}>
                {GRAINS.map((grain) => <option key={grain} value={grain}>{humanize(grain)}</option>)}
              </select>
            </div>
          )}
          {model?.dimensions.some((dimension) => dimension.type === "time") && (
            <div className="field">
              <label htmlFor="explore-range">Date range</label>
              <select id="explore-range" value={selection.preset} onChange={(event) => update({ preset: event.currentTarget.value })}>
                <option value="">All time</option>
                {TIME_PRESETS.map((preset) => <option key={preset.value} value={preset.value}>{preset.label}</option>)}
              </select>
            </div>
          )}
        </aside>
        <section className="explore-main" aria-label="Chart preview">
          <fieldset className="viz-gallery">
            <legend>Chart type</legend>
            {allViz().map((entry) => {
              const issue = selectionProblem(entry, selection.metrics, selection.dimensions, model);
              return (
                <label key={entry.type} className={`viz-option${selection.viz === entry.type ? " selected" : ""}${issue ? " unavailable" : ""}`} title={issue ?? entry.description}>
                  <input
                    type="radio"
                    name="viz"
                    value={entry.type}
                    checked={selection.viz === entry.type}
                    onChange={() => setSelection({ ...selection, viz: entry.type, vizChosen: true })}
                    aria-describedby={`viz-${entry.type}-hint`}
                  />
                  <span aria-hidden="true" className="viz-icon">{entry.icon}</span>
                  {entry.label}
                  <span id={`viz-${entry.type}-hint`} className="visually-hidden">{issue ?? entry.description}</span>
                </label>
              );
            })}
          </fieldset>
          {problem ? (
            <EmptyState title={selection.metrics.length === 0 ? "Pick a metric to start" : "This chart type needs a different selection"}>
              {problem}
            </EmptyState>
          ) : (
            <ChartCard title={title} vizType={selection.viz} query={query} height={360} headingLevel={2} />
          )}
        </section>
      </div>
      {saveOpen && (
        <SaveChartDialog
          open={saveOpen}
          onOpenChange={setSaveOpen}
          chart={existing.data}
          defaultTitle={title}
          vizType={selection.viz}
          query={query}
          onSaved={(chart) => {
            if (!chartId) setParams({ chart: chart.id }, { replace: true });
          }}
        />
      )}
    </div>
  );
}

function SaveChartDialog({ open, onOpenChange, chart, defaultTitle, vizType, query, onSaved }: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  chart?: Chart;
  defaultTitle: string;
  vizType: VizType;
  query: ChartQuery;
  onSaved: (chart: Chart) => void;
}) {
  const [title, setTitle] = useState(chart?.title ?? defaultTitle);
  const [description, setDescription] = useState(chart?.description ?? "");
  const [dashboardId, setDashboardId] = useState("");
  const toast = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const dashboards = useQuery({ queryKey: ["dashboards", "all"], queryFn: ({ signal }) => listDashboards(undefined, signal) });
  const dashboardTitle = useMemo(() => dashboards.data?.find((item) => item.id === dashboardId)?.title, [dashboards.data, dashboardId]);
  const save = useMutation({
    mutationFn: async () => {
      const input = { title: title.trim(), description, viz_type: vizType, query, viz_options: chart?.viz_options ?? {} };
      const saved = chart ? await updateChart(chart.id, input) : await createChart(input);
      if (dashboardId) await addChartToDashboard(dashboardId, saved.id);
      return saved;
    },
    onSuccess: (saved) => {
      void queryClient.invalidateQueries({ queryKey: ["charts"] });
      queryClient.setQueryData(["chart", saved.id], saved);
      if (dashboardId) void queryClient.invalidateQueries({ queryKey: ["dashboard", dashboardId] });
      onOpenChange(false);
      onSaved(saved);
      toast({ title: chart ? "Chart updated" : "Chart saved", description: dashboardTitle ? `Added to ${dashboardTitle}.` : saved.title });
      if (dashboardId) navigate(`/dashboards/${dashboardId}`);
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={chart ? "Save changes" : "Save chart"}
      footer={
        <>
          <button type="button" className="button" onClick={() => onOpenChange(false)}>Cancel</button>
          <button type="submit" form="save-chart-form" className="button primary" disabled={!title.trim() || save.isPending}>
            {save.isPending ? "Saving…" : "Save"}
          </button>
        </>
      }
    >
      <form id="save-chart-form" onSubmit={(event) => { event.preventDefault(); if (title.trim()) save.mutate(); }}>
        <div className="field">
          <label htmlFor="save-title">Title</label>
          <input id="save-title" value={title} onChange={(event) => setTitle(event.currentTarget.value)} required />
        </div>
        <div className="field">
          <label htmlFor="save-description">Description (optional)</label>
          <textarea id="save-description" rows={2} value={description} onChange={(event) => setDescription(event.currentTarget.value)} />
        </div>
        <div className="field">
          <label htmlFor="save-dashboard">Add to dashboard (optional)</label>
          <select id="save-dashboard" value={dashboardId} onChange={(event) => setDashboardId(event.currentTarget.value)}>
            <option value="">Don't add to a dashboard</option>
            {dashboards.data?.map((dashboard) => <option key={dashboard.id} value={dashboard.id}>{dashboard.title}</option>)}
          </select>
        </div>
      </form>
      {save.error && <ErrorNotice error={save.error} action="save charts" role="Analyst" />}
    </Dialog>
  );
}
