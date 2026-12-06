import type { components } from "./generated";

export type QueryIntent = components["schemas"]["QueryIntent"];
export type QueryResult = components["schemas"]["QueryResult"];
export type QueryJob = components["schemas"]["QueryJob"];
export type DashboardRecord = components["schemas"]["DashboardRead"];
export type SessionCapabilities = components["schemas"]["SessionCapabilities"];

export interface GlossaryTerm {
  id: string;
  label: string;
  synonyms: string[];
  owner: string;
  audiences: {
    stakeholder: string;
    analyst: string;
    developer: string;
  };
}

export interface Catalog {
  semantic_version: string;
  models: Array<{
    name: string;
    label: string;
    description: string;
    owner: string;
    certification_tier: string;
    dimensions: Array<{ name: string; type: string }>;
    metrics: Array<{
      name: string;
      label: string;
      type: string;
      direction: "higher_is_better" | "lower_is_better" | null;
      terminology: Record<string, string | string[]>;
    }>;
  }>;
  glossary: GlossaryTerm[];
}

export interface AnnotationRecord {
  id: string;
  dashboard_id: string;
  author_id: string;
  target: Record<string, unknown>;
  note: string;
  filter_context: Record<string, unknown>;
}

export interface MetricDraftInput {
  model: string;
  name: string;
  label: string;
  source_metric: string;
  aggregation: "sum" | "avg" | "ratio";
  denominator_metric?: string;
  owner: string;
  stakeholder_summary: string;
  analyst_guidance: string;
  glossary_refs: string[];
}

export interface MetricDraftRecord {
  id: string;
  model: string;
  name: string;
  status: string;
  definition: Record<string, unknown>;
  provider_key?: string | null;
}

export interface ApprovalRecord {
  id: string;
  artifact_type: string;
  artifact_ref: string | null;
  maker_user_id: string;
  checker_user_id: string | null;
  status: string;
  diff_summary_json: Record<string, unknown>;
  decision_notes: string | null;
}

export interface SemanticReleaseRecord {
  draft_id: string;
  approval_id: string;
  base_version: string;
  candidate_version: string;
  provider_url: string | null;
  pull_number: number | null;
  checked_head: string | null;
  merge_commit: string | null;
  activated_at: string | null;
  approval_status: string;
  maker_user_id: string;
}

export interface FrozenSnapshotRecord {
  id: string;
  model_name: string;
  as_of_date: string;
  semantic_version: string;
  created_by: string;
  created_at: string;
  generation: string | null;
  result_checksum: string | null;
}

export interface ReconciliationRecord {
  id: string;
  model_name: string;
  metric_name: string | null;
  legacy_source_label: string | null;
  period_label: string | null;
  legacy_value: string | number | null;
  caliper_value: string | number | null;
  status: string;
  decision_by: string | null;
  decision_note: string | null;
  semantic_version: string | null;
  generation: string | null;
}

export interface SloMetric {
  value: number | null;
  target?: number;
  alert_threshold?: number;
  state?: "measured" | "unknown" | "breached";
  target_window_days?: number;
  window_business_days?: number;
  unit?: "ratio" | "ms";
  numerator?: number;
  denominator?: number;
  sample_size?: number;
  missing_inventories?: number;
  unclosed_sessions?: number;
  source?: string;
}

export interface SloHealth {
  window: { days: number; timezone: string };
  system: Record<string, SloMetric>;
  governance: Record<string, SloMetric>;
  adoption: Record<string, SloMetric>;
  alerts: string[];
}

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
const TOKEN_KEY = "caliper_access_token";
export const SESSION_EXPIRED_EVENT = "caliper:session-expired";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly traceId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function getAccessToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setAccessToken(token: string | null): void {
  if (token) {
    sessionStorage.setItem(TOKEN_KEY, token);
  } else {
    sessionStorage.removeItem(TOKEN_KEY);
  }
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  authenticated = true,
): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  let token: string | null = null;
  if (authenticated) {
    token = getAccessToken();
    if (!token) throw new ApiError("Sign in to continue.", 401);
    headers.set("Authorization", `Bearer ${token}`);
  }
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!response.ok) {
    if (response.status === 401 && token && getAccessToken() === token) {
      setAccessToken(null);
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
    }
    throw await apiErrorFromResponse(response);
  }
  return (await response.json()) as T;
}

export async function issueLocalToken(persona: string): Promise<string> {
  const result = await request<{ access_token: string }>(
    "/api/v1/auth/local-token",
    { method: "POST", body: JSON.stringify({ persona }) },
    false,
  );
  return result.access_token;
}

export function fetchCapabilities(signal?: AbortSignal): Promise<SessionCapabilities> {
  return request<SessionCapabilities>("/api/v1/auth/capabilities", { signal });
}

export async function executeQuery(
  intent: QueryIntent,
  signal: AbortSignal,
): Promise<QueryResult> {
  const response = await request<QueryResult | QueryJob>(
    "/api/v1/query/execute",
    { method: "POST", body: JSON.stringify(intent), signal },
  );
  if (!("job_id" in response)) return response;

  let job = response;
  while (job.status === "queued" || job.status === "running") {
    await waitForJobPoll(signal);
    job = await request<QueryJob>(
      `/api/v1/query/jobs/${encodeURIComponent(job.job_id)}`,
      { signal },
    );
  }
  if (job.status === "completed" && job.result) return job.result;
  const message = job.status === "completed"
    ? "Background query completed without a result."
    : job.error_message || `Background query ${job.status}.`;
  throw new Error(`${message} (job ${job.job_id})`);
}

function waitForJobPoll(signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException("Query aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", abort);
      resolve();
    }, 500);
    const abort = () => {
      clearTimeout(timer);
      reject(new DOMException("Query aborted", "AbortError"));
    };
    signal.addEventListener("abort", abort, { once: true });
  });
}

export function fetchCatalog(search = "", signal?: AbortSignal): Promise<Catalog> {
  return request<Catalog>(
    `/api/v1/catalog?search=${encodeURIComponent(search)}`,
    { signal },
  );
}

export function fetchDashboards(signal?: AbortSignal): Promise<DashboardRecord[]> {
  return request<DashboardRecord[]>("/api/v1/dashboards", { signal });
}

export function createDashboard(
  title: string,
  definition: Record<string, unknown>,
): Promise<DashboardRecord> {
  return request<DashboardRecord>("/api/v1/dashboards", {
    method: "POST",
    body: JSON.stringify({ title, definition }),
  });
}

export function updateDashboard(
  dashboardId: string,
  title: string,
  definition: Record<string, unknown>,
): Promise<DashboardRecord> {
  return request<DashboardRecord>(`/api/v1/dashboards/${encodeURIComponent(dashboardId)}`, {
    method: "PUT",
    body: JSON.stringify({ title, definition }),
  });
}

export function fetchAnnotations(
  dashboardId: string,
  signal?: AbortSignal,
): Promise<AnnotationRecord[]> {
  return request<AnnotationRecord[]>(
    `/api/v1/dashboards/${encodeURIComponent(dashboardId)}/annotations`,
    { signal },
  );
}

export function createAnnotation(
  dashboardId: string,
  target: Record<string, unknown>,
  note: string,
  filterContext: Record<string, unknown>,
): Promise<AnnotationRecord> {
  return request<AnnotationRecord>("/api/v1/annotations", {
    method: "POST",
    body: JSON.stringify({
      dashboard_id: dashboardId,
      target,
      note,
      filter_context: filterContext,
    }),
  });
}

export function createMetricDraft(payload: MetricDraftInput): Promise<MetricDraftRecord> {
  return request<MetricDraftRecord>("/api/v1/drafts", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchMetricDrafts(signal?: AbortSignal): Promise<MetricDraftRecord[]> {
  return request<MetricDraftRecord[]>("/api/v1/drafts", { signal });
}

export function previewMetricDraft(
  draftId: string,
  intent: QueryIntent,
  signal?: AbortSignal,
): Promise<QueryResult> {
  return request<QueryResult>(`/api/v1/drafts/${encodeURIComponent(draftId)}/preview`, {
    method: "POST",
    body: JSON.stringify({ intent }),
    signal,
  });
}

export async function exportMetricDraftYaml(draftId: string): Promise<string> {
  const token = getAccessToken();
  if (!token) throw new ApiError("Sign in to continue.", 401);
  const response = await fetch(
    `${API_BASE}/api/v1/drafts/${encodeURIComponent(draftId)}/export`,
    { method: "POST", headers: { Authorization: `Bearer ${token}` } },
  );
  if (!response.ok) {
    if (response.status === 401 && getAccessToken() === token) {
      setAccessToken(null);
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
    }
    throw await apiErrorFromResponse(response);
  }
  return response.text();
}

export function proposeMetricDraft(
  draftId: string,
  title: string,
  idempotencyKey: string,
): Promise<{ status: string; approval_id?: string; pull_request_url?: string }> {
  return request(`/api/v1/drafts/${encodeURIComponent(draftId)}/propose`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ title }),
  });
}

export function fetchApprovals(signal?: AbortSignal): Promise<ApprovalRecord[]> {
  return request<ApprovalRecord[]>("/api/v1/approvals", { signal });
}

export function decideApproval(
  id: string,
  decision: "approved" | "rejected",
  note: string,
): Promise<{ id: string; status: string }> {
  return request(`/api/v1/approvals/${encodeURIComponent(id)}/decision`, {
    method: "POST",
    body: JSON.stringify({ decision, note }),
  });
}

export function fetchSemanticReleases(signal?: AbortSignal): Promise<SemanticReleaseRecord[]> {
  return request("/api/v1/semantic-releases", { signal });
}

export function fetchSemanticReleaseFiles(
  draftId: string,
  signal?: AbortSignal,
): Promise<{ candidate_version: string; files: Record<string, string> }> {
  return request(`/api/v1/semantic-releases/${encodeURIComponent(draftId)}/files`, { signal });
}

export function activateSemanticRelease(
  draftId: string,
): Promise<{ status: string; semantic_version: string }> {
  return request(`/api/v1/semantic-releases/${encodeURIComponent(draftId)}/activate`, {
    method: "POST",
  });
}

export function createFrozenSnapshot(
  intent: QueryIntent,
): Promise<{ approval_id: string; status: string }> {
  return request("/api/v1/snapshots", {
    method: "POST",
    body: JSON.stringify({ intent }),
  });
}

export function createSpreadsheetRefreshCode(
  intent: QueryIntent,
): Promise<{ code: string; expires_at: string }> {
  return request("/api/v1/spreadsheets/refresh-code", {
    method: "POST",
    body: JSON.stringify(intent),
  });
}

export function fetchFrozenSnapshots(signal?: AbortSignal): Promise<FrozenSnapshotRecord[]> {
  return request<FrozenSnapshotRecord[]>("/api/v1/snapshots", { signal });
}

export function fetchFrozenSnapshot(
  id: string,
  signal?: AbortSignal,
): Promise<{ id: string; payload: QueryResult; semantic_version: string; generation: string }> {
  return request<{
    id: string;
    payload: QueryResult;
    semantic_version: string;
    generation: string;
  }>(`/api/v1/snapshots/${encodeURIComponent(id)}`, { signal });
}

export function createReconciliation(payload: {
  intent: QueryIntent;
  metric_name: string;
  legacy_source_label: string;
  period_label: string;
  legacy_timezone: string;
  legacy_value: string;
}): Promise<{
  id: string;
  status: string;
  legacy_value: string;
  caliper_value: string | null;
}> {
  return request("/api/v1/reconciliations", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchReconciliations(signal?: AbortSignal): Promise<ReconciliationRecord[]> {
  return request<ReconciliationRecord[]>("/api/v1/reconciliations", { signal });
}

export function explainReconciliation(
  id: string,
  note: string,
): Promise<{ id: string; status: string }> {
  return request(`/api/v1/reconciliations/${encodeURIComponent(id)}/explain`, {
    method: "POST",
    body: JSON.stringify({ note }),
  });
}

export function fetchSloHealth(signal?: AbortSignal): Promise<SloHealth> {
  return request<SloHealth>("/api/v1/slo", { signal });
}

export function runSecurityCanary(): Promise<{
  status: string;
  semantic_version: string;
  checks: Record<string, boolean>;
}> {
  return request("/api/v1/slo/security-canary", { method: "POST" });
}

export function recordProductEvent(
  payload: components["schemas"]["ProductEvent"],
  keepalive = false,
): Promise<{ status: string }> {
  return request("/api/v1/events", {
    method: "POST",
    body: JSON.stringify(payload),
    keepalive,
  });
}

export async function exportCsv(intent: QueryIntent, signal?: AbortSignal): Promise<string> {
  const token = getAccessToken();
  if (!token) throw new ApiError("Sign in to continue.", 401);
  const response = await fetch(`${API_BASE}/api/v1/exports/csv`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(intent),
    signal,
  });
  if (response.status === 401 && getAccessToken() === token) {
    setAccessToken(null);
    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  }
  if (!response.ok) {
    throw await apiErrorFromResponse(response);
  }
  if (response.status === 200) return response.text();
  const accepted = (await response.json()) as QueryJob;
  let job = accepted;
  while (job.status === "queued" || job.status === "running") {
    if (!signal) await new Promise((resolve) => setTimeout(resolve, 500));
    else await waitForJobPoll(signal);
    job = await request<QueryJob>(`/api/v1/query/jobs/${encodeURIComponent(job.job_id)}`, {
      signal,
    });
  }
  if (job.status !== "completed" || !job.result) {
    throw new ApiError(job.error_message ?? `CSV export job ${job.status}.`, 500);
  }
  return queryResultToCsv(job.result);
}

function queryResultToCsv(result: QueryResult): string {
  const cell = (value: unknown) => {
    if (value === null || value === undefined) return "";
    const text = String(value);
    const safe =
      typeof value === "string" && /^[\s]*[=+\-@\t\r]/.test(text) ? `'${text}` : text;
    return `"${safe.replaceAll('"', '""')}"`;
  };
  const columns = result.data.schema;
  const rows = [
    columns.map((column) => cell(column.label ?? column.name)).join(","),
    ...Array.from({ length: result.data.row_count }, (_, index) =>
      columns
        .map((column) => cell(result.data.columns[column.name]?.[index]))
        .join(","),
    ),
  ];
  return `${rows.join("\r\n")}\r\n`;
}

async function apiErrorFromResponse(response: Response): Promise<ApiError> {
  const traceId = response.headers.get("X-Trace-ID") ?? undefined;
  const body: unknown = await response.json().catch(() => null);
  const detail =
    typeof body === "object" && body !== null && "detail" in body
      ? (body as { detail: unknown }).detail
      : body;
  const message =
    typeof detail === "string"
      ? detail
      : typeof detail === "object" &&
          detail !== null &&
          "message" in detail &&
          typeof detail.message === "string"
        ? detail.message
        : `Request failed (${response.status}).`;
  const detailTrace =
    typeof detail === "object" &&
    detail !== null &&
    "trace_id" in detail &&
    typeof detail.trace_id === "string"
      ? detail.trace_id
      : traceId;
  return new ApiError(message, response.status, detailTrace);
}
