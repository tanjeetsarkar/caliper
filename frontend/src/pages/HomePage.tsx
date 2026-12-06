import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { getSetup } from "../api/admin";
import { ROLE_LABELS } from "../api/auth";
import { listDashboards } from "../api/dashboards";
import { listVersions, needsApproval } from "../api/versions";
import { useAuth } from "../auth/AuthContext";
import { NewDashboardDialog } from "../dashboard/NewDashboardDialog";
import { usePageTitle } from "../hooks/usePageTitle";
import { EmptyState } from "../ui/EmptyState";
import { ErrorNotice } from "../ui/ErrorNotice";
import { ROLE_DESCRIPTIONS } from "./SignInPage";

export function HomePage() {
  usePageTitle("Home");
  const auth = useAuth();
  const user = auth.user;
  const [newDashboard, setNewDashboard] = useState(false);
  if (!user) return null;
  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Welcome, {user.display_name}</h1>
          <p className="lead">
            You're signed in as <strong>{ROLE_LABELS[user.role]}</strong>. {ROLE_DESCRIPTIONS[user.role]}
          </p>
        </div>
        {auth.can("analyst") && (
          <div className="actions">
            <Link className="button" to="/explore">New chart</Link>
            <button type="button" className="button primary" onClick={() => setNewDashboard(true)}>New dashboard</button>
          </div>
        )}
      </header>
      <div className="home-grid">
        {auth.can("admin") && <SetupCard />}
        {auth.can("steward") && <VersionsWaitingCard />}
        <PublishedDashboardsCard />
      </div>
      <NewDashboardDialog open={newDashboard} onOpenChange={setNewDashboard} />
    </div>
  );
}

function PublishedDashboardsCard() {
  const dashboards = useQuery({ queryKey: ["dashboards", "published"], queryFn: ({ signal }) => listDashboards("published", signal) });
  return (
    <section className="card wide" aria-labelledby="home-dashboards">
      <h2 id="home-dashboards">Published dashboards</h2>
      {dashboards.error && <ErrorNotice error={dashboards.error} action="see dashboards" onRetry={() => void dashboards.refetch()} />}
      {dashboards.isPending && <p role="status">Loading dashboards…</p>}
      {dashboards.data?.length === 0 && (
        <EmptyState title="No published dashboards yet" action={<Link className="button" to="/dashboards">See all dashboards</Link>}>
          Published dashboards are shared with everyone in your organisation. Drafts stay private until their owner publishes them.
        </EmptyState>
      )}
      <ul className="link-list">
        {dashboards.data?.map((dashboard) => (
          <li key={dashboard.id}>
            <Link to={`/dashboards/${dashboard.id}`}>{dashboard.title}</Link>
            {dashboard.description && <span className="hint"> — {dashboard.description}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

function VersionsWaitingCard() {
  const versions = useQuery({ queryKey: ["versions"], queryFn: ({ signal }) => listVersions(signal) });
  const waiting = (versions.data?.versions ?? []).filter((version) => version.state === "available");
  return (
    <section className="card" aria-labelledby="home-versions">
      <h2 id="home-versions">Versions waiting for you</h2>
      {versions.error && <ErrorNotice error={versions.error} action="see metric versions" role="Steward" onRetry={() => void versions.refetch()} />}
      {versions.data && waiting.length === 0 && <p>Nothing to review. The live metric version is up to date.</p>}
      {waiting.length > 0 && (
        <>
          <ul className="link-list">
            {waiting.slice(0, 5).map((version) => (
              <li key={version.sha}>
                {version.subject} <code>{version.short_sha}</code>
                {needsApproval(version) && <span className="badge warning">Needs approval</span>}
              </li>
            ))}
          </ul>
          <Link className="button primary" to="/changes">Review changes</Link>
        </>
      )}
    </section>
  );
}

function SetupCard() {
  const setup = useQuery({ queryKey: ["admin", "setup"], queryFn: ({ signal }) => getSetup(signal) });
  return (
    <section className="card" aria-labelledby="home-setup">
      <h2 id="home-setup">Setup checklist</h2>
      {setup.error && <ErrorNotice error={setup.error} action="see setup status" role="Admin" onRetry={() => void setup.refetch()} />}
      {setup.data && <SetupChecklist checks={setup.data} />}
      <Link to="/admin">Open admin</Link>
    </section>
  );
}

export function SetupChecklist({ checks }: { checks: Awaited<ReturnType<typeof getSetup>> }) {
  return (
    <ul className="checklist">
      {checks.map((check) => (
        <li key={check.id} className={check.ok ? "ok" : "todo"}>
          <span aria-hidden="true">{check.ok ? "✓" : "!"}</span>
          <span>
            <strong>{check.label}</strong> <span className="visually-hidden">{check.ok ? "done" : "needs attention"}</span>
            <br />
            <span className="hint">{check.detail}</span>
            {!check.ok && check.help_url && <> <a href={check.help_url} target="_blank" rel="noreferrer">How to fix</a></>}
          </span>
        </li>
      ))}
    </ul>
  );
}
