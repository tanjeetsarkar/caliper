import { vi } from "vitest";

import type { AuthConfig, Capabilities, Role } from "../api/auth";
import type { Catalog, QueryIntent, QueryResult } from "../api/query";

export const initialIntent: QueryIntent = {
  client_request_id: null,
  source_surface: "chart",
  model: "orders",
  metrics: ["revenue"],
  dimensions: [{ name: "region", granularity: null }],
  time_range: null,
  comparison: { enabled: false, mode: "previous_period" },
  filters: [],
  order_by: [],
  as_of_date: null,
  limit: 2000,
  execution_options: { allow_stale_cache: true, priority: "interactive", timeout_ms: 15000 },
};

export function queryResult(value = 10): QueryResult {
  return {
    request_id: "request",
    trace_id: "trace",
    status: "completed",
    state_classification: "data_present",
    data: {
      schema: [{
        name: "revenue", type: "number", label: "Revenue",
        format: null, direction: "higher_is_better", ratio_parts: null,
      }],
      columns: { revenue: [value] },
      row_count: 1,
      truncated: false,
    },
    provenance: {
      certification_tier: "operational",
      semantic_version: "test-version",
      model_owner: "Finance",
      as_of_date_applied: null,
      data_freshness_at: "2025-01-01T00:00:00Z",
      freshness_generation: "generation",
      freshness_status: "fresh",
      cache_status: "miss",
      served_via_rollup: false,
      execution_ms: 1,
      compiled_sql_hash: "sha256:test",
    },
  };
}

export const catalog: Catalog = {
  semantic_version: "abc1234",
  models: [{
    name: "orders",
    label: "Orders",
    description: "Customer orders.",
    owner: "Finance",
    certification_tier: "operational",
    dimensions: [{ name: "order_date", type: "time" }, { name: "region", type: "string" }],
    metrics: [
      { name: "revenue", label: "Revenue", type: "sum", direction: "higher_is_better", terminology: { stakeholder: "Money from orders." } },
      { name: "order_count", label: "Orders", type: "count", direction: "higher_is_better", terminology: { stakeholder: "Number of orders." } },
    ],
  }],
  glossary: [{
    id: "revenue", label: "Revenue", synonyms: ["sales"], owner: "Finance",
    audiences: { stakeholder: "Money customers paid.", analyst: "Sum of amount.", developer: "" },
  }],
};

export const localConfig: AuthConfig = {
  mode: "local",
  personas: [
    { id: "viewer", label: "Vera Viewer", role: "viewer", description: "" },
    { id: "analyst", label: "Ana Analyst", role: "analyst", description: "" },
    { id: "steward", label: "Stu Steward", role: "steward", description: "" },
    { id: "admin", label: "Ada Admin", role: "admin", description: "" },
  ],
  oidc: null,
};

export function capabilities(role: Role): Capabilities {
  return { subject: `${role}-user`, display_name: `Test ${role}`, tenant_id: "acme", role, roles: [], scopes: [] };
}

export function json(body: unknown, status = 200): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

type Handler = (url: URL, init: RequestInit) => Response | Promise<Response> | undefined;

/** Stubs fetch with route handlers keyed by "METHOD /path" (path without /api/v1). */
export function mockApi(routes: Record<string, unknown | Handler>) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input), "http://localhost");
    const method = (init.method ?? "GET").toUpperCase();
    const path = url.pathname.replace(/^\/api\/v1/, "");
    calls.push({ method, path, body: typeof init.body === "string" ? JSON.parse(init.body) : undefined });
    const route = routes[`${method} ${path}`];
    if (route === undefined) return json({ detail: `No mock for ${method} ${path}` }, 404);
    if (typeof route === "function") return (await (route as Handler)(url, init)) ?? json({}, 404);
    return json(route);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { fetchMock, calls };
}
