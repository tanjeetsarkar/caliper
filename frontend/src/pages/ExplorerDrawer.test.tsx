import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { executeQuery, fetchCatalog } from "../api/client";
import { initialIntent, queryResult } from "../test/fixtures";
import { ExplorerDrawer } from "./ExplorerDrawer";

vi.mock("../api/client", async (importOriginal) => ({
  ...await importOriginal<typeof import("../api/client")>(),
  executeQuery: vi.fn(),
  fetchCatalog: vi.fn(),
}));

afterEach(cleanup);

it("submits a governed server-side slice and closes with Escape", async () => {
  vi.mocked(executeQuery).mockResolvedValue(queryResult());
  vi.mocked(fetchCatalog).mockResolvedValue({
    semantic_version: "test",
    glossary: [],
    models: [{
      name: "orders",
      label: "Orders",
      description: "",
      owner: "Finance",
      certification_tier: "operational",
      dimensions: [{ name: "region", type: "string" }, { name: "org_unit_id", type: "string" }],
      metrics: [
        { name: "revenue", label: "Revenue", type: "sum", direction: "higher_is_better", terminology: {} },
        { name: "order_count", label: "Orders", type: "sum", direction: "higher_is_better", terminology: {} },
      ],
    }],
  });
  const close = vi.fn();
  const explore = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ExplorerDrawer intent={initialIntent} onClose={close} onExplore={explore} />
    </QueryClientProvider>,
  );
  await screen.findByLabelText("Data model");
  fireEvent.change(screen.getByLabelText("Metric"), { target: { value: "order_count" } });
  fireEvent.change(screen.getByLabelText("Group by"), { target: { value: "org_unit_id" } });
  fireEvent.change(screen.getByLabelText("Filter dimension"), { target: { value: "region" } });
  fireEvent.click(screen.getByRole("button", { name: "Run exploration" }));
  expect(explore).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Filter value"), { target: { value: "north" } });
  fireEvent.click(screen.getByRole("button", { name: "Run exploration" }));
  await waitFor(() => expect(executeQuery).toHaveBeenLastCalledWith(
    expect.objectContaining({
      source_surface: "explorer",
      metrics: ["order_count"],
      dimensions: [{ name: "org_unit_id", granularity: null }],
      filters: [{ dimension: "region", operator: "eq", values: ["north"] }],
    }),
    expect.any(AbortSignal),
  ));
  expect(explore).toHaveBeenCalledOnce();
  fireEvent.keyDown(window, { key: "Escape" });
  expect(close).toHaveBeenCalledOnce();
});
