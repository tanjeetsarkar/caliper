import { jsonBody, request } from "./client";
import type { QueryFilter, TimeRange } from "./query";

export type VizType =
  | "kpi" | "line" | "bar" | "area" | "pie" | "table" | "pivot" | "cohort" | "heatmap" | "scatter";

export interface ChartQuery {
  model: string;
  metrics: string[];
  dimensions: { name: string; granularity?: string | null }[];
  time_range?: TimeRange | null;
  comparison?: { enabled: boolean };
  filters: QueryFilter[];
  order_by: { field: string; direction: "asc" | "desc" }[];
  limit: number;
}

export interface Chart {
  id: string;
  title: string;
  description: string;
  viz_type: VizType;
  query: ChartQuery;
  viz_options: Record<string, unknown>;
  owner: string;
  created_at: string;
  updated_at: string;
}

export interface ChartInput {
  title: string;
  description?: string;
  viz_type: VizType;
  query: ChartQuery;
  viz_options?: Record<string, unknown>;
}

export async function listCharts(signal?: AbortSignal): Promise<Chart[]> {
  return (await request<{ charts: Chart[] }>("/charts", { signal })).charts;
}

export function getChart(id: string, signal?: AbortSignal): Promise<Chart> {
  return request<Chart>(`/charts/${encodeURIComponent(id)}`, { signal });
}

export function createChart(input: ChartInput): Promise<Chart> {
  return request<Chart>("/charts", jsonBody("POST", input));
}

export function updateChart(id: string, input: ChartInput): Promise<Chart> {
  return request<Chart>(`/charts/${encodeURIComponent(id)}`, jsonBody("PUT", input));
}

export function deleteChart(id: string): Promise<void> {
  return request<void>(`/charts/${encodeURIComponent(id)}`, { method: "DELETE" });
}
