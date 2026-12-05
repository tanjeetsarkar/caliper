import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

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
  fetchCatalog: vi.fn(),
  executeQuery: vi.fn(),
}));
vi.mock("../components/tiles/RegionChart", () => ({ default: () => <div>Region chart</div> }));
vi.mock("../components/tiles/CohortMatrixTile", () => ({
  CohortMatrixTile: () => <div>Cohort chart</div>,
}));

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  vi.unstubAllEnvs();
  vi.resetAllMocks();
  window.history.replaceState(null, "", "/");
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
    can_create_dashboard: true, can_add_annotation: true,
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
    can_create_dashboard: false, can_add_annotation: false,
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
