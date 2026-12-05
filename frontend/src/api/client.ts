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
    throw new ApiError(message, response.status, detailTrace);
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
