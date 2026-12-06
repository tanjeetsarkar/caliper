import { describe, expect, it } from "vitest";

import { emptyDefinition, type DashboardDefinition, type DashboardItem } from "../api/dashboards";
import { catalog } from "../test/fixtures";
import { contextForItem, readViewState, writeViewState } from "./filters";

const definition: DashboardDefinition = {
  ...emptyDefinition(),
  filters: [
    { id: "period", label: "Period", kind: "time_range", dimension: "order_date", default: { preset: "last_30_days" }, applies_to: null },
    { id: "region", label: "Region", kind: "dimension", dimension: "region", default: null, applies_to: ["a"] },
    { id: "segment", label: "Segment", kind: "dimension", dimension: "segment", default: null, applies_to: null },
  ],
};
const item = (id: string): DashboardItem => ({ id, type: "chart", chart_id: "c", x: 0, y: 0, w: 6, h: 8 });
const orders = catalog.models[0];

describe("dashboard filter state", () => {
  it("round-trips filters, cross-filters and tab through the URL", () => {
    const state = {
      values: { period: { kind: "time_range" as const, start_date: "2025-01-01", end_date: "2025-01-31" }, region: { kind: "dimension" as const, values: ["EU", "US"] }, segment: null },
      cross: [{ dimension: "region", value: "EU", sourceItemId: "a" }],
      tab: "second",
    };
    const params = writeViewState(definition, state, new URLSearchParams("edit=1"));
    expect(params.get("f.period")).toBe("2025-01-01~2025-01-31");
    expect(params.getAll("f.region")).toEqual(["EU", "US"]);
    expect(params.get("edit")).toBe("1");
    expect(readViewState(definition, params)).toEqual(state);
  });

  it("uses defaults when the URL has no value and keeps an explicit clear", () => {
    expect(readViewState(definition, new URLSearchParams()).values.period).toEqual({ kind: "time_range", preset: "last_30_days" });
    expect(readViewState(definition, new URLSearchParams("f.period=")).values.period).toBeNull();
  });

  it("applies filters only to charts whose model has the field and that applies_to allows", () => {
    const state = readViewState(definition, new URLSearchParams("f.region=EU&f.segment=SMB"));
    expect(contextForItem(definition, state, item("a"), orders)).toMatchObject({
      filters: [{ dimension: "region", operator: "in", values: ["EU"] }],
      timeRange: { dimension: "order_date", preset: "last_30_days" },
    });
    expect(contextForItem(definition, state, item("b"), orders).filters).toEqual([]);
  });

  it("applies cross-filters to other charts but not the source", () => {
    const state = readViewState(definition, new URLSearchParams("x=region:EU@a"));
    expect(contextForItem(definition, state, item("a"), orders).filters).toEqual([]);
    expect(contextForItem(definition, state, item("b"), orders).filters).toEqual([{ dimension: "region", operator: "eq", values: ["EU"] }]);
    expect(contextForItem({ ...definition, cross_filter: false }, state, item("b"), orders).filters).toEqual([]);
  });
});
