import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  createDashboard,
  fetchAnnotations,
  fetchCapabilities,
  fetchDashboards,
  getAccessToken,
  issueLocalToken,
  recordProductEvent,
  SESSION_EXPIRED_EVENT,
  setAccessToken,
  updateDashboard,
  type QueryIntent,
} from "../api/client";
import { PointAnnotation } from "../components/annotations/PointAnnotation";
import { GlossaryLookup } from "../components/adoption/GlossaryLookup";
import { Phase4Panel } from "../components/adoption/Phase4Panel";
import { ProgressiveDashboard } from "../components/layout/ProgressiveDashboard";
import { ChartTile } from "../components/tiles/ChartTile";
import { KpiCard } from "../components/tiles/KpiCard";
import { ExplorerDrawer } from "./ExplorerDrawer";
import { useQueryIntent } from "../hooks/useQueryIntent";

const RegionChart = lazy(() => import("../components/tiles/RegionChart"));
const CohortMatrixTile = lazy(() =>
  import("../components/tiles/CohortMatrixTile").then((module) => ({
    default: module.CohortMatrixTile,
  })),
);

const LOCAL_PERSONAS = [
  { value: "acme_analyst", label: "Acme · regional analyst" },
  { value: "acme_executive", label: "Acme · executive" },
  { value: "globex_analyst", label: "Globex · regional analyst" },
  { value: "acme_compliance", label: "Acme · compliance (PII access)" },
] as const;

const summaryIntent: QueryIntent = {
  client_request_id: null,
  source_surface: "dashboard_tile",
  model: "orders",
  metrics: ["revenue", "order_count"],
  dimensions: [],
  time_range: {
    dimension: "order_date",
    timezone: "UTC",
    preset: "last_12_months",
    start_date: null,
    end_date: null,
  },
  comparison: { enabled: true, mode: "previous_period" },
  filters: [],
  order_by: [],
  as_of_date: null,
  limit: 2000,
  execution_options: { allow_stale_cache: true, priority: "interactive", timeout_ms: 15000 },
};

const regionalIntent: QueryIntent = {
  ...summaryIntent,
  client_request_id: null,
  metrics: ["revenue"],
  dimensions: [{ name: "region", granularity: null }],
  comparison: { enabled: false, mode: "previous_period" },
};

const activityIntent: QueryIntent = {
  ...summaryIntent,
  model: "cohort_performance",
  metrics: ["active_volume"],
  dimensions: [],
  time_range: {
    dimension: "snapshot_month",
    timezone: "UTC",
    preset: "last_12_months",
    start_date: null,
    end_date: null,
  },
  comparison: { enabled: true, mode: "previous_period" },
};

const revenueTrendIntent: QueryIntent = {
  ...summaryIntent,
  client_request_id: null,
  metrics: ["revenue", "order_count"],
  dimensions: [{ name: "order_date", granularity: "month" }],
  comparison: { enabled: false, mode: "previous_period" },
  order_by: [{ field: "order_date", direction: "asc" }],
};

const activityTrendIntent: QueryIntent = {
  ...activityIntent,
  client_request_id: null,
  dimensions: [{ name: "snapshot_month", granularity: "month" }],
  comparison: { enabled: false, mode: "previous_period" },
  order_by: [{ field: "snapshot_month", direction: "asc" }],
};

const cohortIntent: QueryIntent = {
  ...summaryIntent,
  model: "cohort_performance",
  metrics: ["cohort_loss_or_churn_rate", "active_volume"],
  dimensions: [{ name: "origin_month", granularity: "month" }, { name: "__cohort_age__", granularity: null }],
  time_range: null,
  comparison: { enabled: false, mode: "previous_period" },
  as_of_date: new Date().toISOString().slice(0, 10),
  limit: 2000,
};

export function DashboardView() {
  const queryClient = useQueryClient();
  const [authenticated, setAuthenticated] = useState(() => Boolean(getAccessToken()));
  const [persona, setPersona] = useState<string>(() => sessionStorage.getItem("caliper_persona") ?? "acme_analyst");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [restoreError, setRestoreError] = useState<string | null>(null);
  const [explorerOpen, setExplorerOpen] = useState(false);
  const [governanceOpen, setGovernanceOpen] = useState(false);
  const [telemetryError, setTelemetryError] = useState<string | null>(null);
  const [glossaryRequest, setGlossaryRequest] = useState<{ term: string } | null>(null);
  const [target, setTarget] = useState<Record<string, unknown>>({ metric: "revenue" });
  const initializedDashboard = useRef(false);
  const restoredDashboard = useRef<string | null>(null);
  const trackedDashboard = useRef<string | null>(null);
  const firstInsightDashboard = useRef<string | null>(null);
  const dashboardViewedAt = useRef<number | null>(null);
  const sharedLink = useRef(new URLSearchParams(window.location.search).has("intent"));
  const localPersonaEnabled = import.meta.env.VITE_LOCAL_DEMO === "true";

  const login = async () => {
    setLoginError(null);
    try {
      const token = await issueLocalToken(persona);
      setAccessToken(token);
      sessionStorage.setItem("caliper_persona", persona);
      queryClient.clear();
      setAuthenticated(true);
    } catch (error) {
      setLoginError(error instanceof Error ? error.message : "Could not sign in.");
    }
  };

  const summary = useQueryIntent(summaryIntent, authenticated, false);
  const regional = useQueryIntent(regionalIntent, authenticated, true);
  const activity = useQueryIntent(activityIntent, authenticated, false);
  const revenueTrend = useQueryIntent(revenueTrendIntent, authenticated, false);
  const activityTrend = useQueryIntent(activityTrendIntent, authenticated, false);
  const cohort = useQueryIntent(cohortIntent, authenticated, false);
  const retryCohort = useCallback(() => void cohort.refetch(), [cohort.refetch]);
  const openGlossary = useCallback((term: string) => {
    setExplorerOpen(false);
    setGlossaryRequest({ term });
  }, []);
  const closeGovernance = useCallback(() => setGovernanceOpen(false), []);

  const capabilities = useQuery({
    queryKey: ["capabilities"],
    queryFn: ({ signal }) => fetchCapabilities(signal),
    enabled: authenticated,
    staleTime: 30_000,
  });
  const canCreateDashboard = capabilities.data?.can_create_dashboard === true;
  const canAddAnnotation = capabilities.data?.can_add_annotation === true;
  const dashboards = useQuery({
    queryKey: ["dashboards"],
    queryFn: ({ signal }) => fetchDashboards(signal),
    enabled: authenticated,
    staleTime: 30_000,
  });
  const dashboardDefinition = useMemo(
    () => ({
      version: 1,
      layout: ["kpi", "revenue-by-region", "cohort-matrix", "explorer"],
      default_model: "orders",
      filters: [],
    }),
    [],
  );
  const createDefault = useMutation({
    mutationFn: () => createDashboard("Performance overview", dashboardDefinition),
    onSuccess: async () => queryClient.invalidateQueries({ queryKey: ["dashboards"] }),
  });
  useEffect(() => {
    if (
      authenticated &&
      dashboards.isSuccess &&
      !dashboards.data.some((dashboard) => dashboard.can_edit) &&
      canCreateDashboard &&
      !createDefault.isPending &&
      !initializedDashboard.current
    ) {
      initializedDashboard.current = true;
      createDefault.mutate();
    }
  }, [authenticated, dashboards.data, dashboards.isSuccess, createDefault, canCreateDashboard]);

  const activeDashboard = dashboards.data?.find((dashboard) => dashboard.can_edit)
    ?? dashboards.data?.[0];
  const dashboardId = activeDashboard?.id;
  useEffect(() => {
    if (!authenticated || !dashboardId || trackedDashboard.current === dashboardId) return;
    trackedDashboard.current = dashboardId;
    firstInsightDashboard.current = null;
    dashboardViewedAt.current = Date.now();
    recordProductEvent({ event_type: "dashboard_view", model_name: regional.intent.model })
      .catch((error: unknown) => setTelemetryError(
        error instanceof Error ? error.message : "Could not record dashboard telemetry.",
      ));
  }, [authenticated, dashboardId, regional.intent.model]);
  useEffect(() => {
    if (!activeDashboard || restoredDashboard.current === activeDashboard.id) return;
    restoredDashboard.current = activeDashboard.id;
    setRestoreError(null);
    if (sharedLink.current) return;
    const savedFilters = activeDashboard.definition.filters;
    const filterList = Array.isArray(savedFilters) ? savedFilters : [];
    const regionFilter = filterList.find(
      (item: unknown) =>
        typeof item === "object" && item !== null &&
        "dimension" in item && item.dimension === "region" &&
        "operator" in item && item.operator === "eq" &&
        "values" in item && Array.isArray(item.values) &&
        item.values.length === 1 && typeof item.values[0] === "string",
    );
    const validFilters = savedFilters === undefined || (
      Array.isArray(savedFilters) &&
      (filterList.length === 0 || (filterList.length === 1 && Boolean(regionFilter)))
    );
    if (!validFilters) {
      setRestoreError("Saved filters could not be restored; the default view is shown.");
    }
    regional.setIntent(
      (current) => ({
        ...current,
        filters: validFilters && regionFilter
          ? [{ dimension: "region", operator: "eq", values: [regionFilter.values[0]] }]
          : [],
      }),
      true,
    );
  }, [activeDashboard, regional.setIntent]);
  const saveDashboard = useMutation({
    mutationFn: () => {
      if (!activeDashboard) throw new Error("No dashboard is available to save.");
      return updateDashboard(activeDashboard.id, activeDashboard.title, {
        ...activeDashboard.definition,
        filters: regional.intent.filters ?? [],
      });
    },
    onSuccess: async () => queryClient.invalidateQueries({ queryKey: ["dashboards"] }),
  });
  useEffect(() => {
    saveDashboard.reset();
  }, [regional.intent, saveDashboard.reset]);
  const annotations = useQuery({
    queryKey: ["annotations", dashboardId],
    queryFn: ({ signal }) => fetchAnnotations(dashboardId ?? "", signal),
    enabled: authenticated && Boolean(dashboardId),
  });
  const filters = regional.intent.filters ?? [];
  const activeFilters = filters.map((filter) => `${filter.dimension}: ${filter.values.join(", ")}`);
  const resetFilters = useCallback(
    () => regional.setIntent((current) => ({ ...current, filters: [] })),
    [regional.setIntent],
  );
  const chooseRegion = useCallback((value: string) => {
    if (dashboardId && firstInsightDashboard.current !== dashboardId) {
      firstInsightDashboard.current = dashboardId;
      recordProductEvent({
        event_type: "insight",
        model_name: regional.intent.model,
        duration_ms: dashboardViewedAt.current === null
          ? undefined
          : Date.now() - dashboardViewedAt.current,
      }).catch((error: unknown) => setTelemetryError(
        error instanceof Error ? error.message : "Could not record dashboard telemetry.",
      ));
    }
    regional.setIntent((current) => ({
      ...current,
      filters: value ? [{ dimension: "region", operator: "eq", values: [value] }] : [],
    }));
    setTarget({ metric: "revenue", region: value || "all" });
  }, [dashboardId, regional.intent.model, regional.setIntent]);
  const logout = useCallback((sessionEnded = false) => {
    setAccessToken(null);
    queryClient.clear();
    initializedDashboard.current = false;
    restoredDashboard.current = null;
    trackedDashboard.current = null;
    firstInsightDashboard.current = null;
    dashboardViewedAt.current = null;
    setRestoreError(null);
    setTelemetryError(null);
    setGovernanceOpen(false);
    setTarget({ metric: "revenue" });
    setGlossaryRequest(null);
    setExplorerOpen(false);
    sharedLink.current = false;
    regional.setIntent(() => regionalIntent, true);
    const url = new URL(window.location.href);
    url.searchParams.delete("intent");
    window.history.replaceState(null, "", url);
    setLoginError(sessionEnded ? "Your session has ended. Sign in again." : null);
    setAuthenticated(false);
  }, [queryClient, regional.setIntent]);
  useEffect(() => {
    const sessionEnded = () => logout(true);
    window.addEventListener(SESSION_EXPIRED_EVENT, sessionEnded);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, sessionEnded);
  }, [logout]);

  if (!authenticated) {
    return (
      <main className="signin-shell">
        <div className="signin-card">
          <div className="brand-mark">C</div>
          <p className="eyebrow">Caliper · BI without the drift</p>
          <h1>Know what the number means.</h1>
          <p className="muted">
            {localPersonaEnabled
              ? "Choose a local demo persona. Access is short-lived and uses the same secured query path."
              : "Sign-in is managed by your deployment. Local demo personas are disabled here."}
          </p>
          {localPersonaEnabled ? (
            <>
              <label htmlFor="persona">Local persona</label>
              <select id="persona" value={persona} onChange={(event) => setPersona(event.currentTarget.value)}>
                {LOCAL_PERSONAS.map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
              <button type="button" className="primary-button full-width" onClick={login}>
                Continue securely
              </button>
              {loginError && <p className="error-text" role="alert">{loginError}</p>}
            </>
          ) : (
            <p className="muted">Configure your identity provider to enable dashboard access.</p>
          )}
        </div>
      </main>
    );
  }

  const selectedPersona = LOCAL_PERSONAS.find((item) => item.value === persona)?.label ?? "Signed in";
  const annotationFilterContext = target.metric === "cohort_loss_or_churn_rate"
    ? { filters: cohort.intent.filters ?? [], as_of_date: cohort.intent.as_of_date }
    : { region: filters[0]?.values[0] ?? "all" };
  return (
    <>
      {telemetryError && <p className="dashboard-notice error-text" role="alert">Could not record usage telemetry: {telemetryError}</p>}
      {regional.intentError && <p className="dashboard-notice error-text" role="alert">{regional.intentError}</p>}
      {capabilities.error && <p className="dashboard-notice error-text" role="alert">Could not load access permissions: {capabilities.error.message}</p>}
      {dashboards.error && <p className="dashboard-notice error-text" role="alert">Could not load saved dashboards: {dashboards.error.message}</p>}
      {createDefault.error && <p className="dashboard-notice error-text" role="alert">Could not create the default dashboard: {createDefault.error.message} <button type="button" onClick={() => createDefault.mutate()}>Retry</button></p>}
      {saveDashboard.error && <p className="dashboard-notice error-text" role="alert">Could not save this view: {saveDashboard.error.message}</p>}
      {restoreError && <p className="dashboard-notice error-text" role="alert">{restoreError}</p>}
      <ProgressiveDashboard
        title={activeDashboard?.title ?? "Performance overview"}
        eyebrow={localPersonaEnabled ? selectedPersona : "Signed in"}
        actions={
          <>
            <GlossaryLookup request={glossaryRequest} />
            <button type="button" className="quiet-button" onClick={() => setExplorerOpen(true)}>
              Open Explorer
            </button>
            <button type="button" className="quiet-button" onClick={() => setGovernanceOpen(true)}>
              Governance
            </button>
            {canCreateDashboard && (
              <button
                type="button"
                className="quiet-button"
                disabled={!activeDashboard?.can_edit || saveDashboard.isPending}
                onClick={() => saveDashboard.mutate()}
              >
                {saveDashboard.isPending ? "Saving…" : "Save view"}
              </button>
            )}
            <button type="button" className="quiet-button" onClick={() => logout()}>Sign out</button>
          </>
        }
        kpis={
          <>
            <KpiCard
              title="Revenue"
              metric="revenue"
              result={summary.data}
              direction="higher_is_better"
              isPending={summary.isPending}
              isFetching={summary.isFetching}
              error={summary.error}
              onRetry={() => void summary.refetch()}
              trend={metricTrend(revenueTrend.data, "revenue")}
              onGlossarySelect={openGlossary}
            />
            <KpiCard
              title="Orders"
              metric="order_count"
              result={summary.data}
              direction="higher_is_better"
              isPending={summary.isPending}
              isFetching={summary.isFetching}
              error={summary.error}
              onRetry={() => void summary.refetch()}
              trend={metricTrend(revenueTrend.data, "order_count")}
              onGlossarySelect={openGlossary}
            />
            <KpiCard
              title="Active cohort balance"
              metric="active_volume"
              result={activity.data}
              direction="higher_is_better"
              isPending={activity.isPending}
              isFetching={activity.isFetching}
              error={activity.error}
              onRetry={() => void activity.refetch()}
              trend={metricTrend(activityTrend.data, "active_volume")}
              onGlossarySelect={openGlossary}
            />
          </>
        }
        charts={
          <>
            <ChartTile
              title="Revenue by region"
              result={regional.data}
              isPending={regional.isPending}
              isFetching={regional.isFetching}
              error={regional.error}
              onRetry={() => void regional.refetch()}
              filters={activeFilters}
              onResetFilters={resetFilters}
              onGlossarySelect={openGlossary}
            >
              <Suspense fallback={<div className="tile-message">Loading chart…</div>}>
                <RegionChart result={regional.data} onSelect={chooseRegion} />
              </Suspense>
              <div className="tile-footer">
                <label>
                  Filter region
                  <select
                    value={String(filters[0]?.values[0] ?? "")}
                    onChange={(event) => chooseRegion(event.currentTarget.value)}
                  >
                    <option value="">All regions</option>
                    {["north", "south", "east", "west"].map((region) => (
                      <option key={region} value={region}>{region}</option>
                    ))}
                  </select>
                </label>
              </div>
            </ChartTile>
            <Suspense fallback={<div className="tile tile-message">Loading cohort chart…</div>}>
              <CohortMatrixTile
                result={cohort.data}
                isPending={cohort.isPending}
                isFetching={cohort.isFetching}
                error={cohort.error}
                onRetry={retryCohort}
                onSelectPoint={setTarget}
                onGlossarySelect={openGlossary}
              />
            </Suspense>
          </>
        }
      />
      {activeDashboard?.certification === "sandbox" && activeDashboard.expires_at && (
        <p className="sandbox-expiry">
          Sandbox dashboard · expires {new Date(activeDashboard.expires_at).toLocaleDateString()}
        </p>
      )}
      {saveDashboard.isSuccess && <p className="dashboard-notice success-text" role="status">View saved.</p>}
      <section className="annotations-section">
        <div>
          <p className="eyebrow">Context</p>
          <h2>Team annotations</h2>
          <p className="muted">Selected: {formatTarget(target)}</p>
        </div>
        {capabilities.data && (
          <PointAnnotation
            dashboardId={dashboardId}
            target={target}
            filterContext={annotationFilterContext}
            readOnly={!canAddAnnotation}
          />
        )}
        <div className="annotation-list">
          {annotations.data?.map((annotation) => (
            <article key={annotation.id}>
              <p>{annotation.note}</p>
              <small>{annotation.author_id} · {formatTarget(annotation.target)}</small>
            </article>
          ))}
          {annotations.data?.length === 0 && (
            <p className="muted">{canAddAnnotation ? "No notes yet. Add context for your team." : "No notes yet."}</p>
          )}
          {annotations.error && <p className="error-text" role="alert">Could not load annotations: {annotations.error.message}</p>}
        </div>
      </section>
      {explorerOpen && (
        <ExplorerDrawer intent={regional.intent} onClose={() => setExplorerOpen(false)} onGlossarySelect={openGlossary} />
      )}
      {governanceOpen && (
        <Phase4Panel intent={regional.intent} onClose={closeGovernance} />
      )}
    </>
  );
}

function formatTarget(target: Record<string, unknown>): string {
  const parts = [target.metric, target.region, target.origin_month];
  if (typeof target.age === "number") parts.push(`age ${target.age}`);
  if (typeof target.calendar_month === "string") parts.push(target.calendar_month);
  return parts.filter((part): part is string => typeof part === "string").join(" · ") || "dashboard";
}

function metricTrend(
  result: import("../api/client").QueryResult | undefined,
  metric: string,
): number[] {
  return (result?.data.columns[metric] ?? []).filter(
    (value): value is number => typeof value === "number",
  );
}

