import { describe, expect, it } from "vitest";

import type { ChartQuery } from "../api/charts";
import { catalog, queryResult } from "../test/fixtures";
import { buildCartesianOption } from "./plugins/cartesian";
import { allViz, getViz, selectionProblem } from "./registry";
import { contrastRatio, THEMES } from "./themes";

const query: ChartQuery = {
  model: "orders",
  metrics: ["revenue"],
  dimensions: [{ name: "region", granularity: null }],
  time_range: { dimension: "order_date", timezone: "UTC", preset: "last_7_days", start_date: null, end_date: null },
  filters: [{ dimension: "region", operator: "in", values: ["US"] }],
  order_by: [],
  limit: 100,
};

describe("viz registry", () => {
  it("registers every chart type with a description and icon", () => {
    expect(allViz().map((plugin) => plugin.type).sort()).toEqual(
      ["area", "bar", "cohort", "heatmap", "kpi", "line", "pie", "pivot", "scatter", "table"],
    );
    allViz().forEach((plugin) => {
      expect(plugin.description).not.toBe("");
      expect(plugin.icon).not.toBe("");
    });
  });

  it("explains when a selection doesn't fit a chart type", () => {
    const model = catalog.models[0];
    expect(selectionProblem(getViz("kpi"), ["revenue"], [], model)).toBeNull();
    expect(selectionProblem(getViz("kpi"), ["revenue"], ["region"], model)).toMatch(/no grouping/);
    expect(selectionProblem(getViz("scatter"), ["revenue"], ["region"], model)).toMatch(/two metrics/);
    expect(selectionProblem(getViz("cohort"), ["revenue"], ["region"], model)).toMatch(/time dimension/);
  });

  it("lets dashboard filters override the chart's own filters and time range", () => {
    const intent = getViz("bar").buildIntent(query, {
      filters: [{ dimension: "region", operator: "in", values: ["EU"] }],
      timeRange: null,
    });
    expect(intent.filters).toEqual([{ dimension: "region", operator: "in", values: ["EU"] }]);
    expect(intent.time_range).toBeNull();
    expect(getViz("bar").buildIntent(query).time_range?.preset).toBe("last_7_days");
  });

  it("builds an accessible ECharts option from a result", () => {
    const result = queryResult();
    result.data.schema.push({ name: "region", type: "string", label: "Region", format: null, direction: null, ratio_parts: null });
    result.data.columns.region = ["EU"];
    const option = buildCartesianOption("bar", result, query, THEMES.default.palette);
    expect(option.aria).toMatchObject({ enabled: true });
    expect(option.xAxis).toMatchObject({ data: ["EU"] });
  });
});

describe("dashboard themes", () => {
  it.each(Object.entries(THEMES))("%s palette has at least 3:1 contrast with its background", (_, theme) => {
    theme.palette.forEach((colour) => expect(contrastRatio(colour, theme.background)).toBeGreaterThanOrEqual(3));
  });
});
