import type { ReactNode } from "react";

interface ProgressiveDashboardProps {
  title: string;
  eyebrow: string;
  actions?: ReactNode;
  kpis: ReactNode;
  charts: ReactNode;
}

export function ProgressiveDashboard({
  title,
  eyebrow,
  actions,
  kpis,
  charts,
}: ProgressiveDashboardProps) {
  return (
    <main className="dashboard-shell">
      <header className="dashboard-heading">
        <div>
          <p className="eyebrow">{eyebrow}</p>
          <h1>{title}</h1>
          <p className="muted">A clear view of business performance, with every number explainable.</p>
        </div>
        <div className="dashboard-actions">{actions}</div>
      </header>
      <section aria-label="Headline metrics" className="kpi-grid">{kpis}</section>
      <section aria-label="Performance charts" className="chart-grid">{charts}</section>
    </main>
  );
}
