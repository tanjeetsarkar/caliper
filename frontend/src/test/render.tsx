import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";

import type { Role } from "../api/auth";
import { setAccessToken } from "../api/client";
import { App } from "../App";
import { capabilities, catalog, localConfig, mockApi } from "./fixtures";

export function testQueryClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
}

/** Renders the whole app at `path`, signed in as `role` (or signed out when null). */
export function renderApp(path: string, role: Role | null, routes: Record<string, unknown> = {}) {
  if (role) setAccessToken(`token-${role}`);
  const api = mockApi({
    "GET /auth/config": localConfig,
    ...(role ? { "GET /auth/capabilities": capabilities(role) } : {}),
    "GET /catalog": catalog,
    ...routes,
  });
  const view = render(wrap(<App />, path));
  return { ...api, ...view };
}

export function wrap(element: ReactElement, path = "/") {
  return (
    <QueryClientProvider client={testQueryClient()}>
      <MemoryRouter initialEntries={[path]}>{element}</MemoryRouter>
    </QueryClientProvider>
  );
}
