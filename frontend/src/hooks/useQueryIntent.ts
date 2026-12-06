import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { ApiError } from "../api/client";
import { executeQuery, type QueryIntent } from "../api/query";

/** Runs a governed query; keeps showing the previous result while new filters load. */
export function useQueryIntent(intent: QueryIntent | null) {
  return useQuery({
    queryKey: ["query", intent],
    queryFn: ({ signal }) => executeQuery({ ...(intent as QueryIntent), client_request_id: crypto.randomUUID() }, signal),
    enabled: intent !== null,
    staleTime: 30_000,
    placeholderData: keepPreviousData,
    refetchInterval: (query) => (query.state.data?.provenance.cache_status === "hit_stale" ? 2000 : false),
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
  });
}
