import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  executeQuery,
  recordProductEvent,
  type QueryIntent,
  type QueryResult,
} from "../api/client";

interface IntentState {
  intent: QueryIntent;
  intentError: string | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isNullableString(value: unknown): boolean {
  return value === null || typeof value === "string";
}

function isQueryIntent(value: unknown): value is QueryIntent {
  if (!isRecord(value)) return false;
  if (
    typeof value.model !== "string" ||
    !value.model ||
    !Array.isArray(value.metrics) ||
    value.metrics.length === 0 ||
    !value.metrics.every((item: unknown) => typeof item === "string" && item.length > 0) ||
    !isNullableString(value.client_request_id) ||
    typeof value.source_surface !== "string" ||
    !isNullableString(value.as_of_date) ||
    typeof value.limit !== "number" ||
    !Number.isInteger(value.limit) ||
    value.limit < 1 ||
    value.limit > 10000
  ) return false;

  if (
    value.dimensions !== undefined &&
    (!Array.isArray(value.dimensions) ||
      !value.dimensions.every(
        (item: unknown) =>
          isRecord(item) && typeof item.name === "string" &&
          (item.granularity === undefined || isNullableString(item.granularity)),
      ))
  ) return false;

  const operators = ["eq", "ne", "gt", "gte", "lt", "lte", "in"];
  if (
    value.filters !== undefined &&
    (!Array.isArray(value.filters) ||
      !value.filters.every(
        (item: unknown) =>
          isRecord(item) &&
          typeof item.dimension === "string" &&
          typeof item.operator === "string" &&
          operators.includes(item.operator) &&
          Array.isArray(item.values) &&
          item.values.length > 0 &&
          (item.operator === "in" || item.values.length === 1) &&
          item.values.every(
            (entry: unknown) =>
              typeof entry === "string" || typeof entry === "boolean" ||
              (typeof entry === "number" && Number.isFinite(entry)),
          ),
      ))
  ) return false;

  if (
    value.order_by !== undefined &&
    (!Array.isArray(value.order_by) ||
      !value.order_by.every(
        (item: unknown) =>
          isRecord(item) && typeof item.field === "string" &&
          (item.direction === "asc" || item.direction === "desc"),
      ))
  ) return false;

  const range = value.time_range;
  if (range !== null) {
    if (
      !isRecord(range) ||
      typeof range.dimension !== "string" ||
      typeof range.timezone !== "string" ||
      !isNullableString(range.preset) ||
      !isNullableString(range.start_date) ||
      !isNullableString(range.end_date)
    ) return false;
    const presets = ["last_7_days", "last_30_days", "last_12_months", "this_month", "last_month"];
    if (
      (range.preset === null && (typeof range.start_date !== "string" || typeof range.end_date !== "string")) ||
      (range.preset !== null &&
        (typeof range.preset !== "string" || !presets.includes(range.preset) ||
          range.start_date !== null || range.end_date !== null))
    ) return false;
  }
  if (
    value.comparison !== undefined &&
    (!isRecord(value.comparison) ||
      typeof value.comparison.enabled !== "boolean" ||
      value.comparison.mode !== "previous_period" ||
      (value.comparison.enabled && range === null))
  ) return false;
  if (value.execution_options !== undefined) {
    const options = value.execution_options;
    if (
      !isRecord(options) ||
      typeof options.allow_stale_cache !== "boolean" ||
      (options.priority !== "interactive" && options.priority !== "background") ||
      typeof options.timeout_ms !== "number" ||
      !Number.isInteger(options.timeout_ms) ||
      options.timeout_ms < 1 ||
      options.timeout_ms > (options.priority === "interactive" ? 15000 : 120000)
    ) return false;
  }
  return true;
}

function readIntent(fallback: QueryIntent): IntentState {
  const encoded = new URLSearchParams(window.location.search).get("intent");
  if (!encoded) return { intent: fallback, intentError: null };
  try {
    let parsed: unknown;
    try {
      parsed = JSON.parse(encoded);
    } catch {
      parsed = JSON.parse(decodeURIComponent(encoded));
    }
    if (isRecord(parsed)) {
      const candidate: unknown = { ...fallback, ...parsed, client_request_id: null };
      if (isQueryIntent(candidate) && candidate.model === fallback.model) {
        return { intent: candidate, intentError: null };
      }
    }
  } catch {
    // The link is reported below instead of applying partially parsed state.
  }
  return { intent: fallback, intentError: "Invalid shared view. Default filters were restored." };
}

export function useQueryIntent(initial: QueryIntent, enabled = true, syncUrl = true) {
  const [state, setState] = useState<IntentState>(() =>
    syncUrl ? readIntent(initial) : { intent: initial, intentError: null },
  );
  const intentRef = useRef(state.intent);
  const previousResult = useRef<QueryResult | undefined>(undefined);
  const session = useRef({ enabled, epoch: 0 });
  if (session.current.enabled !== enabled) {
    if (enabled) session.current.epoch += 1;
    session.current.enabled = enabled;
  }
  const sessionEpoch = session.current.epoch;

  useEffect(() => {
    if (!syncUrl) return;
    const onPopState = () => {
      const next = readIntent(initial);
      intentRef.current = next.intent;
      setState(next);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [initial, syncUrl]);

  const updateIntent = useCallback(
    (update: (current: QueryIntent) => QueryIntent, replaceHistory = false) => {
      const next = update(intentRef.current);
      intentRef.current = next;
      setState({ intent: next, intentError: null });
      if (syncUrl) {
        const url = new URL(window.location.href);
        url.searchParams.set("intent", JSON.stringify({ ...next, client_request_id: null }));
        if (replaceHistory) window.history.replaceState(null, "", url);
        else window.history.pushState(null, "", url);
      }
    },
    [syncUrl],
  );

  const query = useQuery({
    queryKey: ["query-intent", sessionEpoch, state.intent],
    queryFn: async ({ signal }) => {
      try {
        return await executeQuery(
          { ...state.intent, client_request_id: crypto.randomUUID() },
          signal,
        );
      } catch (error) {
        if (signal.aborted) {
          recordProductEvent({
            event_type: "spinner_abandonment",
            model_name: state.intent.model,
          }).catch((telemetryError: unknown) => {
            console.error("Could not record spinner abandonment", telemetryError);
          });
        }
        throw error;
      }
    },
    enabled,
    staleTime: 30_000,
    placeholderData: (previousData, previousQuery) =>
      previousQuery?.queryKey[1] === sessionEpoch ? previousData : undefined,
    refetchInterval: (query) =>
      query.state.data?.provenance.cache_status === "hit_stale" ? 2000 : false,
    retry: 1,
  });
  if (!enabled) previousResult.current = undefined;
  else if (query.data && !query.isPlaceholderData && !query.error) {
    previousResult.current = query.data;
  }
  const data = query.data ?? (query.error ? previousResult.current : undefined);

  return {
    ...query,
    data: enabled ? data : undefined,
    intent: state.intent,
    intentError: state.intentError,
    setIntent: updateIntent,
  };
}
