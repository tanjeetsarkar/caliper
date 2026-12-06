import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getSetup, listConnections, testConnection, type ConnectionTest } from "../api/admin";
import { listVersions } from "../api/versions";
import { usePageTitle } from "../hooks/usePageTitle";
import { ErrorNotice } from "../ui/ErrorNotice";
import { GitStatus } from "./ChangesPage";
import { SetupChecklist } from "./HomePage";

export function AdminPage() {
  usePageTitle("Admin");
  const setup = useQuery({ queryKey: ["admin", "setup"], queryFn: ({ signal }) => getSetup(signal) });
  const connections = useQuery({ queryKey: ["admin", "connections"], queryFn: ({ signal }) => listConnections(signal) });
  const versions = useQuery({ queryKey: ["versions"], queryFn: ({ signal }) => listVersions(signal) });
  const [results, setResults] = useState<Record<string, ConnectionTest | { error: unknown }>>({});
  const test = useMutation({
    mutationFn: testConnection,
    onSuccess: (result, name) => setResults((current) => ({ ...current, [name]: result })),
    onError: (error, name) => setResults((current) => ({ ...current, [name]: { error } })),
  });
  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Admin</h1>
          <p className="lead">Check that Caliper can reach your data, your metric repository and your sign-in provider.</p>
        </div>
      </header>
      <div className="home-grid">
        <section className="card" aria-labelledby="admin-setup">
          <h2 id="admin-setup">Setup checklist</h2>
          {setup.error && <ErrorNotice error={setup.error} action="see setup status" role="Admin" onRetry={() => void setup.refetch()} />}
          {setup.isPending && <p role="status">Checking setup…</p>}
          {setup.data && <SetupChecklist checks={setup.data} />}
        </section>
        <section className="card" aria-labelledby="admin-git">
          <h2 id="admin-git">Metric repository (Git)</h2>
          {versions.error && <ErrorNotice error={versions.error} action="see Git status" role="Admin" onRetry={() => void versions.refetch()} />}
          {versions.isPending && <p role="status">Loading Git status…</p>}
          {versions.data && <GitStatus data={versions.data} />}
        </section>
        <section className="card wide" aria-labelledby="admin-connections">
          <h2 id="admin-connections">Data connections</h2>
          {connections.error && <ErrorNotice error={connections.error} action="see connections" role="Admin" onRetry={() => void connections.refetch()} />}
          {connections.isPending && <p role="status">Loading connections…</p>}
          {connections.data?.length === 0 && <p>No connections are configured. Add one in the server configuration.</p>}
          <ul className="connection-list">
            {connections.data?.map((connection) => {
              const result = results[connection.name];
              return (
                <li key={connection.name}>
                  <div>
                    <strong>{connection.name}</strong> <span className="badge">{connection.adapter}</span>
                    {!connection.configured && <span className="badge warning">Not configured</span>}
                    <div className="hint">{connection.description}</div>
                  </div>
                  <button
                    type="button"
                    className="button small"
                    onClick={() => test.mutate(connection.name)}
                    disabled={test.isPending && test.variables === connection.name}
                  >
                    {test.isPending && test.variables === connection.name ? "Testing…" : "Test connection"}
                  </button>
                  <div aria-live="polite" className="connection-result">
                    {result && ("error" in result ? (
                      <ErrorNotice error={result.error} action="test connections" role="Admin" />
                    ) : (
                      <p className={result.ok ? "ok-text" : "error-text"}>
                        {result.ok ? "✓ Connected" : "✗ Failed"}: {result.message}
                        {result.latency_ms !== null && <span className="hint"> ({Math.round(result.latency_ms)} ms)</span>}
                      </p>
                    ))}
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      </div>
    </div>
  );
}
