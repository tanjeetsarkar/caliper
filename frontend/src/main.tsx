import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { DashboardView } from "./pages/DashboardView";
import "./style.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});

const root = document.getElementById("app");
if (!root) throw new Error("Missing #app root element");

createRoot(root).render(
  <QueryClientProvider client={queryClient}>
    <DashboardView />
  </QueryClientProvider>,
);
