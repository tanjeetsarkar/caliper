import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import {
  activateSemanticRelease,
  createFrozenSnapshot,
  createMetricDraft,
  createSpreadsheetRefreshCode,
  decideApproval,
  exportCsv,
  fetchApprovals,
  fetchCatalog,
  fetchCapabilities,
  fetchFrozenSnapshots,
  fetchMetricDrafts,
  fetchReconciliations,
  fetchSemanticReleaseFiles,
  fetchSemanticReleases,
  fetchSloHealth,
  proposeMetricDraft,
  type MetricDraftRecord,
} from "../../api/client";
import { initialIntent } from "../../test/fixtures";
import { Phase4Panel } from "./Phase4Panel";

vi.mock("../../api/client", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../api/client")>(),
  createFrozenSnapshot: vi.fn(),
  createMetricDraft: vi.fn(),
  createReconciliation: vi.fn(),
  createSpreadsheetRefreshCode: vi.fn(),
  activateSemanticRelease: vi.fn(),
  decideApproval: vi.fn(),
  explainReconciliation: vi.fn(),
  exportCsv: vi.fn(),
  exportMetricDraftYaml: vi.fn(),
  fetchApprovals: vi.fn(),
  fetchCatalog: vi.fn(),
  fetchCapabilities: vi.fn(),
  fetchFrozenSnapshot: vi.fn(),
  fetchFrozenSnapshots: vi.fn(),
  fetchMetricDrafts: vi.fn(),
  fetchReconciliations: vi.fn(),
  fetchSemanticReleaseFiles: vi.fn(),
  fetchSemanticReleases: vi.fn(),
  fetchSloHealth: vi.fn(),
  previewMetricDraft: vi.fn(),
  proposeMetricDraft: vi.fn(),
  runSecurityCanary: vi.fn(),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("preserves the selected query when freezing and exporting", async () => {
  vi.mocked(fetchCapabilities).mockResolvedValue({
    can_create_dashboard: false, can_add_annotation: false, can_run_security_canary: false,
  });
  vi.mocked(fetchCatalog).mockResolvedValue({
    semantic_version: "test-version", models: [], glossary: [],
  });
  vi.mocked(fetchMetricDrafts).mockResolvedValue([]);
  vi.mocked(fetchSloHealth).mockResolvedValue({
    window: { days: 30, timezone: "UTC" },
    system: {}, governance: {}, adoption: {}, alerts: [],
  });
  vi.mocked(createFrozenSnapshot).mockResolvedValue({ approval_id: "approval", status: "pending" });
  vi.mocked(createSpreadsheetRefreshCode).mockResolvedValue({
    code: "one-use-code",
    expires_at: new Date(Date.now() + 60_000).toISOString(),
  });
  vi.mocked(exportCsv).mockImplementation(() => new Promise(() => {}));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={queryClient}>
      <Phase4Panel intent={initialIntent} onClose={vi.fn()} />
    </QueryClientProvider>,
  );

  const freezeButton = screen.getByRole("button", { name: "Request frozen result approval" });
  expect(freezeButton.hasAttribute("disabled")).toBe(true);
  fireEvent.change(screen.getByLabelText("Snapshot as-of date"), {
    target: { value: "2025-11-30" },
  });
  await user.click(freezeButton);
  await waitFor(() => expect(createFrozenSnapshot).toHaveBeenCalledWith(
    expect.objectContaining({
      dimensions: initialIntent.dimensions,
      metrics: initialIntent.metrics,
      order_by: initialIntent.order_by,
      limit: initialIntent.limit,
      as_of_date: "2025-11-30",
    }),
  ));
  await user.click(screen.getByRole("tab", { name: "Health & adoption" }));
  await user.click(screen.getByRole("button", { name: "Generate spreadsheet refresh code" }));
  await waitFor(() => expect(createSpreadsheetRefreshCode).toHaveBeenCalledWith(
    expect.objectContaining({ dimensions: initialIntent.dimensions, metrics: initialIntent.metrics }),
  ));
  expect((await screen.findByLabelText("One-use refresh code") as HTMLInputElement).value).toBe("one-use-code");
  await user.click(screen.getByRole("button", { name: "Export CSV" }));
  await waitFor(() => expect(exportCsv).toHaveBeenCalledWith(
    expect.objectContaining({
      dimensions: initialIntent.dimensions,
      metrics: initialIntent.metrics,
      order_by: initialIntent.order_by,
      as_of_date: initialIntent.as_of_date,
    }),
    expect.any(AbortSignal),
  ));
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
      }, {
        name: "order_count",
        label: "Orders",
        type: "count",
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
  vi.mocked(fetchSemanticReleases).mockResolvedValue([]);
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
  await user.selectOptions(screen.getByLabelText("Aggregation"), "ratio");
  await user.selectOptions(screen.getByLabelText("Numerator metric"), "revenue");
  await user.selectOptions(screen.getByLabelText("Denominator metric"), "order_count");
  await user.click(screen.getByRole("button", { name: "Create draft" }));
  await waitFor(() => expect(createMetricDraft).toHaveBeenLastCalledWith(
    expect.objectContaining({
      aggregation: "ratio",
      source_metric: "revenue",
      denominator_metric: "order_count",
    }),
  ));
  fireEvent.keyDown(screen.getByRole("tab", { name: "Metric drafts" }), { key: "ArrowRight" });
  expect(
    screen.getByRole("tab", { name: "Approvals" }).getAttribute("aria-selected"),
  ).toBe("true");
});

it("reuses the persisted proposal key after reopening a draft", async () => {
  vi.mocked(fetchCatalog).mockResolvedValue({
    semantic_version: "test-version", models: [], glossary: [],
  });
  vi.mocked(fetchMetricDrafts).mockResolvedValue([{
    id: "draft-1", model: "orders", name: "existing", status: "proposed",
    definition: {}, provider_key: "legacy-proposal-key",
  }]);
  vi.mocked(proposeMetricDraft).mockResolvedValue({
    status: "pending_approval", approval_id: "approval-1",
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={queryClient}>
      <Phase4Panel intent={initialIntent} onClose={vi.fn()} />
    </QueryClientProvider>,
  );
  await screen.findByRole("option", { name: "existing · proposed" });
  await user.selectOptions(screen.getByLabelText("Select existing metric draft"), "draft-1");
  await user.click(screen.getByRole("button", { name: "Propose GitHub PR" }));
  await waitFor(() => expect(proposeMetricDraft).toHaveBeenCalledWith(
    "draft-1", "Propose existing", "legacy-proposal-key",
  ));
});

it("shows measured, breached, and unknown health states with their evidence", async () => {
  vi.mocked(fetchCatalog).mockResolvedValue({
    semantic_version: "test-version", models: [], glossary: [],
  });
  vi.mocked(fetchSloHealth).mockResolvedValue({
    window: { days: 30, timezone: "UTC" },
    system: {
      fast_path_ratio: {
        value: 0.7, unit: "ratio", state: "breached", numerator: 7, denominator: 10,
        source: "completed dashboard queries",
      },
      live_query_p95_ms: { value: 100, unit: "ms", state: "measured" },
    },
    governance: { security_canary_pass_rate: { value: null, state: "unknown" } },
    adoption: {
      time_to_first_insight_median_ms: {
        value: 1200, unit: "ms", state: "measured", sample_size: 2,
        source: "client-reported first insight per dashboard session",
      },
    },
    alerts: ["fast_path_ratio breached its configured threshold"],
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <Phase4Panel intent={initialIntent} onClose={vi.fn()} />
    </QueryClientProvider>,
  );
  await userEvent.setup().click(screen.getByRole("tab", { name: "Health & adoption" }));
  expect(await screen.findByText("70.0% · Breached")).toBeTruthy();
  expect(screen.getByText("100 ms · Measured")).toBeTruthy();
  expect(screen.getByText("Unknown")).toBeTruthy();
  expect(screen.getByText("completed dashboard queries · 7/10")).toBeTruthy();
  expect(screen.getByText("client-reported first insight per dashboard session · 2 sessions")).toBeTruthy();
});

it("reviews exact release files and refreshes approval state before activation", async () => {
  vi.mocked(fetchCatalog).mockResolvedValue({
    semantic_version: "base", models: [], glossary: [],
  });
  vi.mocked(fetchMetricDrafts).mockResolvedValue([]);
  vi.mocked(fetchFrozenSnapshots).mockResolvedValue([]);
  vi.mocked(fetchApprovals).mockResolvedValue([{
    id: "approval-1", artifact_type: "semantic_model", artifact_ref: "draft-1",
    maker_user_id: "maker", checker_user_id: null, status: "pending",
    diff_summary_json: {}, decision_notes: null,
  }]);
  const release = {
    draft_id: "draft-1", approval_id: "approval-1", base_version: "base",
    candidate_version: "sha256:candidate", provider_url: null, pull_number: 1,
    checked_head: "checked-sha", merge_commit: null, activated_at: null,
    approval_status: "pending", maker_user_id: "maker",
  };
  vi.mocked(fetchSemanticReleases)
    .mockResolvedValueOnce([release])
    .mockResolvedValue([{ ...release, approval_status: "approved" }]);
  vi.mocked(fetchSemanticReleaseFiles).mockResolvedValue({
    candidate_version: "sha256:candidate",
    files: { "models/orders.yaml": "approved-content" },
  });
  vi.mocked(decideApproval).mockResolvedValue({ id: "approval-1", status: "approved" });
  vi.mocked(activateSemanticRelease).mockResolvedValue({
    status: "activated", semantic_version: "sha256:candidate",
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={queryClient}>
      <Phase4Panel intent={initialIntent} onClose={vi.fn()} />
    </QueryClientProvider>,
  );
  await user.click(screen.getByRole("tab", { name: "Approvals" }));
  await user.click(await screen.findByRole("button", { name: "Review exact files" }));
  expect(await screen.findByText("approved-content")).toBeTruthy();
  const activate = screen.getByRole("button", { name: "Activate release" });
  expect(activate.hasAttribute("disabled")).toBe(true);
  await user.type(screen.getByLabelText("Decision note"), "Reviewed exact content");
  await user.click(screen.getByRole("button", { name: "Approve" }));
  await waitFor(() => expect(activate.hasAttribute("disabled")).toBe(false));
  await user.click(activate);
  await waitFor(() => expect(activateSemanticRelease).toHaveBeenCalledWith("draft-1"));
});
