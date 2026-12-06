import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { queryResult } from "../test/fixtures";
import { DashboardView } from "./DashboardView";

vi.mock("../api/client", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/client")>(),
  getAccessToken: vi.fn(),
  fetchCapabilities: vi.fn(),
  fetchDashboards: vi.fn(),
  createDashboard: vi.fn(),
  updateDashboard: vi.fn(),
  fetchAnnotations: vi.fn(),
  createAnnotation: vi.fn(),
  fetchCatalog: vi.fn(),
  executeQuery: vi.fn(),
  recordProductEvent: vi.fn(),
}));
vi.mock("../components/tiles/RegionChart", () => ({ default: () => <div>Region chart</div> }));
vi.mock("../components/tiles/CohortMatrixTile", () => ({
  CohortMatrixTile: () => <div>Cohort chart</div>,
}));

beforeEach(() => {
  vi.mocked(api.recordProductEvent).mockResolvedValue({ status: "recorded" });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  sessionStorage.clear();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
  window.history.replaceState(null, "", "/");
});

function renderInsightDashboard(canAddAnnotation = false) {
  class TestIntersectionObserver {
    observe() {}
    disconnect() {}
  }
  vi.stubGlobal("IntersectionObserver", TestIntersectionObserver);
  vi.mocked(api.getAccessToken).mockReturnValue("token");
  vi.mocked(api.fetchCapabilities).mockResolvedValue({
    can_create_dashboard: false, can_add_annotation: canAddAnnotation, can_run_security_canary: false,
  });
  vi.mocked(api.fetchDashboards).mockResolvedValue([{
    id: "shared", owner_id: "other", title: "Shared",
    definition: { filters: [], tiles: [] }, certification: "operational",
    expires_at: null, can_edit: false,
  }]);
  vi.mocked(api.fetchAnnotations).mockResolvedValue([]);
  vi.mocked(api.fetchCatalog).mockResolvedValue({ semantic_version: "test", models: [], glossary: [] });
  vi.mocked(api.executeQuery).mockResolvedValue(queryResult());
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={queryClient}><DashboardView /></QueryClientProvider>);
}

it("records dwell only after ten continuous visible seconds with a result", async () => {
  let visibility: DocumentVisibilityState = "hidden";
  let now = 0;
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
  vi.spyOn(Date, "now").mockImplementation(() => now);
  renderInsightDashboard();
  await waitFor(() => expect(screen.getByText("10")).toBeTruthy());
  await waitFor(() => expect(api.recordProductEvent).toHaveBeenCalledWith(
    expect.objectContaining({ event_type: "dashboard_view" }),
  ));

  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  visibility = "visible";
  fireEvent(document, new Event("visibilitychange"));
  now = 5_000;
  act(() => vi.advanceTimersByTime(5_000));
  visibility = "hidden";
  fireEvent(document, new Event("visibilitychange"));
  now = 20_000;
  act(() => vi.advanceTimersByTime(15_000));
  expect(vi.mocked(api.recordProductEvent).mock.calls.some(([event]) => event.event_type === "insight"))
    .toBe(false);

  visibility = "visible";
  fireEvent(document, new Event("visibilitychange"));
  now = 29_999;
  act(() => vi.advanceTimersByTime(9_999));
  expect(vi.mocked(api.recordProductEvent).mock.calls.some(([event]) => event.event_type === "insight"))
    .toBe(false);
  now = 30_000;
  act(() => vi.advanceTimersByTime(1));
  expect(api.recordProductEvent).toHaveBeenCalledWith(expect.objectContaining({
    event_type: "insight", insight_kind: "dwell", duration_ms: 30_000,
    dashboard_id: "shared", session_id: expect.any(String),
  }));
});

it("does not record dwell while dashboard queries are still loading", async () => {
  vi.mocked(api.getAccessToken).mockReturnValue("token");
  vi.mocked(api.fetchCapabilities).mockResolvedValue({
    can_create_dashboard: false, can_add_annotation: false, can_run_security_canary: false,
  });
  vi.mocked(api.fetchDashboards).mockResolvedValue([{
    id: "shared", owner_id: "other", title: "Shared",
    definition: { filters: [], tiles: [] }, certification: "operational",
    expires_at: null, can_edit: false,
  }]);
  vi.mocked(api.fetchAnnotations).mockResolvedValue([]);
  vi.mocked(api.fetchCatalog).mockResolvedValue({ semantic_version: "test", models: [], glossary: [] });
  vi.mocked(api.executeQuery).mockImplementation(() => new Promise(() => {}));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={queryClient}><DashboardView /></QueryClientProvider>);
  await waitFor(() => expect(api.recordProductEvent).toHaveBeenCalledWith(
    expect.objectContaining({ event_type: "dashboard_view" }),
  ));
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  act(() => vi.advanceTimersByTime(10_000));
  expect(vi.mocked(api.recordProductEvent).mock.calls.some(([event]) => event.event_type === "insight"))
    .toBe(false);
});

it("pauses dashboard dwell while a workspace covers the dashboard", async () => {
  let visibility: DocumentVisibilityState = "hidden";
  let now = 0;
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
  vi.spyOn(Date, "now").mockImplementation(() => now);
  renderInsightDashboard();
  await waitFor(() => expect(screen.getByText("10")).toBeTruthy());
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  visibility = "visible";
  fireEvent(document, new Event("visibilitychange"));
  now = 5_000;
  act(() => vi.advanceTimersByTime(5_000));
  fireEvent.click(screen.getByRole("button", { name: "Open Explorer" }));
  now = 15_000;
  act(() => vi.advanceTimersByTime(10_000));
  expect(vi.mocked(api.recordProductEvent).mock.calls.some(([event]) => event.event_type === "insight"))
    .toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Close explorer" }));
  now = 25_000;
  act(() => vi.advanceTimersByTime(10_000));
  expect(api.recordProductEvent).toHaveBeenCalledWith(expect.objectContaining({
    event_type: "insight", insight_kind: "dwell", duration_ms: 25_000,
  }));
});

it("reports and excludes first-insight timings beyond the supported range", async () => {
  let now = 0;
  vi.spyOn(Date, "now").mockImplementation(() => now);
  renderInsightDashboard();
  await waitFor(() => expect(api.recordProductEvent).toHaveBeenCalledWith(
    expect.objectContaining({ event_type: "dashboard_view" }),
  ));
  now = 86_400_001;
  fireEvent.change(screen.getByLabelText("Filter region"), { target: { value: "north" } });
  expect(screen.getByRole("alert").textContent).toContain(
    "First-insight timing is outside the 24-hour measurement range.",
  );
  expect(vi.mocked(api.recordProductEvent).mock.calls.some(([event]) => event.event_type === "insight"))
    .toBe(false);
});

it("retains the first drill-down until the dashboard session opens", async () => {
  let finishOpening: (value: { status: string }) => void = () => {
    throw new Error("Dashboard session did not start");
  };
  vi.mocked(api.recordProductEvent).mockImplementation((event) =>
    event.event_type === "dashboard_view"
      ? new Promise((resolve) => { finishOpening = resolve; })
      : Promise.resolve({ status: "recorded" }),
  );
  renderInsightDashboard();
  await waitFor(() => expect(api.recordProductEvent).toHaveBeenCalledWith(
    expect.objectContaining({ event_type: "dashboard_view" }),
  ));
  fireEvent.change(screen.getByLabelText("Filter region"), { target: { value: "north" } });
  expect(vi.mocked(api.recordProductEvent).mock.calls.some(([event]) => event.event_type === "insight"))
    .toBe(false);

  await act(async () => finishOpening({ status: "recorded" }));
  await waitFor(() => expect(api.recordProductEvent).toHaveBeenCalledWith(expect.objectContaining({
    event_type: "insight", insight_kind: "drilldown",
    dashboard_id: "shared", session_id: expect.any(String),
  })));
  fireEvent.change(screen.getByLabelText("Filter region"), { target: { value: "south" } });
  expect(vi.mocked(api.recordProductEvent).mock.calls.filter(([event]) => event.event_type === "insight"))
    .toHaveLength(1);
});

it("records an annotation insight only after the note is saved", async () => {
  let finishSaving: (value: api.AnnotationRecord) => void = () => {
    throw new Error("Annotation did not start");
  };
  vi.mocked(api.createAnnotation).mockReturnValue(new Promise((resolve) => { finishSaving = resolve; }));
  renderInsightDashboard(true);
  await waitFor(() => expect(api.recordProductEvent).toHaveBeenCalledWith(
    expect.objectContaining({ event_type: "dashboard_view" }),
  ));
  fireEvent.change(await screen.findByLabelText("Add a contextual note"), { target: { value: "Context" } });
  fireEvent.click(screen.getByRole("button", { name: "Add note" }));
  expect(vi.mocked(api.recordProductEvent).mock.calls.some(([event]) => event.event_type === "insight"))
    .toBe(false);
  await act(async () => finishSaving({
    id: "note", dashboard_id: "shared", author_id: "viewer",
    target: {}, note: "Context", filter_context: {},
  }));
  await waitFor(() => expect(api.recordProductEvent).toHaveBeenCalledWith(expect.objectContaining({
    event_type: "insight", insight_kind: "annotation",
    dashboard_id: "shared", session_id: expect.any(String),
  })));
});

it("records visible tiles and only treats a session close as spinner abandonment", async () => {
  class TestIntersectionObserver {
    constructor(private callback: (entries: Array<{ isIntersecting: boolean }>) => void) {}
    observe() {
      queueMicrotask(() => this.callback([{ isIntersecting: true }]));
    }
    disconnect() {}
  }
  vi.stubGlobal("IntersectionObserver", TestIntersectionObserver);
  vi.mocked(api.getAccessToken).mockReturnValue("token");
  vi.mocked(api.fetchCapabilities).mockResolvedValue({
    can_create_dashboard: false, can_add_annotation: false, can_run_security_canary: false,
  });
  vi.mocked(api.fetchDashboards).mockResolvedValue([{
    id: "shared", owner_id: "other", title: "Shared",
    definition: {
      filters: [],
      tiles: [{ id: "revenue-kpi", model: "orders", metrics: ["revenue"] }],
    },
    certification: "operational", expires_at: null, can_edit: false,
  }]);
  vi.mocked(api.fetchAnnotations).mockResolvedValue([]);
  vi.mocked(api.fetchCatalog).mockResolvedValue({ semantic_version: "test", models: [], glossary: [] });
  vi.mocked(api.executeQuery).mockImplementation(() => new Promise(() => {}));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  render(<QueryClientProvider client={queryClient}><DashboardView /></QueryClientProvider>);
  await waitFor(() => expect(api.recordProductEvent).toHaveBeenCalledWith(
    expect.objectContaining({ event_type: "tile_view", tile_id: "revenue-kpi" }),
  ));
  const pendingQuery = queryClient.getQueryCache().findAll({ queryKey: ["query-intent"] })[0];
  await act(async () => queryClient.cancelQueries({ queryKey: pendingQuery.queryKey, exact: true }));
  expect(vi.mocked(api.recordProductEvent).mock.calls.some(
    ([event]) => event.event_type === "session_closed",
  )).toBe(false);
  fireEvent(window, new Event("pagehide"));
  await waitFor(() => expect(api.recordProductEvent).toHaveBeenCalledWith(
    expect.objectContaining({ event_type: "session_closed", spinner_active: true }),
    true,
  ));
});

it("creates and saves an owned view when another tenant colleague has a dashboard", async () => {
  vi.stubEnv("VITE_LOCAL_DEMO", "true");
  sessionStorage.setItem("caliper_persona", "acme_executive");
  const colleague: api.DashboardRecord = {
    id: "colleague", owner_id: "other", title: "Shared",
    definition: { filters: [{ dimension: "region", operator: "eq", values: ["north"] }] },
    certification: "sandbox", expires_at: null, can_edit: false,
  };
  const own: api.DashboardRecord = {
    ...colleague, id: "mine", owner_id: "me", can_edit: true, definition: {},
  };
  let finishCreating: (value: api.DashboardRecord) => void = () => {
    throw new Error("Dashboard creation did not start");
  };
  vi.mocked(api.getAccessToken).mockReturnValue("token");
  vi.mocked(api.fetchCapabilities).mockResolvedValue({
    can_create_dashboard: true, can_add_annotation: true, can_run_security_canary: false,
  });
  vi.mocked(api.fetchDashboards).mockResolvedValueOnce([colleague]).mockResolvedValue([colleague, own]);
  vi.mocked(api.createDashboard).mockReturnValue(new Promise((resolve) => { finishCreating = resolve; }));
  vi.mocked(api.updateDashboard).mockResolvedValue(own);
  vi.mocked(api.fetchAnnotations).mockResolvedValue([]);
  vi.mocked(api.fetchCatalog).mockResolvedValue({ semantic_version: "test", models: [], glossary: [] });
  vi.mocked(api.executeQuery).mockResolvedValue(queryResult());
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  render(<QueryClientProvider client={queryClient}><DashboardView /></QueryClientProvider>);
  await waitFor(() => expect(api.createDashboard).toHaveBeenCalledOnce());
  await waitFor(() => expect((screen.getByLabelText("Filter region") as HTMLSelectElement).value).toBe("north"));
  await act(async () => finishCreating(own));
  await waitFor(() => expect((screen.getByLabelText("Filter region") as HTMLSelectElement).value).toBe(""));
  const save = await screen.findByRole("button", { name: "Save view" });
  await waitFor(() => expect(save.hasAttribute("disabled")).toBe(false));
  fireEvent.click(save);
  await waitFor(() => expect(api.updateDashboard).toHaveBeenCalledWith(
    "mine", "Shared", expect.objectContaining({ filters: [] }),
  ));
});

it("honors server read-only capabilities even for a normally writable local persona", async () => {
  vi.stubEnv("VITE_LOCAL_DEMO", "true");
  sessionStorage.setItem("caliper_persona", "acme_analyst");
  vi.mocked(api.getAccessToken).mockReturnValue("token");
  vi.mocked(api.fetchCapabilities).mockResolvedValue({
    can_create_dashboard: false, can_add_annotation: false, can_run_security_canary: false,
  });
  vi.mocked(api.fetchDashboards).mockResolvedValue([{
    id: "shared", owner_id: "other", title: "Shared",
    definition: { filters: [] }, certification: "sandbox", expires_at: null, can_edit: false,
  }]);
  vi.mocked(api.fetchAnnotations).mockResolvedValue([]);
  vi.mocked(api.fetchCatalog).mockResolvedValue({ semantic_version: "test", models: [], glossary: [] });
  vi.mocked(api.executeQuery).mockResolvedValue(queryResult());
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  render(<QueryClientProvider client={queryClient}><DashboardView /></QueryClientProvider>);
  expect(await screen.findByText("Read-only access: annotations cannot be added.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Save view" })).toBeNull();
  expect(screen.queryByRole("textbox", { name: "Add a contextual note" })).toBeNull();
  expect(api.createDashboard).not.toHaveBeenCalled();
});

it("surfaces capability failures and does not offer unverified writes", async () => {
  vi.mocked(api.getAccessToken).mockReturnValue("token");
  vi.mocked(api.fetchCapabilities).mockRejectedValue(new Error("permissions unavailable"));
  vi.mocked(api.fetchDashboards).mockResolvedValue([{
    id: "shared", owner_id: "other", title: "Shared",
    definition: { filters: [] }, certification: "sandbox", expires_at: null, can_edit: false,
  }]);
  vi.mocked(api.fetchAnnotations).mockResolvedValue([]);
  vi.mocked(api.fetchCatalog).mockResolvedValue({ semantic_version: "test", models: [], glossary: [] });
  vi.mocked(api.executeQuery).mockResolvedValue(queryResult());
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

  render(<QueryClientProvider client={queryClient}><DashboardView /></QueryClientProvider>);
  expect(await screen.findByText(/Could not load access permissions: permissions unavailable/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Save view" })).toBeNull();
  expect(screen.queryByRole("textbox", { name: "Add a contextual note" })).toBeNull();
  expect(api.createDashboard).not.toHaveBeenCalled();
});
