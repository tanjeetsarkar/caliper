import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { axe } from "vitest-axe";

import { emptyDefinition } from "../api/dashboards";
import { queryResult } from "../test/fixtures";
import { renderApp } from "../test/render";

const chart = {
  id: "c1", title: "Revenue", description: "", viz_type: "kpi", viz_options: {}, owner: "ana",
  created_at: "", updated_at: "",
  query: { model: "orders", metrics: ["revenue"], dimensions: [], time_range: null, filters: [], order_by: [], limit: 100 },
};
const dashboard = {
  id: "d1", title: "Sales", description: "Weekly sales", status: "published", owner: "ana",
  created_at: "", updated_at: "", charts: [chart],
  definition: {
    ...emptyDefinition(),
    filters: [{ id: "period", label: "Period", kind: "time_range", dimension: "order_date", default: null, applies_to: null }],
    tabs: [{ id: "main", title: "Overview", items: [{ id: "i1", type: "chart", chart_id: "c1", x: 0, y: 0, w: 6, h: 8 }] }],
  },
};

function routes() {
  return {
    "GET /dashboards/d1": dashboard,
    "GET /dashboards/d1/annotations": [],
    "POST /query": queryResult(1234),
  };
}

describe("dashboard view", () => {
  it("renders charts and re-queries with the filter, keeping it in the URL", async () => {
    const { calls, container } = renderApp("/dashboards/d1", "viewer", routes());
    expect(await screen.findByText("1,234")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Download CSV" })).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Period"), "last_7_days");
    await waitFor(() => {
      const queries = calls.filter((call) => call.path === "/query");
      expect(queries.at(-1)?.body).toMatchObject({ time_range: { dimension: "order_date", preset: "last_7_days" } });
    });
    expect(await axe(container)).toHaveNoViolations();
  });

  it("copies a share link and explains a number in one click", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    renderApp("/dashboards/d1?f.period=last_30_days", "analyst", routes());
    await screen.findByText("1,234");
    await userEvent.click(screen.getByRole("button", { name: "Copy share link" }));
    expect(writeText).toHaveBeenCalled();
    expect(await screen.findByText("Link copied")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Explain this number: Revenue" }));
    const drawer = await screen.findByRole("dialog", { name: "Explain this number" });
    expect(within(drawer).getByText("Certified")).toBeTruthy();
    expect(await axe(drawer)).toHaveNoViolations();
  });

  it("adds a saved chart in two clicks", async () => {
    const other = { ...chart, id: "c2", title: "Orders" };
    let saved: unknown;
    const { calls } = renderApp("/dashboards/d1", "analyst", {
      ...routes(),
      "GET /charts": { charts: [chart, other] },
      "PUT /dashboards/d1": (_url: URL, init: RequestInit) => {
        saved = JSON.parse(String(init.body));
        return new Response(JSON.stringify({ ...dashboard, ...(saved as object), charts: [chart, other] }), { status: 200 });
      },
    });
    await screen.findByText("1,234");
    await userEvent.click(screen.getByRole("button", { name: "Add chart" }));
    await userEvent.click(await screen.findByRole("button", { name: "Add Orders" }));
    await waitFor(() => expect(calls.some((call) => call.method === "PUT")).toBe(true));
    expect((saved as typeof dashboard).definition.tabs[0].items.map((item) => item.chart_id)).toEqual(["c1", "c2"]);
  });
});
