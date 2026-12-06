import type {
  DashboardDefinition,
  DashboardFilter,
  DashboardItem,
  DimensionFilterDefault,
  TimeFilterDefault,
} from "../api/dashboards";
import type { CatalogModel, QueryFilter, TimeRange } from "../api/query";
import type { DashboardFilterContext } from "../viz/types";

export type FilterValue =
  | { kind: "time_range"; preset?: string; start_date?: string; end_date?: string }
  | { kind: "dimension"; values: string[] };

export type FilterValues = Record<string, FilterValue | null>;

export interface CrossFilter {
  dimension: string;
  value: string;
  sourceItemId: string;
}

export interface DashboardViewState {
  values: FilterValues;
  cross: CrossFilter[];
  tab: string | null;
}

export const TIME_PRESETS: { value: string; label: string }[] = [
  { value: "last_7_days", label: "Last 7 days" },
  { value: "last_30_days", label: "Last 30 days" },
  { value: "this_month", label: "This month" },
  { value: "last_month", label: "Last month" },
  { value: "last_12_months", label: "Last 12 months" },
];

const PARAM = (id: string) => `f.${id}`;

export function defaultValue(filter: DashboardFilter): FilterValue | null {
  if (!filter.default) return null;
  if (filter.kind === "time_range") {
    const value = filter.default as TimeFilterDefault;
    if (!value.preset && !(value.start_date && value.end_date)) return null;
    return { kind: "time_range", ...value };
  }
  const values = (filter.default as DimensionFilterDefault).values ?? [];
  return values.length ? { kind: "dimension", values: values.map(String) } : null;
}

/** Reads filter values, cross-filters and the active tab from the URL; missing params fall back to defaults. */
export function readViewState(definition: DashboardDefinition, params: URLSearchParams): DashboardViewState {
  const values: FilterValues = {};
  for (const filter of definition.filters) {
    const raw = params.getAll(PARAM(filter.id));
    if (raw.length === 0) values[filter.id] = defaultValue(filter);
    else if (raw.length === 1 && raw[0] === "") values[filter.id] = null;
    else if (filter.kind === "time_range") values[filter.id] = parseTime(raw[0]);
    else values[filter.id] = { kind: "dimension", values: raw };
  }
  const cross = params.getAll("x").flatMap((entry) => {
    const match = /^([^:]+):(.*)@([^@]+)$/.exec(entry);
    return match ? [{ dimension: match[1], value: match[2], sourceItemId: match[3] }] : [];
  });
  return { values, cross, tab: params.get("tab") };
}

function parseTime(raw: string): FilterValue | null {
  const range = /^(\d{4}-\d{2}-\d{2})~(\d{4}-\d{2}-\d{2})$/.exec(raw);
  if (range) return { kind: "time_range", start_date: range[1], end_date: range[2] };
  return TIME_PRESETS.some((preset) => preset.value === raw) ? { kind: "time_range", preset: raw } : null;
}

/** Writes the view state into URL params so the URL can be shared. Unrelated params are kept. */
export function writeViewState(
  definition: DashboardDefinition,
  state: DashboardViewState,
  base: URLSearchParams = new URLSearchParams(),
): URLSearchParams {
  const params = new URLSearchParams(base);
  for (const key of [...params.keys()]) if (key.startsWith("f.") || key === "x" || key === "tab") params.delete(key);
  for (const filter of definition.filters) {
    const value = state.values[filter.id] ?? null;
    if (sameValue(value, defaultValue(filter))) continue;
    if (!value) params.set(PARAM(filter.id), "");
    else if (value.kind === "time_range") {
      params.set(PARAM(filter.id), value.preset ?? `${value.start_date}~${value.end_date}`);
    } else value.values.forEach((item) => params.append(PARAM(filter.id), item));
  }
  state.cross.forEach((item) => params.append("x", `${item.dimension}:${item.value}@${item.sourceItemId}`));
  if (state.tab && state.tab !== definition.tabs[0]?.id) params.set("tab", state.tab);
  return params;
}

function sameValue(a: FilterValue | null, b: FilterValue | null): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

function hasDimension(model: CatalogModel | undefined, dimension: string): boolean {
  return Boolean(model?.dimensions.some((item) => item.name === dimension));
}

/** Which dashboard filters and cross-filters apply to one chart item. */
export function contextForItem(
  definition: DashboardDefinition,
  state: DashboardViewState,
  item: DashboardItem,
  model: CatalogModel | undefined,
): DashboardFilterContext {
  const filters: QueryFilter[] = [];
  let timeRange: TimeRange | null | undefined;
  for (const filter of definition.filters) {
    const value = state.values[filter.id];
    if (!value) continue;
    if (filter.applies_to && !filter.applies_to.includes(item.id)) continue;
    if (!hasDimension(model, filter.dimension)) continue;
    if (value.kind === "time_range") {
      timeRange = {
        dimension: filter.dimension,
        timezone: "UTC",
        preset: (value.preset ?? null) as TimeRange["preset"],
        start_date: value.preset ? null : value.start_date ?? null,
        end_date: value.preset ? null : value.end_date ?? null,
      };
    } else if (value.values.length) {
      filters.push({ dimension: filter.dimension, operator: "in", values: value.values });
    }
  }
  if (definition.cross_filter) {
    for (const cross of state.cross) {
      if (cross.sourceItemId === item.id || !hasDimension(model, cross.dimension)) continue;
      const existing = filters.findIndex((filter) => filter.dimension === cross.dimension);
      const filter: QueryFilter = { dimension: cross.dimension, operator: "eq", values: [cross.value] };
      if (existing >= 0) filters[existing] = filter;
      else filters.push(filter);
    }
  }
  return { filters, timeRange };
}

export function describeValue(value: FilterValue | null): string {
  if (!value) return "All";
  if (value.kind === "time_range") {
    if (value.preset) return TIME_PRESETS.find((preset) => preset.value === value.preset)?.label ?? value.preset;
    return `${value.start_date} to ${value.end_date}`;
  }
  return value.values.length > 2 ? `${value.values.length} selected` : value.values.join(", ");
}
