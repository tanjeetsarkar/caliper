import type { ComponentType } from "react";

import type { ChartQuery, VizType } from "../api/charts";
import type { QueryFilter, QueryIntent, QueryResult, TimeRange } from "../api/query";

/** Filters coming from the dashboard (filter bar + cross-filters) for one chart. */
export interface DashboardFilterContext {
  filters: QueryFilter[];
  /** undefined = keep the chart's own time range; null = clear it. */
  timeRange?: TimeRange | null;
}

export interface VizControls {
  metrics: { min: number; max: number };
  dimensions: { min: number; max: number };
  /** Requires the first dimension to be a time dimension. */
  timeDimension?: boolean;
  /** Shows a time-grain picker for time dimensions. */
  timeGrain: boolean;
  /** Plain-language hint shown when the selection doesn't fit. */
  hint: string;
}

export interface VizRenderProps {
  result: QueryResult;
  query: ChartQuery;
  options: Record<string, unknown>;
  palette: string[];
  height: number | string;
  /** Called when the user picks a data point (cross-filter). */
  onSelect?: (dimension: string, value: string) => void;
}

export interface VizPlugin {
  type: VizType;
  label: string;
  description: string;
  icon: string;
  controls: VizControls;
  buildIntent: (query: ChartQuery, context?: DashboardFilterContext) => QueryIntent;
  Render: ComponentType<VizRenderProps>;
}
