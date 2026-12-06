import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";

import {
  activateSemanticRelease,
  createFrozenSnapshot,
  createMetricDraft,
  createReconciliation,
  createSpreadsheetRefreshCode,
  decideApproval,
  explainReconciliation,
  exportCsv,
  exportMetricDraftYaml,
  fetchApprovals,
  fetchCatalog,
  fetchCapabilities,
  fetchFrozenSnapshot,
  fetchFrozenSnapshots,
  fetchMetricDrafts,
  fetchReconciliations,
  fetchSemanticReleaseFiles,
  fetchSemanticReleases,
  fetchSloHealth,
  previewMetricDraft,
  proposeMetricDraft,
  runSecurityCanary,
  type MetricDraftInput,
  type QueryIntent,
} from "../../api/client";

type Phase4Tab = "drafts" | "approvals" | "reconciliation" | "health";

const TABS: Array<{ id: Phase4Tab; label: string }> = [
  { id: "drafts", label: "Metric drafts" },
  { id: "approvals", label: "Approvals" },
  { id: "reconciliation", label: "Reconciliation" },
  { id: "health", label: "Health & adoption" },
];

interface Phase4PanelProps {
  intent: QueryIntent;
  onClose: () => void;
}

export function Phase4Panel({ intent, onClose }: Phase4PanelProps) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Phase4Tab>("drafts");
  const [selectedDraftId, setSelectedDraftId] = useState("");
  const [selectedSnapshotId, setSelectedSnapshotId] = useState("");
  const [selectedReleaseId, setSelectedReleaseId] = useState("");
  const [previewVisible, setPreviewVisible] = useState(false);
  const [note, setNote] = useState("");
  const [csvLimit, setCsvLimit] = useState(2000);
  const [snapshotDate, setSnapshotDate] = useState(intent.as_of_date ?? "");
  const exportController = useRef<AbortController | null>(null);
  const panelRef = useRef<HTMLElement | null>(null);
  useEffect(() => {
    setSnapshotDate(intent.as_of_date ?? "");
  }, [intent.as_of_date]);
  useEffect(() => {
    panelRef.current?.focus();
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      window.removeEventListener("keydown", closeOnEscape);
      exportController.current?.abort();
    };
  }, [onClose]);
  const catalog = useQuery({
    queryKey: ["phase4-catalog"],
    queryFn: ({ signal }) => fetchCatalog("", signal),
  });
  const drafts = useQuery({
    queryKey: ["phase4-drafts"],
    queryFn: ({ signal }) => fetchMetricDrafts(signal),
    enabled: tab === "drafts",
  });
  const approvals = useQuery({
    queryKey: ["phase4-approvals"],
    queryFn: ({ signal }) => fetchApprovals(signal),
    enabled: tab === "approvals",
  });
  const releases = useQuery({
    queryKey: ["semantic-releases"],
    queryFn: ({ signal }) => fetchSemanticReleases(signal),
    enabled: tab === "approvals",
  });
  const releaseFiles = useQuery({
    queryKey: ["semantic-release-files", selectedReleaseId],
    queryFn: ({ signal }) => fetchSemanticReleaseFiles(selectedReleaseId, signal),
    enabled: Boolean(selectedReleaseId) && tab === "approvals",
  });
  const snapshots = useQuery({
    queryKey: ["phase4-snapshots"],
    queryFn: ({ signal }) => fetchFrozenSnapshots(signal),
    enabled: tab === "approvals",
  });
  const selectedSnapshot = useQuery({
    queryKey: ["phase4-snapshot", selectedSnapshotId],
    queryFn: ({ signal }) => fetchFrozenSnapshot(selectedSnapshotId, signal),
    enabled: Boolean(selectedSnapshotId) && tab === "approvals",
  });
  const reconciliations = useQuery({
    queryKey: ["phase4-reconciliations"],
    queryFn: ({ signal }) => fetchReconciliations(signal),
    enabled: tab === "reconciliation",
  });
  const health = useQuery({
    queryKey: ["phase4-slo"],
    queryFn: ({ signal }) => fetchSloHealth(signal),
    enabled: tab === "health",
    refetchInterval: 60_000,
  });
  const capabilities = useQuery({
    queryKey: ["capabilities"],
    queryFn: ({ signal }) => fetchCapabilities(signal),
    enabled: tab === "health",
  });
  const model = catalog.data?.models.find((entry) => entry.name === intent.model);
  const glossaryRefs = catalog.data?.glossary ?? [];
  const selectedDraft = drafts.data?.find((draft) => draft.id === selectedDraftId);
  const previewIntent = useMemo(
    () => ({
      ...intent,
      client_request_id: null,
      metrics: [selectedDraft?.name ?? intent.metrics[0]],
      dimensions: [],
      comparison: { enabled: false, mode: "previous_period" as const },
      order_by: [],
      limit: 100,
      execution_options: {
        priority: "interactive" as const,
        timeout_ms: 15_000,
        allow_stale_cache: false,
      },
    }),
    [intent, selectedDraft?.name],
  );
  const [form, setForm] = useState<MetricDraftInput>({
    model: intent.model,
    name: "",
    label: "",
    source_metric: "",
    aggregation: "sum",
    owner: "",
    stakeholder_summary: "",
    analyst_guidance: "",
    glossary_refs: [],
  });
  const sources = model?.metrics.filter(
    (metric) => metric.type === "sum" || metric.type === "avg" ||
      (form.aggregation === "ratio" && (metric.type === "count" || metric.type === "count_distinct")),
  ) ?? [];
  const createDraft = useMutation({
    mutationFn: () => createMetricDraft(form),
    onSuccess: async (draft) => {
      setSelectedDraftId(draft.id);
      setPreviewVisible(false);
      await queryClient.invalidateQueries({ queryKey: ["phase4-drafts"] });
    },
  });
  const preview = useMutation({
    mutationFn: () => previewMetricDraft(selectedDraftId, previewIntent),
    onSuccess: () => setPreviewVisible(true),
  });
  const yamlExport = useMutation({
    mutationFn: () => exportMetricDraftYaml(selectedDraftId),
    onSuccess: (yaml) => downloadText(`${selectedDraft?.name ?? "metric"}.yaml`, yaml, "application/yaml"),
  });
  const propose = useMutation({
    mutationFn: () => {
      const key = selectedDraft?.provider_key ?? `metric-draft-${selectedDraftId}`;
      return proposeMetricDraft(selectedDraftId, `Propose ${selectedDraft?.name ?? "metric"}`, key);
    },
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["phase4-drafts"] }),
        queryClient.invalidateQueries({ queryKey: ["phase4-approvals"] }),
        queryClient.invalidateQueries({ queryKey: ["semantic-releases"] }),
      ]);
    },
  });
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "approved" | "rejected" }) =>
      decideApproval(id, decision, note),
    onSuccess: async () => {
      setNote("");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["phase4-approvals"] }),
        queryClient.invalidateQueries({ queryKey: ["semantic-releases"] }),
      ]);
    },
  });
  const activate = useMutation({
    mutationFn: (id: string) => activateSemanticRelease(id),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["semantic-releases"] }),
        queryClient.invalidateQueries({ queryKey: ["phase4-catalog"] }),
      ]);
    },
  });
  const freeze = useMutation({
    mutationFn: () =>
      createFrozenSnapshot({
        ...intent,
        client_request_id: null,
        as_of_date: snapshotDate,
        execution_options: {
          priority: "interactive",
          timeout_ms: 15_000,
          allow_stale_cache: false,
        },
      }),
    onSuccess: async () => queryClient.invalidateQueries({ queryKey: ["phase4-approvals"] }),
  });
  const reconcile = useMutation({
    mutationFn: (legacyValue: string) =>
      createReconciliation({
        intent: {
          ...intent,
          client_request_id: null,
          metrics: [intent.metrics[0]],
          dimensions: [],
          comparison: { enabled: false, mode: "previous_period" },
          order_by: [],
          limit: 1,
          execution_options: {
            priority: "interactive",
            timeout_ms: 15_000,
            allow_stale_cache: false,
          },
        },
        metric_name: intent.metrics[0],
        legacy_source_label: "Legacy report",
        period_label: "Selected dashboard period",
        legacy_timezone: intent.time_range?.timezone ?? "UTC",
        legacy_value: legacyValue,
      }),
    onSuccess: async () =>
      queryClient.invalidateQueries({ queryKey: ["phase4-reconciliations"] }),
  });
  const explain = useMutation({
    mutationFn: (id: string) => explainReconciliation(id, note),
    onSuccess: async () => {
      setNote("");
      await queryClient.invalidateQueries({ queryKey: ["phase4-reconciliations"] });
    },
  });
  const csv = useMutation({
    mutationFn: () => {
      const controller = new AbortController();
      exportController.current = controller;
      return exportCsv({
        ...intent,
        client_request_id: null,
        limit: csvLimit,
        execution_options: {
          ...intent.execution_options,
          priority: csvLimit > 5000 ? "background" : "interactive",
          timeout_ms: csvLimit > 5000 ? 120_000 : 15_000,
          allow_stale_cache: false,
        },
      }, controller.signal);
    },
    onSettled: () => {
      exportController.current = null;
    },
    onSuccess: (text) => downloadText("caliper-export.csv", text, "text/csv;charset=utf-8"),
  });
  const spreadsheet = useMutation({
    mutationFn: () => createSpreadsheetRefreshCode({ ...intent, client_request_id: null }),
  });
  const canary = useMutation({
    mutationFn: runSecurityCanary,
    onSettled: async () => queryClient.invalidateQueries({ queryKey: ["phase4-slo"] }),
  });
  const { data: refreshCode, reset: clearRefreshCode } = spreadsheet;
  useEffect(() => {
    if (!refreshCode) return;
    const delay = Math.max(0, Date.parse(refreshCode.expires_at) - Date.now());
    const timeout = window.setTimeout(clearRefreshCode, delay);
    return () => window.clearTimeout(timeout);
  }, [refreshCode, clearRefreshCode]);

  const error = createDraft.error ?? preview.error ?? yamlExport.error ?? propose.error ??
    decide.error ?? activate.error ?? freeze.error ?? reconcile.error ?? explain.error ?? csv.error ?? spreadsheet.error ?? canary.error ??
    catalog.error ?? drafts.error ?? approvals.error ?? snapshots.error ??
    selectedSnapshot.error ?? releases.error ?? releaseFiles.error ?? reconciliations.error ?? health.error ?? capabilities.error;
  const errorMessage = error instanceof Error ? error.message : null;

  return (
    <div className="phase4-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose();
    }}>
      <section
        aria-labelledby="phase4-title"
        aria-modal="true"
        className="phase4-panel"
        role="dialog"
        tabIndex={-1}
        ref={panelRef}
      >
        <header className="phase4-header">
          <div>
            <p className="eyebrow">Governance workspace</p>
            <h2 id="phase4-title">Metric governance & trust</h2>
          </div>
          <button type="button" className="icon-button" aria-label="Close governance workspace" onClick={onClose}>×</button>
        </header>
        <p className="muted">
          Drafts, independent review, frozen query results, exact reconciliation, and service health.
          GitHub protection is required for activation; spreadsheet refresh is manual.
        </p>
        <div className="phase4-tabs" role="tablist" aria-label="Governance sections">
          {TABS.map((item) => (
            <button
              aria-selected={tab === item.id}
              aria-controls="phase4-tabpanel"
              className={tab === item.id ? "selected" : ""}
              id={`phase4-tab-${item.id}`}
              key={item.id}
              onClick={() => setTab(item.id)}
              onKeyDown={(event) => {
                if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
                event.preventDefault();
                const index = TABS.findIndex((entry) => entry.id === tab);
                const increment = event.key === "ArrowRight" ? 1 : -1;
                const next = TABS[(index + increment + TABS.length) % TABS.length];
                setTab(next.id);
                document.getElementById(`phase4-tab-${next.id}`)?.focus();
              }}
              role="tab"
              tabIndex={tab === item.id ? 0 : -1}
              type="button"
            >
              {item.label}
            </button>
          ))}
        </div>
        {errorMessage && <p className="error-text" role="alert">{errorMessage}</p>}
        {tab === "drafts" && (
          <div aria-labelledby="phase4-tab-drafts" id="phase4-tabpanel" role="tabpanel">
            <div className="phase4-section-heading">
              <h3>Create a metric draft</h3>
              <label>
                Existing drafts
                <select
                  aria-label="Select existing metric draft"
                  value={selectedDraftId}
                  onChange={(event) => {
                    setSelectedDraftId(event.currentTarget.value);
                    setPreviewVisible(false);
                  }}
                >
                  <option value="">Choose a draft</option>
                  {drafts.data?.map((draft) => (
                    <option key={draft.id} value={draft.id}>{draft.name} · {draft.status}</option>
                  ))}
                </select>
              </label>
            </div>
            <form className="phase4-form" onSubmit={(event) => {
              event.preventDefault();
              createDraft.mutate();
            }}>
              <label>Metric name<input required minLength={2} maxLength={63} pattern="[a-z][a-z0-9_]+" value={form.name} onChange={(event) => setForm({ ...form, name: event.currentTarget.value })} /></label>
              <label>Display label<input required value={form.label} onChange={(event) => setForm({ ...form, label: event.currentTarget.value })} /></label>
              <label>Aggregation<select value={form.aggregation} onChange={(event) => {
                const aggregation = event.currentTarget.value as MetricDraftInput["aggregation"];
                setForm({ ...form, aggregation, source_metric: "", denominator_metric: undefined });
              }}><option value="sum">Sum</option><option value="avg">Average</option><option value="ratio">Ratio of existing metrics</option></select></label>
              <label>{form.aggregation === "ratio" ? "Numerator metric" : "Source metric"}<select required value={form.source_metric} onChange={(event) => setForm({ ...form, source_metric: event.currentTarget.value })}><option value="">Select a metric</option>{sources.map((source) => <option key={source.name} value={source.name}>{source.label}</option>)}</select></label>
              {form.aggregation === "ratio" && <label>Denominator metric<select required value={form.denominator_metric ?? ""} onChange={(event) => setForm({ ...form, denominator_metric: event.currentTarget.value || undefined })}><option value="">Select a metric</option>{sources.map((source) => <option key={source.name} value={source.name}>{source.label}</option>)}</select></label>}
              <label>Owner<input required value={form.owner} onChange={(event) => setForm({ ...form, owner: event.currentTarget.value })} /></label>
              <label>Stakeholder summary<input required value={form.stakeholder_summary} onChange={(event) => setForm({ ...form, stakeholder_summary: event.currentTarget.value })} /></label>
              <label className="phase4-wide">Analyst guidance<textarea required value={form.analyst_guidance} onChange={(event) => setForm({ ...form, analyst_guidance: event.currentTarget.value })} /></label>
              <label className="phase4-wide">Glossary references<select multiple required value={form.glossary_refs} onChange={(event) => setForm({ ...form, glossary_refs: Array.from(event.currentTarget.selectedOptions, (option) => option.value) })}>{glossaryRefs.map((term) => <option key={term.id} value={term.id}>{term.label}</option>)}</select></label>
              <div className="phase4-actions phase4-wide">
                <button className="primary-button" disabled={createDraft.isPending} type="submit">{createDraft.isPending ? "Creating…" : "Create draft"}</button>
                <button disabled={!selectedDraftId || preview.isPending} onClick={() => preview.mutate()} type="button">Preview</button>
                <button disabled={!selectedDraftId || yamlExport.isPending} onClick={() => yamlExport.mutate()} type="button">Download YAML</button>
                <button disabled={!selectedDraft || propose.isPending} onClick={() => propose.mutate()} type="button">Propose GitHub PR</button>
              </div>
            </form>
            {previewVisible && preview.data && (
              <div className="phase4-result">
                <h3>Draft preview · {preview.data.data.row_count} rows</h3>
                <div className="table-scroll">
                  <table>
                    <thead><tr>{preview.data.data.schema.map((column) => <th key={column.name}>{column.label ?? column.name}</th>)}</tr></thead>
                    <tbody>{Array.from({ length: preview.data.data.row_count }, (_, index) => (
                      <tr key={index}>{preview.data.data.schema.map((column) => <td key={column.name}>{String(preview.data.data.columns[column.name]?.[index] ?? "—")}</td>)}</tr>
                    ))}</tbody>
                  </table>
                </div>
              </div>
            )}
            {propose.data && (
              <p className="success-text" role="status">
                {propose.data.status === "pending_approval"
                  ? `Approval requested (${propose.data.approval_id}). After independent approval, select Propose GitHub PR again.`
                  : propose.data.pull_request_url
                    ? <>Pull request created: <a href={propose.data.pull_request_url} rel="noreferrer" target="_blank">{propose.data.pull_request_url}</a></>
                    : `Proposal status: ${propose.data.status}.`}
              </p>
            )}
            <div className="phase4-actions phase4-snapshot">
              <label>
                Snapshot as-of date
                <input
                  type="date"
                  value={snapshotDate}
                  onChange={(event) => setSnapshotDate(event.currentTarget.value)}
                />
              </label>
              <button
                disabled={freeze.isPending || !snapshotDate || intent.limit > 2000}
                onClick={() => freeze.mutate()}
                type="button"
              >
                {freeze.isPending ? "Submitting…" : "Request frozen result approval"}
              </button>
              {intent.limit > 2000 && <span>Reduce the selected query limit to 2,000 or fewer rows before freezing.</span>}
              {freeze.data && <span className="success-text">Snapshot request {freeze.data.approval_id} submitted for checker review.</span>}
            </div>
          </div>
        )}
        {tab === "approvals" && (
          <div aria-labelledby="phase4-tab-approvals" id="phase4-tabpanel" role="tabpanel">
            <h3>Frozen query results</h3>
            <div className="phase4-list">
              {snapshots.data?.map((snapshot) => (
                <article className="phase4-card" key={snapshot.id}>
                  <div><strong>{snapshot.model_name} · {snapshot.as_of_date}</strong><button onClick={() => setSelectedSnapshotId(snapshot.id)} type="button">View frozen result</button></div>
                  <p className="muted">Semantic version: {snapshot.semantic_version} · Generation: {snapshot.generation ?? "unknown"} · Created by {snapshot.created_by}</p>
                </article>
              ))}
              {snapshots.data?.length === 0 && <p className="muted">No approved frozen results are available in this security context.</p>}
            </div>
            {selectedSnapshot.data && (
              <div className="phase4-result">
                <h3>Frozen result · {selectedSnapshot.data.payload.data.row_count} rows</h3>
                <div className="table-scroll">
                  <table>
                    <thead><tr>{selectedSnapshot.data.payload.data.schema.map((column) => <th key={column.name}>{column.label ?? column.name}</th>)}</tr></thead>
                    <tbody>{Array.from({ length: selectedSnapshot.data.payload.data.row_count }, (_, index) => (
                      <tr key={index}>{selectedSnapshot.data.payload.data.schema.map((column) => <td key={column.name}>{String(selectedSnapshot.data.payload.data.columns[column.name]?.[index] ?? "—")}</td>)}</tr>
                    ))}</tbody>
                  </table>
                </div>
              </div>
            )}
            <h3>Pending and completed approvals</h3>
            <label className="phase4-note">Decision note<input value={note} onChange={(event) => setNote(event.currentTarget.value)} placeholder="Required for approval or rejection" /></label>
            <div className="phase4-list">
              {approvals.data?.map((approval) => (
                <article className="phase4-card" key={approval.id}>
                  <div><strong>{approval.artifact_type}</strong><span className={`phase4-status ${approval.status}`}>{approval.status}</span></div>
                  <p className="muted">Maker: {approval.maker_user_id} · Ref: {approval.artifact_ref ?? "pending"}</p>
                  <pre>{JSON.stringify(approval.diff_summary_json, null, 2)}</pre>
                  {approval.decision_notes && <p>{approval.decision_notes}</p>}
                  {approval.status === "pending" && (
                    <div className="phase4-actions">
                      <button disabled={!note.trim() || decide.isPending} onClick={() => decide.mutate({ id: approval.id, decision: "approved" })} type="button">Approve</button>
                      <button disabled={!note.trim() || decide.isPending} onClick={() => decide.mutate({ id: approval.id, decision: "rejected" })} type="button">Reject</button>
                    </div>
                  )}
                </article>
              ))}
              {approvals.data?.length === 0 && <p className="muted">No approval requests are available.</p>}
            </div>
            <h3>Semantic releases</h3>
            <p className="muted">A merged pull request is not active until the protected activation succeeds.</p>
            <div className="phase4-list">
              {releases.data?.map((release) => (
                <article className="phase4-card" key={release.draft_id}>
                  <div><strong>{release.candidate_version}</strong><span>{release.activated_at ? "Active" : release.approval_status}</span></div>
                  {release.provider_url && <a href={release.provider_url} rel="noreferrer" target="_blank">View pull request</a>}
                  <p className="muted">Check: {release.checked_head ?? "not verified"} · Maker: {release.maker_user_id}</p>
                  <div className="phase4-actions">
                    <button onClick={() => setSelectedReleaseId(release.draft_id)} type="button">Review exact files</button>
                    <button
                      disabled={activate.isPending || Boolean(release.activated_at) || !release.checked_head || release.approval_status !== "approved"}
                      onClick={() => activate.mutate(release.draft_id)}
                      type="button"
                    >Activate release</button>
                  </div>
                </article>
              ))}
              {releases.data?.length === 0 && <p className="muted">No semantic releases are available.</p>}
            </div>
            {releaseFiles.data && (
              <div className="phase4-result">
                <h3>Approved artifact · {releaseFiles.data.candidate_version}</h3>
                {Object.entries(releaseFiles.data.files).map(([name, content]) => (
                  <section key={name}><h4>{name}</h4><pre>{content}</pre></section>
                ))}
              </div>
            )}
          </div>
        )}
        {tab === "reconciliation" && (
          <div aria-labelledby="phase4-tab-reconciliation" id="phase4-tabpanel" role="tabpanel">
            <h3>Compare with a legacy report</h3>
            <p className="muted">Compares the first selected metric as one aggregate, without dimensions.</p>
            <form className="phase4-actions" onSubmit={(event) => {
              event.preventDefault();
              const value = new FormData(event.currentTarget).get("legacy-value");
              if (typeof value === "string") reconcile.mutate(value);
            }}>
              <label>Legacy value<input name="legacy-value" inputMode="decimal" required pattern="-?[0-9]+(\.[0-9]+)?" /></label>
              <button className="primary-button" disabled={reconcile.isPending} type="submit">Run exact comparison</button>
            </form>
            {reconcile.data && <p className="success-text" role="status">Comparison: {reconcile.data.status} · Caliper value: {reconcile.data.caliper_value ?? "unavailable"}</p>}
            <label className="phase4-note">Resolution note<input value={note} onChange={(event) => setNote(event.currentTarget.value)} placeholder="Required to explain an open discrepancy" /></label>
            <div className="phase4-list">
              {reconciliations.data?.map((record) => (
                <article className="phase4-card" key={record.id}>
                  <div><strong>{record.metric_name ?? record.model_name} · {record.period_label ?? "period"}</strong><span className={`phase4-status ${record.status}`}>{record.status}</span></div>
                  <p>Legacy: {record.legacy_value ?? "—"} · Caliper: {record.caliper_value ?? "—"}</p>
                  <p className="muted">Source: {record.legacy_source_label ?? "—"} · Semantic version: {record.semantic_version ?? "—"}</p>
                  {record.status === "open_discrepancy" && <button disabled={!note.trim() || explain.isPending} onClick={() => explain.mutate(record.id)} type="button">Record explanation</button>}
                  {record.decision_note && <p>{record.decision_note}</p>}
                </article>
              ))}
            </div>
          </div>
        )}
        {tab === "health" && (
          <div aria-labelledby="phase4-tab-health" id="phase4-tabpanel" role="tabpanel">
            <p className="muted">Rolling {health.data?.window.days ?? 30}-day window · {health.data?.window.timezone ?? "UTC"}</p>
            <div className="phase4-actions phase4-export">
              <label>
                CSV rows
                <select value={csvLimit} onChange={(event) => setCsvLimit(Number(event.currentTarget.value))}>
                  <option value={2000}>2,000 · interactive</option>
                  <option value={5000}>5,000 · interactive</option>
                  <option value={10000}>10,000 · background</option>
                </select>
              </label>
              <button disabled={csv.isPending} onClick={() => csv.mutate()} type="button">
                {csv.isPending ? "Preparing export…" : "Export CSV"}
              </button>
            </div>
            <div className="phase4-actions">
              <button
                disabled={spreadsheet.isPending || intent.limit > 5000}
                onClick={() => spreadsheet.mutate()}
                type="button"
              >
                Generate spreadsheet refresh code
              </button>
              {intent.limit > 5000 && <span>Reduce the selected query limit to 5,000 or fewer rows.</span>}
              {refreshCode && (
                <label>
                  One-use refresh code
                  <input readOnly value={refreshCode.code} onFocus={(event) => event.currentTarget.select()} />
                </label>
              )}
            </div>
            <p className="muted">Use the code once within 60 seconds; do not save it in a workbook or script.</p>
            {capabilities.data?.can_run_security_canary && (
              <button disabled={canary.isPending} onClick={() => canary.mutate()} type="button">
                {canary.isPending ? "Running security canary…" : "Run synthetic security canary"}
              </button>
            )}
            {canary.data && <p className="success-text" role="status">Security canary {canary.data.status}.</p>}
            {health.data?.alerts.map((alert) => <p className="phase4-alert" key={alert} role="status">{alert}</p>)}
            {(["system", "governance", "adoption"] as const).map((group) => (
              <section className="phase4-health-group" key={group}>
                <h3>{group}</h3>
                <dl>{Object.entries(health.data?.[group] ?? {}).map(([name, metric]) => (
                  <div key={name}>
                    <dt>{name.replaceAll("_", " ")}</dt>
                    <dd className={`phase4-status ${metric.state ?? "unknown"}`}>
                      {metric.value === null ? "Unknown" : metric.unit === "ratio"
                        ? `${(metric.value * 100).toFixed(1)}%`
                        : `${metric.value}${metric.unit === "ms" || name.endsWith("_ms") ? " ms" : ""}`}
                      {metric.value !== null && metric.state === "breached" && " · Breached"}
                      {metric.value !== null && metric.state === "measured" && " · Measured"}
                    </dd>
                    {metric.source && <small>{metric.source}{metric.denominator !== undefined ? ` · ${metric.numerator}/${metric.denominator}` : ""}{metric.sample_size !== undefined ? ` · ${metric.sample_size} sessions` : ""}{metric.unclosed_sessions ? ` · ${metric.unclosed_sessions} unclosed sessions excluded` : ""}{metric.missing_inventories ? ` · ${metric.missing_inventories} missing inventories` : ""}</small>}
                  </div>
                ))}</dl>
              </section>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

function downloadText(filename: string, text: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
