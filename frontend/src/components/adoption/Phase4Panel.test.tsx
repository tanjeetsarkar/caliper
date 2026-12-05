import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import {
  createMetricDraft,
  fetchApprovals,
  fetchCatalog,
  fetchFrozenSnapshots,
  fetchMetricDrafts,
  fetchReconciliations,
  fetchSloHealth,
  type MetricDraftRecord,
} from "../../api/client";
import { initialIntent } from "../../test/fixtures";
import { Phase4Panel } from "./Phase4Panel";

vi.mock("../../api/client", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../api/client")>(),
  createFrozenSnapshot: vi.fn(),
  createMetricDraft: vi.fn(),
  createReconciliation: vi.fn(),
  decideApproval: vi.fn(),
  explainReconciliation: vi.fn(),
  exportCsv: vi.fn(),
  exportMetricDraftYaml: vi.fn(),
  fetchApprovals: vi.fn(),
  fetchCatalog: vi.fn(),
  fetchFrozenSnapshot: vi.fn(),
  fetchFrozenSnapshots: vi.fn(),
  fetchMetricDrafts: vi.fn(),
  fetchReconciliations: vi.fn(),
  fetchSloHealth: vi.fn(),
  previewMetricDraft: vi.fn(),
  proposeMetricDraft: vi.fn(),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("creates a metric draft and supports keyboard navigation between governance tabs", async () => {
  const created: MetricDraftRecord = {
    id: "draft-1",
    model: "orders",
    name: "average_revenue",
    status: "draft",
    definition: {},
  };
  vi.mocked(createMetricDraft).mockResolvedValue(created);
  vi.mocked(fetchCatalog).mockResolvedValue({
    semantic_version: "test-version",
    models: [{
      name: "orders",
      label: "Orders",
      description: "",
      owner: "Finance",
      certification_tier: "operational",
      dimensions: [],
      metrics: [{
        name: "revenue",
        label: "Revenue",
        type: "sum",
        direction: "higher_is_better",
        terminology: {},
      }],
    }],
    glossary: [{
      id: "revenue",
      label: "Revenue",
      synonyms: [],
      owner: "Finance",
      audiences: { stakeholder: "", analyst: "", developer: "" },
    }],
  });
  vi.mocked(fetchMetricDrafts).mockResolvedValue([]);
  vi.mocked(fetchApprovals).mockResolvedValue([]);
  vi.mocked(fetchFrozenSnapshots).mockResolvedValue([]);
  vi.mocked(fetchReconciliations).mockResolvedValue([]);
  vi.mocked(fetchSloHealth).mockResolvedValue({
    window: { days: 30, timezone: "UTC" },
    system: {},
    governance: {},
    adoption: {},
    alerts: [],
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={queryClient}>
      <Phase4Panel intent={initialIntent} onClose={vi.fn()} />
    </QueryClientProvider>,
  );

  await screen.findByText("Create a metric draft");
  await user.type(screen.getByLabelText("Metric name"), "average_revenue");
  await user.type(screen.getByLabelText("Display label"), "Average revenue");
  await user.selectOptions(screen.getByLabelText("Source metric"), "revenue");
  await user.type(screen.getByLabelText("Owner"), "Finance");
  await user.type(
    screen.getByLabelText("Stakeholder summary"),
    "Average revenue per order.",
  );
  await user.type(
    screen.getByLabelText("Analyst guidance"),
    "Average order revenue over the selected period.",
  );
  await user.selectOptions(screen.getByLabelText("Glossary references"), "revenue");
  await user.click(screen.getByRole("button", { name: "Create draft" }));

  await waitFor(() => expect(createMetricDraft).toHaveBeenCalledWith(
    expect.objectContaining({
      model: "orders",
      name: "average_revenue",
      source_metric: "revenue",
      glossary_refs: ["revenue"],
    }),
  ));
  fireEvent.keyDown(screen.getByRole("tab", { name: "Metric drafts" }), { key: "ArrowRight" });
  expect(
    screen.getByRole("tab", { name: "Approvals" }).getAttribute("aria-selected"),
  ).toBe("true");
});
