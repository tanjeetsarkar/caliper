import type { ChartQuery } from "../api/charts";
import type { QueryIntent } from "../api/query";
import type { DashboardFilterContext } from "./types";

/** ChartQuery + dashboard filters -> executable QueryIntent. */
export function buildBaseIntent(query: ChartQuery, context?: DashboardFilterContext): QueryIntent {
  const overridden = new Set(context?.filters.map((filter) => filter.dimension) ?? []);
  const filters = [
    ...query.filters.filter((filter) => !overridden.has(filter.dimension)),
    ...(context?.filters ?? []),
  ];
  const timeRange = context?.timeRange !== undefined ? context.timeRange : query.time_range ?? null;
  return {
    client_request_id: null,
    source_surface: "chart",
    model: query.model,
    metrics: query.metrics,
    dimensions: query.dimensions.map((dimension) => ({ name: dimension.name, granularity: dimension.granularity ?? null })),
    time_range: timeRange,
    comparison: { enabled: Boolean(query.comparison?.enabled && timeRange), mode: "previous_period" },
    filters,
    order_by: query.order_by,
    as_of_date: null,
    limit: query.limit,
    execution_options: { allow_stale_cache: true, priority: "interactive", timeout_ms: 15000 },
  };
}
