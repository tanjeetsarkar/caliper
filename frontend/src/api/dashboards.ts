import { apiFetch, jsonBody, request } from "./client";
import type { Chart } from "./charts";

export type DashboardStatus = "draft" | "published";
export type DashboardTheme = "default" | "colorblind" | "high_contrast" | "dark";

export interface TimeFilterDefault {
  preset?: string;
  start_date?: string;
  end_date?: string;
}

export interface DimensionFilterDefault {
  values: (string | number)[];
}

export interface DashboardFilter {
  id: string;
  label: string;
  kind: "time_range" | "dimension";
  dimension: string;
  default: TimeFilterDefault | DimensionFilterDefault | null;
  applies_to: string[] | null;
}

export interface DashboardItem {
  id: string;
  type: "chart" | "text" | "header";
  chart_id?: string;
  markdown?: string;
  text?: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface DashboardTab {
  id: string;
  title: string;
  items: DashboardItem[];
}

export interface DashboardDefinition {
  version: 2;
  theme: DashboardTheme;
  cross_filter: boolean;
  filters: DashboardFilter[];
  tabs: DashboardTab[];
}

export interface DashboardSummary {
  id: string;
  title: string;
  description: string;
  status: DashboardStatus;
  owner: string;
  updated_at: string;
}

export interface Dashboard extends DashboardSummary {
  created_at: string;
  definition: DashboardDefinition;
  charts: Chart[];
}

export interface DashboardUpdate {
  title: string;
  description: string;
  status: DashboardStatus;
  definition: DashboardDefinition;
}

export interface AnnotationRecord {
  id: string;
  dashboard_id: string;
  author_id: string;
  target: Record<string, unknown>;
  note: string;
  filter_context: Record<string, unknown>;
}

export function emptyDefinition(): DashboardDefinition {
  return {
    version: 2,
    theme: "default",
    cross_filter: true,
    filters: [],
    tabs: [{ id: "main", title: "Overview", items: [] }],
  };
}

const path = (id: string) => `/dashboards/${encodeURIComponent(id)}`;

export async function listDashboards(status?: DashboardStatus, signal?: AbortSignal): Promise<DashboardSummary[]> {
  const query = status ? `?status=${status}` : "";
  return (await request<{ dashboards: DashboardSummary[] }>(`/dashboards${query}`, { signal })).dashboards;
}

export function getDashboard(id: string, signal?: AbortSignal): Promise<Dashboard> {
  return request<Dashboard>(path(id), { signal });
}

export function createDashboard(input: {
  title: string;
  description?: string;
  definition?: DashboardDefinition;
}): Promise<Dashboard> {
  return request<Dashboard>("/dashboards", jsonBody("POST", input));
}

export function updateDashboard(id: string, input: DashboardUpdate): Promise<Dashboard> {
  return request<Dashboard>(path(id), jsonBody("PUT", input));
}

export function deleteDashboard(id: string): Promise<void> {
  return request<void>(path(id), { method: "DELETE" });
}

export function duplicateDashboard(id: string): Promise<Dashboard> {
  return request<Dashboard>(`${path(id)}/duplicate`, { method: "POST" });
}

export async function exportDashboardYaml(id: string): Promise<string> {
  return (await apiFetch(`${path(id)}/export`)).text();
}

export function importDashboardYaml(yaml: string): Promise<Dashboard> {
  return request<Dashboard>("/dashboards/import", jsonBody("POST", { yaml }));
}

export function listAnnotations(dashboardId: string, signal?: AbortSignal): Promise<AnnotationRecord[]> {
  return request<AnnotationRecord[]>(`${path(dashboardId)}/annotations`, { signal });
}

export function createAnnotation(input: {
  dashboard_id: string;
  target: Record<string, unknown>;
  note: string;
  filter_context: Record<string, unknown>;
}): Promise<AnnotationRecord> {
  return request<AnnotationRecord>("/annotations", jsonBody("POST", input));
}

/** Adds a chart item below the existing items of a tab and saves the dashboard. */
export async function addChartToDashboard(dashboardId: string, chartId: string): Promise<Dashboard> {
  const dashboard = await getDashboard(dashboardId);
  const definition = structuredClone(dashboard.definition);
  if (definition.tabs.length === 0) definition.tabs.push({ id: "main", title: "Overview", items: [] });
  const tab = definition.tabs[0];
  tab.items.push(newChartItem(chartId, tab.items));
  return updateDashboard(dashboardId, {
    title: dashboard.title,
    description: dashboard.description,
    status: dashboard.status,
    definition,
  });
}

export function newItemId(prefix: string): string {
  return `${prefix}-${crypto.randomUUID().slice(0, 8)}`;
}

export function nextRow(items: DashboardItem[]): number {
  return items.reduce((bottom, item) => Math.max(bottom, item.y + item.h), 0);
}

export function newChartItem(chartId: string, items: DashboardItem[]): DashboardItem {
  return { id: newItemId("chart"), type: "chart", chart_id: chartId, x: 0, y: nextRow(items), w: 6, h: 8 };
}
