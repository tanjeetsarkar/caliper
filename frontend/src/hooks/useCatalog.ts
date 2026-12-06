import { useQuery } from "@tanstack/react-query";

import { fetchCatalog } from "../api/query";

export function useCatalog(search = "") {
  return useQuery({
    queryKey: ["catalog", search],
    queryFn: ({ signal }) => fetchCatalog(search, signal),
    staleTime: 5 * 60_000,
  });
}
