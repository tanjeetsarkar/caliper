import { ApiError, apiFetch, jsonBody, request } from "./client";
import type { components } from "./generated";

export type QueryIntent = components["schemas"]["QueryIntent"];
export type QueryResult = components["schemas"]["QueryResult"];
export type QueryJob = components["schemas"]["QueryJob"];
export type QueryFilter = components["schemas"]["QueryFilter"];
export type TimeRange = components["schemas"]["TimeRange"];
export type Provenance = components["schemas"]["Provenance"];
export type UXWarning = components["schemas"]["UXWarning"];

export interface GlossaryTerm {
  id: string;
  label: string;
  synonyms: string[];
  owner: string;
  audiences: { stakeholder: string; analyst: string; developer: string };
}

export interface CatalogMetric {
  name: string;
  label: string;
  type: string;
  direction: "higher_is_better" | "lower_is_better" | null;
  terminology: Record<string, string | string[]>;
}

export interface CatalogDimension {
  name: string;
  type: string;
}

export interface CatalogModel {
  name: string;
  label: string;
  description: string;
  owner: string;
  certification_tier: string;
  dimensions: CatalogDimension[];
  metrics: CatalogMetric[];
}

export interface Catalog {
  semantic_version: string;
  models: CatalogModel[];
  glossary: GlossaryTerm[];
}

export const QUERY_PATH = "/query";

export function fetchCatalog(search = "", signal?: AbortSignal): Promise<Catalog> {
  return request<Catalog>(`/catalog?search=${encodeURIComponent(search)}`, { signal });
}

export function metricSummary(metric: CatalogMetric): string {
  const text = metric.terminology.stakeholder ?? metric.terminology.analyst;
  return typeof text === "string" ? text : "";
}

export async function executeQuery(intent: QueryIntent, signal: AbortSignal): Promise<QueryResult> {
  const response = await request<QueryResult | QueryJob>(QUERY_PATH, { ...jsonBody("POST", intent), signal });
  if (!("job_id" in response)) return response;
  return waitForJob(response, signal);
}

async function waitForJob(accepted: QueryJob, signal?: AbortSignal): Promise<QueryResult> {
  let job = accepted;
  while (job.status === "queued" || job.status === "running") {
    await delay(500, signal);
    job = await request<QueryJob>(`/query/jobs/${encodeURIComponent(job.job_id)}`, { signal });
  }
  if (job.status === "completed" && job.result) return job.result;
  throw new ApiError(job.error_message || `The background query ${job.status}.`, 500);
}

function delay(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException("Query aborted", "AbortError"));
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", abort);
      resolve();
    }, ms);
    const abort = () => {
      clearTimeout(timer);
      reject(new DOMException("Query aborted", "AbortError"));
    };
    signal?.addEventListener("abort", abort, { once: true });
  });
}

export async function exportCsv(intent: QueryIntent, signal?: AbortSignal): Promise<string> {
  const response = await apiFetch("/exports/csv", { ...jsonBody("POST", intent), signal });
  if (response.status === 200) return response.text();
  const job = await waitForJob((await response.json()) as QueryJob, signal);
  return queryResultToCsv(job);
}

export function queryResultToCsv(result: QueryResult): string {
  const cell = (value: unknown) => {
    if (value === null || value === undefined) return "";
    const text = String(value);
    const safe = typeof value === "string" && /^[\s]*[=+\-@\t\r]/.test(text) ? `'${text}` : text;
    return `"${safe.replaceAll('"', '""')}"`;
  };
  const columns = result.data.schema;
  const rows = [
    columns.map((column) => cell(column.label ?? column.name)).join(","),
    ...Array.from({ length: result.data.row_count }, (_, index) =>
      columns.map((column) => cell(result.data.columns[column.name]?.[index])).join(","),
    ),
  ];
  return `${rows.join("\r\n")}\r\n`;
}
