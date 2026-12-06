import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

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

const TILE_INVENTORY = [
  { id: "revenue-kpi", model: "orders", metrics: ["revenue"] },
  { id: "orders-kpi", model: "orders", metrics: ["order_count"] },
  { id: "active-volume-kpi", model: "cohort_performance", metrics: ["active_volume"] },
  { id: "revenue-by-region", model: "orders", metrics: ["revenue"] },
  { id: "cohort-matrix", model: "cohort_performance", metrics: ["cohort_loss_or_churn_rate", "active_volume"] },
];

interface DashboardSession {
  id: string;
  dashboardId: string;
  opened: boolean;
  closed: boolean;
  startedAt: number;
  insight: { kind: InsightKind; durationMs: number } | null;
  insightSent: boolean;
}

type InsightKind = "dwell" | "drilldown" | "annotation";

export function DashboardView() {
  const queryClient = useQueryClient();
  const [authenticated, setAuthenticated] = useState(() => Boolean(getAccessToken()));
  const [persona, setPersona] = useState<string>(() => sessionStorage.getItem("caliper_persona") ?? "acme_analyst");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [restoreError, setRestoreError] = useState<string | null>(null);
  const [explorerOpen, setExplorerOpen] = useState(false);
  const [governanceOpen, setGovernanceOpen] = useState(false);
  const [telemetryError, setTelemetryError] = useState<string | null>(null);
  const [dashboardSession, setDashboardSession] = useState<string | null>(null);
  const [sessionEpoch, setSessionEpoch] = useState(0);
  const [glossaryRequest, setGlossaryRequest] = useState<{ term: string } | null>(null);
  const [target, setTarget] = useState<Record<string, unknown>>({ metric: "revenue" });
  const initializedDashboard = useRef(false);
  const restoredDashboard = useRef<string | null>(null);
  const trackedDashboard = useRef<string | null>(null);
  const sessionRef = useRef<DashboardSession | null>(null);
  const spinnerActive = useRef(false);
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
  spinnerActive.current = [summary, regional, activity, cohort]
    .some((query) => query.isFetching);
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
      tiles: TILE_INVENTORY,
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
  const reportInsight = useCallback((kind: InsightKind) => {
    const session = sessionRef.current;
    if (!session || session.closed || session.insightSent) return;
    if (!session.insight) {
      const durationMs = Date.now() - session.startedAt;
      if (durationMs < 0 || durationMs > 86_400_000) {
        session.insightSent = true;
        setTelemetryError("First-insight timing is outside the 24-hour measurement range.");
        return;
      }
      session.insight = { kind, durationMs };
    }
    if (!session.opened) return;
    session.insightSent = true;
    recordProductEvent({
      event_type: "insight",
      model_name: regional.intent.model,
      dashboard_id: session.dashboardId,
      session_id: session.id,
      insight_kind: session.insight.kind,
      duration_ms: session.insight.durationMs,
    }).catch((error: unknown) => {
      session.insightSent = false;
      if (sessionRef.current === session) {
        setTelemetryError(
          error instanceof Error ? error.message : "Could not record dashboard insight.",
        );
      }
    });
  }, [regional.intent.model]);
  const closeSession = useCallback(() => {
    const session = sessionRef.current;
    if (!session || session.closed) return;
    session.closed = true;
    if (!session.opened) return;
    recordProductEvent({
      event_type: "session_closed",
      dashboard_id: session.dashboardId,
      session_id: session.id,
      spinner_active: spinnerActive.current,
    }, true).catch((error: unknown) => setTelemetryError(
      error instanceof Error ? error.message : "Could not record dashboard session close.",
    ));
  }, []);
  useEffect(() => {
    const hide = () => closeSession();
    const show = (event: PageTransitionEvent) => {
      if (event.persisted && sessionRef.current?.closed) {
        sessionRef.current = null;
        trackedDashboard.current = null;
        setDashboardSession(null);
        setSessionEpoch((current) => current + 1);
      }
    };
    window.addEventListener("pagehide", hide);
    window.addEventListener("pageshow", show);
    return () => {
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("pageshow", show);
    };
  }, [closeSession]);
  useEffect(() => {
    if (!authenticated || !dashboardId || trackedDashboard.current === dashboardId) return;
    closeSession();
    trackedDashboard.current = dashboardId;
    const session: DashboardSession = {
      id: crypto.randomUUID(), dashboardId, opened: false, closed: false,
      startedAt: Date.now(), insight: null, insightSent: false,
    };
    sessionRef.current = session;
    setDashboardSession(null);
    recordProductEvent({
      event_type: "dashboard_view",
      model_name: regional.intent.model,
      dashboard_id: dashboardId,
      session_id: session.id,
    }).then(() => {
      if (sessionRef.current === session && !session.closed) {
        session.opened = true;
        setDashboardSession(session.id);
        if (session.insight) reportInsight(session.insight.kind);
      }
    })
      .catch((error: unknown) => setTelemetryError(
        error instanceof Error ? error.message : "Could not record dashboard telemetry.",
      ));
  }, [authenticated, dashboardId, regional.intent.model, sessionEpoch, closeSession, reportInsight]);
  const hasDashboardResult = Boolean(summary.data || regional.data || activity.data || cohort.data);
  useEffect(() => {
    const session = sessionRef.current;
    if (
      !dashboardId || !hasDashboardResult || explorerOpen || governanceOpen ||
      session?.dashboardId !== dashboardId || session.closed
    ) return;
    let timer: number | undefined;
    const updateVisibility = () => {
      window.clearTimeout(timer);
      if (document.visibilityState === "visible") {
        timer = window.setTimeout(() => reportInsight("dwell"), 10_000);
      }
    };
    updateVisibility();
    document.addEventListener("visibilitychange", updateVisibility);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", updateVisibility);
    };
  }, [dashboardId, hasDashboardResult, explorerOpen, governanceOpen, sessionEpoch, reportInsight]);
  const reportTileView = useCallback((tileId: string) => {
    const session = sessionRef.current;
    if (!session?.opened || session.closed) return;
    recordProductEvent({
      event_type: "tile_view",
      dashboard_id: session.dashboardId,
      session_id: session.id,
      tile_id: tileId,
    }).catch((error: unknown) => setTelemetryError(
      error instanceof Error ? error.message : "Could not record tile view.",
    ));
  }, []);
  const inventoryIds = new Set(
    Array.isArray(activeDashboard?.definition.tiles)
      ? activeDashboard.definition.tiles.flatMap((tile: unknown) =>
        typeof tile === "object" && tile !== null && "id" in tile && typeof tile.id === "string"
          ? [tile.id]
          : [])
      : [],
  );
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
        tiles: TILE_INVENTORY,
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
    reportInsight("drilldown");
    regional.setIntent((current) => ({
      ...current,
      filters: value ? [{ dimension: "region", operator: "eq", values: [value] }] : [],
    }));
    setTarget({ metric: "revenue", region: value || "all" });
  }, [reportInsight, regional.setIntent]);
  const logout = useCallback((sessionEnded = false) => {
    closeSession();
    setAccessToken(null);
    queryClient.clear();
    initializedDashboard.current = false;
    restoredDashboard.current = null;
    trackedDashboard.current = null;
    sessionRef.current = null;
    setDashboardSession(null);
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
  }, [closeSession, queryClient, regional.setIntent]);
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
            <TrackedTile id="revenue-kpi" active={Boolean(dashboardSession) && inventoryIds.has("revenue-kpi")} onVisible={reportTileView} onError={setTelemetryError}>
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
            </TrackedTile>
            <TrackedTile id="orders-kpi" active={Boolean(dashboardSession) && inventoryIds.has("orders-kpi")} onVisible={reportTileView} onError={setTelemetryError}>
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
            </TrackedTile>
            <TrackedTile id="active-volume-kpi" active={Boolean(dashboardSession) && inventoryIds.has("active-volume-kpi")} onVisible={reportTileView} onError={setTelemetryError}>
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
            </TrackedTile>
          </>
        }
        charts={
          <>
            <TrackedTile id="revenue-by-region" active={Boolean(dashboardSession) && inventoryIds.has("revenue-by-region")} onVisible={reportTileView} onError={setTelemetryError}>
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
            </TrackedTile>
            <TrackedTile id="cohort-matrix" active={Boolean(dashboardSession) && inventoryIds.has("cohort-matrix")} onVisible={reportTileView} onError={setTelemetryError}>
            <Suspense fallback={<div className="tile tile-message">Loading cohort chart…</div>}>
              <CohortMatrixTile
                result={cohort.data}
                isPending={cohort.isPending}
                isFetching={cohort.isFetching}
                error={cohort.error}
                onRetry={retryCohort}
                onSelectPoint={(point) => {
                  reportInsight("drilldown");
                  setTarget(point);
                }}
                onGlossarySelect={openGlossary}
              />
            </Suspense>
            </TrackedTile>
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
            onSaved={(savedDashboardId) => {
              if (sessionRef.current?.dashboardId === savedDashboardId) reportInsight("annotation");
            }}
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
        <ExplorerDrawer
          intent={regional.intent}
          onClose={() => setExplorerOpen(false)}
          onGlossarySelect={openGlossary}
          onExplore={() => reportInsight("drilldown")}
        />
      )}
      {governanceOpen && (
        <Phase4Panel intent={regional.intent} onClose={closeGovernance} />
      )}
    </>
  );
}

function TrackedTile({
  id, active, onVisible, onError, children,
}: {
  id: string;
  active: boolean;
  onVisible: (id: string) => void;
  onError: (message: string) => void;
  children: ReactNode;
}) {
  const element = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!active || !element.current) return;
    if (typeof IntersectionObserver === "undefined") {
      onError("Tile view tracking is unavailable in this browser.");
      return;
    }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        onVisible(id);
        observer.disconnect();
      }
    });
    observer.observe(element.current);
    return () => observer.disconnect();
  }, [active, id, onVisible, onError]);
  return <div ref={element}>{children}</div>;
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

