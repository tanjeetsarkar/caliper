import * as RadixTooltip from "@radix-ui/react-tooltip";
import type { ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";

import type { Role } from "./api/auth";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { AppShell } from "./layout/AppShell";
import { AdminPage } from "./pages/AdminPage";
import { AuthCallbackPage } from "./pages/AuthCallbackPage";
import { ChangesPage } from "./pages/ChangesPage";
import { ChartPage } from "./pages/ChartPage";
import { ChartsPage } from "./pages/ChartsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DashboardsPage } from "./pages/DashboardsPage";
import { ExplorePage } from "./pages/ExplorePage";
import { HomePage } from "./pages/HomePage";
import { MetricsPage } from "./pages/MetricsPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { PermissionPage } from "./pages/PermissionPage";
import { SignInPage } from "./pages/SignInPage";
import { ErrorNotice } from "./ui/ErrorNotice";
import { ToastProvider } from "./ui/Toast";

export function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <RadixTooltip.Provider delayDuration={300}>
          <AppRoutes />
        </RadixTooltip.Provider>
      </ToastProvider>
    </AuthProvider>
  );
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/sign-in" element={<SignInPage />} />
      <Route path="/auth/callback" element={<AuthCallbackPage />} />
      <Route element={<RequireAuth><AppShell /></RequireAuth>}>
        <Route index element={<HomePage />} />
        <Route path="dashboards" element={<DashboardsPage />} />
        <Route path="dashboards/:id" element={<DashboardPage />} />
        <Route path="charts" element={<ChartsPage />} />
        <Route path="charts/:id" element={<ChartPage />} />
        <Route path="explore" element={<RequireRole role="analyst" action="build charts"><ExplorePage /></RequireRole>} />
        <Route path="metrics" element={<MetricsPage />} />
        <Route path="changes" element={<RequireRole role="analyst" action="see metric changes"><ChangesPage /></RequireRole>} />
        <Route path="admin" element={<RequireRole role="admin" action="open the admin page"><AdminPage /></RequireRole>} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

function RequireAuth({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const location = useLocation();
  if (!auth.signedIn) {
    const next = `${location.pathname}${location.search}`;
    return <Navigate to={next === "/" ? "/sign-in" : `/sign-in?next=${encodeURIComponent(next)}`} replace />;
  }
  if (auth.loading) return <p className="page-loading" role="status">Loading Caliper…</p>;
  if (!auth.user) {
    return (
      <main className="centered">
        <ErrorNotice error={auth.userError} onRetry={() => window.location.reload()} />
      </main>
    );
  }
  return children;
}

function RequireRole({ role, action, children }: { role: Role; action: string; children: ReactNode }) {
  const auth = useAuth();
  return auth.can(role) ? children : <PermissionPage role={role} action={action} />;
}
