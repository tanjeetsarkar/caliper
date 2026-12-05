import type { QueryIntent, QueryResult } from "../api/client";

export const initialIntent: QueryIntent = {
  client_request_id: null,
  source_surface: "dashboard_tile",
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
