import type { ChartQuery } from "../api/charts";
import type { QueryResult } from "../api/query";

export type Cell = string | number | boolean | null;

export function column(result: QueryResult, name: string): Cell[] {
  return (result.data.columns[name] ?? []) as Cell[];
}

export function columnLabel(result: QueryResult, name: string): string {
  return result.data.schema.find((item) => item.name === name)?.label ?? humanize(name);
}

export function humanize(name: string): string {
  const text = name.replace(/^__|__$/g, "").replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function numberOrNull(value: Cell): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function formatValue(value: unknown, compact = false): string {
  if (typeof value === "number") {
    return new Intl.NumberFormat(undefined, {
      maximumFractionDigits: Math.abs(value) < 1 && value !== 0 ? 4 : 2,
      notation: compact && Math.abs(value) >= 10_000 ? "compact" : "standard",
    }).format(value);
  }
  if (value === null || value === undefined) return "—";
  return String(value);
}

export function categoryLabel(value: Cell): string {
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}T00:00:00/.test(value)) return value.slice(0, 10);
  return value === null ? "(blank)" : String(value);
}

/** Short screen-reader description of a chart result. */
export function describeResult(label: string, result: QueryResult, query: ChartQuery): string {
  const metrics = query.metrics.map((metric) => columnLabel(result, metric)).join(", ");
  const dimensions = query.dimensions.map((dimension) => humanize(dimension.name)).join(" and ");
  const scope = dimensions ? ` by ${dimensions}` : "";
  const rows = result.data.row_count;
  return `${label} of ${metrics}${scope}, ${rows} ${rows === 1 ? "row" : "rows"}. Use "View as table" for exact values.`;
}

export function readClickName(event: unknown): string | null {
  if (typeof event !== "object" || event === null || !("name" in event)) return null;
  const name = (event as { name: unknown }).name;
  return typeof name === "string" || typeof name === "number" ? String(name) : null;
}
