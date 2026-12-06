import * as Tabs from "@radix-ui/react-tabs";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState, type CSSProperties, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { listCharts, type Chart } from "../api/charts";
import { downloadText } from "../api/client";
import {
  addChartToDashboard,
  deleteDashboard,
  duplicateDashboard,
  exportDashboardYaml,
  getDashboard,
  newChartItem,
  newItemId,
  nextRow,
  updateDashboard,
  type Dashboard,
  type DashboardDefinition,
  type DashboardItem,
  type DashboardUpdate,
} from "../api/dashboards";
import { humanError } from "../api/errors";
import type { CatalogModel } from "../api/query";
import { useAuth } from "../auth/AuthContext";
import { PointAnnotation } from "../components/annotations/PointAnnotation";
import { AddItemDrawer } from "../dashboard/AddItemDrawer";
import { DashboardGrid, ROW_HEIGHT } from "../dashboard/DashboardGrid";
import { DashboardSettingsDialog, type DashboardSettings } from "../dashboard/DashboardSettingsDialog";
import { FilterBar } from "../dashboard/FilterBar";
import { contextForItem, readViewState, writeViewState, type DashboardViewState } from "../dashboard/filters";
import { useCatalog } from "../hooks/useCatalog";
import { usePageTitle } from "../hooks/usePageTitle";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState } from "../ui/EmptyState";
import { ErrorNotice } from "../ui/ErrorNotice";
import { Menu } from "../ui/Menu";
import { useToast } from "../ui/Toast";
import { pruneFilterTargets } from "../dashboard/layout";
import { ChartCard } from "../viz/ChartCard";
import { THEMES } from "../viz/themes";

export function DashboardPage() {
  const { id = "" } = useParams();
  const dashboard = useQuery({ queryKey: ["dashboard", id], queryFn: ({ signal }) => getDashboard(id, signal) });
  usePageTitle(dashboard.data?.title ?? "Dashboard");
  if (dashboard.error) {
    return (
      <div className="page">
        <ErrorNotice error={dashboard.error} action="open this dashboard" onRetry={() => void dashboard.refetch()} />
        <Link to="/dashboards">Back to dashboards</Link>
      </div>
    );
  }
  if (!dashboard.data) return <p className="page" role="status">Loading dashboard…</p>;
  return <DashboardScreen dashboard={dashboard.data} />;
}

function DashboardScreen({ dashboard }: { dashboard: Dashboard }) {
  const auth = useAuth();
  const canEdit = auth.can("analyst");
  const toast = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const catalog = useCatalog();
  const models = useMemo(() => catalog.data?.models ?? [], [catalog.data]);
  const [draft, setDraft] = useState<DashboardUpdate | null>(() =>
    canEdit && params.get("edit") === "1" ? toUpdate(dashboard) : null,
  );
  const [addOpen, setAddOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const editing = draft !== null;
  const current = draft ?? toUpdate(dashboard);
  const definition = current.definition;

  const savedCharts = useQuery({ queryKey: ["charts"], queryFn: ({ signal }) => listCharts(signal), enabled: canEdit && editing });
  const charts = useMemo(() => {
    const map = new Map<string, Chart>();
    [...dashboard.charts, ...(savedCharts.data ?? [])].forEach((chart) => map.set(chart.id, chart));
    return map;
  }, [dashboard.charts, savedCharts.data]);

  const viewState = useMemo(() => readViewState(definition, params), [definition, params]);
  const setViewState = useCallback(
    (state: DashboardViewState) => setParams(writeViewState(definition, state, params), { replace: true }),
    [definition, params, setParams],
  );
  const activeTab = definition.tabs.find((tab) => tab.id === viewState.tab) ?? definition.tabs[0];
  const theme = THEMES[definition.theme] ?? THEMES.default;

  const itemLabel = useCallback((item: DashboardItem) => {
    if (item.type === "chart") return charts.get(item.chart_id ?? "")?.title ?? "Missing chart";
    if (item.type === "header") return `Header: ${item.text ?? ""}`;
    return `Text: ${(item.markdown ?? "").slice(0, 40)}`;
  }, [charts]);
  const itemTitle = (itemId: string) => {
    const item = definition.tabs.flatMap((tab) => tab.items).find((entry) => entry.id === itemId);
    return item ? itemLabel(item) : "another chart";
  };

  const invalidate = (next?: Dashboard) => {
    if (next) queryClient.setQueryData(["dashboard", dashboard.id], next);
    void queryClient.invalidateQueries({ queryKey: ["dashboards"] });
  };
  const leaveEdit = () => {
    setDraft(null);
    if (params.has("edit")) {
      const rest = new URLSearchParams(params);
      rest.delete("edit");
      setParams(rest, { replace: true });
    }
  };
  const save = useMutation({
    mutationFn: (update: DashboardUpdate) => updateDashboard(dashboard.id, { ...update, definition: pruneFilterTargets(update.definition) }),
    onSuccess: (next, update) => {
      invalidate(next);
      leaveEdit();
      toast({ title: update.status !== dashboard.status ? (update.status === "published" ? "Dashboard published" : "Dashboard unpublished") : "Dashboard saved" });
    },
    onError: (error) => toast({ title: "Couldn't save the dashboard", description: humanError(error, "edit this dashboard", "Analyst").message, tone: "error" }),
  });
  const quickAdd = useMutation({
    mutationFn: (chartId: string) => addChartToDashboard(dashboard.id, chartId),
    onSuccess: (next) => {
      invalidate(next);
      setAddOpen(false);
      toast({ title: "Chart added", description: "It was placed at the bottom of the first tab." });
    },
    onError: (error) => toast({ title: "Couldn't add the chart", description: humanError(error, "edit this dashboard", "Analyst").message, tone: "error" }),
  });
  const duplicate = useMutation({
    mutationFn: () => duplicateDashboard(dashboard.id),
    onSuccess: (copy) => {
      invalidate();
      toast({ title: "Dashboard duplicated", description: copy.title });
      navigate(`/dashboards/${copy.id}`);
    },
    onError: (error) => toast({ title: "Couldn't duplicate", description: humanError(error, "duplicate dashboards", "Analyst").message, tone: "error" }),
  });
  const remove = useMutation({
    mutationFn: () => deleteDashboard(dashboard.id),
    onSuccess: () => {
      invalidate();
      queryClient.removeQueries({ queryKey: ["dashboard", dashboard.id] });
      toast({ title: "Dashboard deleted", description: dashboard.title });
      navigate("/dashboards");
    },
  });

  const updateDefinition = (change: (definition: DashboardDefinition) => DashboardDefinition) =>
    setDraft((value) => (value ? { ...value, definition: change(value.definition) } : value));
  const setTabItems = (tabId: string, change: (items: DashboardItem[]) => DashboardItem[]) =>
    updateDefinition((value) => ({
      ...value,
      tabs: value.tabs.map((tab) => (tab.id === tabId ? { ...tab, items: change(tab.items) } : tab)),
    }));
  const addItem = (item: DashboardItem) => {
    setTabItems(activeTab.id, (items) => [...items, { ...item, y: nextRow(items) }]);
    setAddOpen(false);
  };

  const shareLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      toast({ title: "Link copied", description: "It opens this dashboard with the current filters." });
    } catch {
      toast({ title: "Couldn't copy the link", description: window.location.href, tone: "error" });
    }
  };
  const exportYaml = async () => {
    try {
      downloadText(await exportDashboardYaml(dashboard.id), `${dashboard.title.replace(/[^\w-]+/g, "_")}.yaml`, "application/yaml");
      toast({ title: "YAML exported" });
    } catch (error) {
      toast({ title: "Couldn't export", description: humanError(error, "export dashboards").message, tone: "error" });
    }
  };

  const renderItem = (item: DashboardItem, headingLevel: 2 | 3) => {
    if (item.type === "header") return <h2 className="dashboard-header-item">{item.text}</h2>;
    if (item.type === "text") {
      return (
        <div className="text-item">
          {(item.markdown ?? "").split(/\n{2,}/).map((paragraph, index) => <p key={index}>{inlineMarkdown(paragraph)}</p>)}
        </div>
      );
    }
    const chart = charts.get(item.chart_id ?? "");
    if (!chart) return <p className="notice">This chart was deleted or you can't see it.</p>;
    const model = models.find((entry) => entry.name === chart.query.model);
    return (
      <DashboardChart
        chart={chart}
        item={item}
        model={model}
        definition={definition}
        viewState={viewState}
        palette={theme.palette}
        dashboardId={dashboard.id}
        readOnly={!canEdit}
        headingLevel={headingLevel}
        onSelect={!editing && definition.cross_filter ? (dimension, value) => setViewState({
          ...viewState,
          cross: [...viewState.cross.filter((entry) => entry.dimension !== dimension), { dimension, value, sourceItemId: item.id }],
        }) : undefined}
      />
    );
  };

  const grid = (items: DashboardItem[], tabId: string) =>
    items.length === 0 ? (
      <EmptyState
        title="Nothing here yet"
        action={canEdit ? <button type="button" className="button primary" onClick={() => setAddOpen(true)}>Add chart</button> : undefined}
      >
        Dashboards collect saved charts so everyone sees the same numbers. {canEdit ? "Add a saved chart to get started." : "The owner hasn't added charts yet."}
      </EmptyState>
    ) : (
      <DashboardGrid
        items={items}
        editing={editing}
        itemLabel={itemLabel}
        renderItem={(item) => renderItem(item, items.some((entry) => entry.type === "header") ? 3 : 2)}
        onItemsChange={(next) => setTabItems(tabId, () => next)}
        onRemove={(item) => setTabItems(tabId, (list) => list.filter((entry) => entry.id !== item.id))}
      />
    );

  return (
    <div className="page dashboard-page" data-theme={definition.theme}>
      <header className="page-header">
        <div>
          <p className="breadcrumb"><Link to="/dashboards">Dashboards</Link></p>
          <h1>
            {current.title}{" "}
            <span className={`badge ${current.status}`}>{current.status === "published" ? "Published" : "Draft"}</span>
          </h1>
          {current.description && <p className="lead">{current.description}</p>}
        </div>
        <div className="actions">
          {editing ? (
            <>
              <button type="button" className="button" onClick={() => setAddOpen(true)}>Add item</button>
              <button type="button" className="button" onClick={() => setSettingsOpen(true)}>Settings</button>
              <button type="button" className="button" onClick={leaveEdit}>Cancel</button>
              <button type="button" className="button primary" disabled={save.isPending} onClick={() => save.mutate(current)}>
                {save.isPending ? "Saving…" : "Save"}
              </button>
            </>
          ) : (
            <>
              <button type="button" className="button" onClick={() => void shareLink()}>Copy share link</button>
              {canEdit && (
                <>
                  <button type="button" className="button" onClick={() => setAddOpen(true)}>Add chart</button>
                  <button type="button" className="button primary" onClick={() => setDraft(toUpdate(dashboard))}>Edit</button>
                  <Menu
                    label="More dashboard actions"
                    trigger="More"
                    items={[
                      {
                        label: dashboard.status === "published" ? "Unpublish" : "Publish",
                        onSelect: () => save.mutate({ ...toUpdate(dashboard), status: dashboard.status === "published" ? "draft" : "published" }),
                      },
                      { label: "Duplicate", onSelect: () => duplicate.mutate() },
                      { label: "Export YAML", onSelect: () => void exportYaml() },
                      { label: "Delete…", onSelect: () => setConfirmDelete(true), destructive: true },
                    ]}
                  />
                </>
              )}
            </>
          )}
        </div>
      </header>

      {!editing && (
        <FilterBar definition={definition} state={viewState} models={models} itemTitle={itemTitle} onChange={setViewState} />
      )}

      <div className="dashboard-canvas" key={definition.theme} style={{ "--canvas-bg": theme.background } as CSSProperties}>
        {definition.tabs.length > 1 ? (
          <Tabs.Root value={activeTab.id} onValueChange={(tab) => setViewState({ ...viewState, tab })}>
            <Tabs.List className="tabs-list" aria-label="Dashboard tabs">
              {definition.tabs.map((tab) => <Tabs.Trigger key={tab.id} value={tab.id} className="tab">{tab.title}</Tabs.Trigger>)}
            </Tabs.List>
            {definition.tabs.map((tab) => (
              <Tabs.Content key={tab.id} value={tab.id} className="tab-panel">
                {editing && tab.items.length === 0 && (
                  <button
                    type="button"
                    className="button small"
                    onClick={() => updateDefinition((value) => ({ ...value, tabs: value.tabs.filter((entry) => entry.id !== tab.id) }))}
                  >
                    Remove empty tab
                  </button>
                )}
                {grid(tab.items, tab.id)}
              </Tabs.Content>
            ))}
          </Tabs.Root>
        ) : (
          grid(activeTab?.items ?? [], activeTab?.id ?? "")
        )}
      </div>

      <AddItemDrawer
        open={addOpen}
        onOpenChange={setAddOpen}
        pending={quickAdd.isPending}
        onAddChart={(chartId) => (editing ? addItem(newChartItem(chartId, activeTab.items)) : quickAdd.mutate(chartId))}
        onAddText={editing ? (markdown) => addItem({ id: newItemId("text"), type: "text", markdown, x: 0, y: 0, w: 12, h: 3 }) : undefined}
        onAddHeader={editing ? (text) => addItem({ id: newItemId("header"), type: "header", text, x: 0, y: 0, w: 12, h: 2 }) : undefined}
        onAddTab={editing ? (title) => {
          const tabId = newItemId("tab");
          updateDefinition((value) => ({ ...value, tabs: [...value.tabs, { id: tabId, title, items: [] }] }));
          setViewState({ ...viewState, tab: tabId });
          setAddOpen(false);
        } : undefined}
      />
      {draft && (
        <DashboardSettingsDialog
          open={settingsOpen}
          onOpenChange={setSettingsOpen}
          value={{ title: draft.title, description: draft.description, definition: draft.definition }}
          models={models}
          itemLabel={itemLabel}
          onApply={(value: DashboardSettings) => setDraft({ ...draft, ...value })}
        />
      )}
      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title="Delete this dashboard?"
        confirmLabel="Delete dashboard"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => remove.mutate()}
      >
        <p>“{dashboard.title}” will be removed for everyone. Its saved charts are kept.</p>
      </ConfirmDialog>
    </div>
  );
}

function DashboardChart({ chart, item, model, definition, viewState, palette, dashboardId, readOnly, headingLevel, onSelect }: {
  chart: Chart;
  item: DashboardItem;
  model: CatalogModel | undefined;
  definition: DashboardDefinition;
  viewState: DashboardViewState;
  palette: string[];
  dashboardId: string;
  readOnly: boolean;
  headingLevel: 2 | 3;
  onSelect?: (dimension: string, value: string) => void;
}) {
  const context = useMemo(() => contextForItem(definition, viewState, item, model), [definition, viewState, item, model]);
  return (
    <ChartCard
      title={chart.title}
      description={chart.description}
      vizType={chart.viz_type}
      query={chart.query}
      options={chart.viz_options}
      context={context}
      palette={palette}
      headingLevel={headingLevel}
      height={Math.max(120, item.h * ROW_HEIGHT + (item.h - 1) * 12 - 96)}
      onSelect={onSelect}
      explainExtra={
        <PointAnnotation
          dashboardId={dashboardId}
          target={{ item_id: item.id, chart_id: chart.id }}
          filterContext={{ filters: context.filters, time_range: context.timeRange ?? null }}
          readOnly={readOnly}
        />
      }
    />
  );
}

function toUpdate(dashboard: Dashboard): DashboardUpdate {
  return {
    title: dashboard.title,
    description: dashboard.description,
    status: dashboard.status,
    definition: structuredClone(dashboard.definition),
  };
}

/** Renders **bold** and *italic* only; everything else stays plain text. */
function inlineMarkdown(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|\*[^*]+\*)/).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return <strong key={index}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) return <em key={index}>{part.slice(1, -1)}</em>;
    return part;
  });
}
