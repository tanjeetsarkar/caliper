import * as Tabs from "@radix-ui/react-tabs";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";

import { downloadText } from "../api/client";
import { createDraft, downloadDraftPatch, listDrafts, previewDraft, submitDraft, type Draft, type DraftInput, type SubmitResult } from "../api/drafts";
import { humanError } from "../api/errors";
import {
  approveVersion,
  getVersionDiff,
  listVersions,
  makeVersionLive,
  needsApproval,
  syncVersions,
  type Version,
  type VersionList,
} from "../api/versions";
import { useAuth } from "../auth/AuthContext";
import { useCatalog } from "../hooks/useCatalog";
import { usePageTitle } from "../hooks/usePageTitle";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { Dialog, Drawer } from "../ui/Dialog";
import { EmptyState } from "../ui/EmptyState";
import { ErrorNotice } from "../ui/ErrorNotice";
import { useToast } from "../ui/Toast";
import { humanize } from "../viz/data";
import { DataTable } from "../viz/DataTable";
import { formatDate } from "./DashboardsPage";

const STATE_LABELS: Record<Version["state"], string> = {
  live: "Live",
  available: "Available",
  previous: "Previous",
  invalid: "Has errors",
};

export function ChangesPage() {
  usePageTitle("Changes");
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "drafts" ? "drafts" : "versions";
  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Changes</h1>
          <p className="lead">
            Metric definitions live in Git. Each commit is a metric version; stewards choose which version is live for everyone.
          </p>
        </div>
      </header>
      <Tabs.Root value={tab} onValueChange={(value) => setParams(value === "drafts" ? { tab: "drafts" } : {}, { replace: true })}>
        <Tabs.List className="tabs-list" aria-label="Changes sections">
          <Tabs.Trigger className="tab" value="versions">Metric versions</Tabs.Trigger>
          <Tabs.Trigger className="tab" value="drafts">Drafts</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="versions" className="tab-panel"><VersionsPanel /></Tabs.Content>
        <Tabs.Content value="drafts" className="tab-panel"><DraftsPanel /></Tabs.Content>
      </Tabs.Root>
    </div>
  );
}

export function GitStatus({ data }: { data: VersionList }) {
  return (
    <dl className="facts">
      <div><dt>Branch</dt><dd><code>{data.branch}</code></dd></div>
      <div><dt>Remote</dt><dd>{data.remote ?? "None (local repository only)"}</dd></div>
      <div><dt>Last synced</dt><dd>{data.last_synced_at ? formatDate(data.last_synced_at) : "Never"}</dd></div>
      <div><dt>Live version</dt><dd>{data.live ? <><code>{data.live.short_sha}</code> {data.live.subject}</> : "None yet"}</dd></div>
    </dl>
  );
}

function VersionsPanel() {
  const auth = useAuth();
  const steward = auth.can("steward");
  const toast = useToast();
  const queryClient = useQueryClient();
  const versions = useQuery({ queryKey: ["versions"], queryFn: ({ signal }) => listVersions(signal) });
  const [diffFor, setDiffFor] = useState<Version | null>(null);
  const [liveFor, setLiveFor] = useState<Version | null>(null);
  const refresh = (data?: VersionList) => {
    if (data) queryClient.setQueryData(["versions"], data);
    else void queryClient.invalidateQueries({ queryKey: ["versions"] });
  };
  const sync = useMutation({
    mutationFn: syncVersions,
    onSuccess: (data) => {
      refresh(data);
      toast({ title: "Synced with Git", description: `${data.versions.length} versions on ${data.branch}.` });
    },
    onError: (error) => toast({ title: "Couldn't sync", description: humanError(error, "sync metric versions", "Steward").message, tone: "error" }),
  });
  const approve = useMutation({
    mutationFn: (version: Version) => approveVersion(version.sha),
    onSuccess: (version) => {
      refresh();
      toast({ title: "Version approved", description: version.subject });
    },
    onError: (error) => toast({ title: "Couldn't approve", description: humanError(error, "approve metric versions", "Steward").message, tone: "error" }),
  });
  const makeLive = useMutation({
    mutationFn: (version: Version) => makeVersionLive(version.sha),
    onSuccess: (version) => {
      refresh();
      void queryClient.invalidateQueries({ queryKey: ["catalog"] });
      void queryClient.invalidateQueries({ queryKey: ["query"] });
      setLiveFor(null);
      toast({ title: "Metric version is live", description: `${version.short_sha} ${version.subject}` });
    },
  });

  if (versions.error) return <ErrorNotice error={versions.error} action="see metric versions" onRetry={() => void versions.refetch()} />;
  if (!versions.data) return <p role="status">Loading versions…</p>;
  const live = versions.data.live;
  const liveIndex = versions.data.versions.findIndex((version) => version.state === "live");
  const isRollback = (version: Version) => liveIndex >= 0 && versions.data.versions.indexOf(version) > liveIndex;

  return (
    <>
      <section className="card" aria-labelledby="git-heading">
        <div className="card-header">
          <h2 id="git-heading">Git repository</h2>
          <button type="button" className="button" onClick={() => sync.mutate()} disabled={sync.isPending}>
            {sync.isPending ? "Syncing…" : "Sync"}
          </button>
        </div>
        <GitStatus data={versions.data} />
      </section>
      {versions.data.versions.length === 0 ? (
        <EmptyState title="No metric versions yet">Commits to the metric repository appear here. Submit a draft or push a commit, then press Sync.</EmptyState>
      ) : (
        <table className="data-table list-table">
          <caption className="visually-hidden">Metric versions, newest first</caption>
          <thead>
            <tr><th scope="col">Version</th><th scope="col">Status</th><th scope="col">Author</th><th scope="col">Date</th><th scope="col"><span className="visually-hidden">Actions</span></th></tr>
          </thead>
          <tbody>
            {versions.data.versions.map((version) => (
              <tr key={version.sha}>
                <td>
                  <strong>{version.subject}</strong> <code className="hint">{version.short_sha}</code>
                  {version.errors.length > 0 && <ul className="field-error">{version.errors.map((error) => <li key={error}>{error}</li>)}</ul>}
                </td>
                <td>
                  <span className={`badge ${version.state}`}>{STATE_LABELS[version.state]}</span>
                  {version.regulated_change && (
                    <span className={`badge ${needsApproval(version) ? "warning" : "ok"}`}>
                      {needsApproval(version) ? "Needs approval" : "Approved"}
                    </span>
                  )}
                </td>
                <td>{version.author}</td>
                <td>{formatDate(version.committed_at)}</td>
                <td className="row-actions">
                  <button type="button" className="button small" onClick={() => setDiffFor(version)} aria-label={`See changes in ${version.short_sha}`}>
                    See changes
                  </button>
                  {steward && needsApproval(version) && version.state !== "invalid" && (
                    <button type="button" className="button small" disabled={approve.isPending} onClick={() => approve.mutate(version)}>Approve</button>
                  )}
                  {steward && version.state !== "live" && version.state !== "invalid" && (
                    <button
                      type="button"
                      className={isRollback(version) ? "button small" : "button small primary"}
                      onClick={() => { makeLive.reset(); setLiveFor(version); }}
                      disabled={needsApproval(version)}
                      title={needsApproval(version) ? "This version needs approval first." : undefined}
                    >
                      {isRollback(version) ? "Roll back to this version" : "Make live"}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <DiffDrawer version={diffFor} onClose={() => setDiffFor(null)} />
      <ConfirmDialog
        open={liveFor !== null}
        onOpenChange={(open) => !open && setLiveFor(null)}
        title={liveFor && isRollback(liveFor) ? "Roll back to this version?" : "Make this version live?"}
        confirmLabel={liveFor && isRollback(liveFor) ? "Roll back" : "Make live"}
        pending={makeLive.isPending}
        error={makeLive.error}
        onConfirm={() => liveFor && makeLive.mutate(liveFor)}
      >
        <p>
          Every dashboard, chart, CSV download and AI client will use <strong>{liveFor?.subject}</strong> (<code>{liveFor?.short_sha}</code>) right away.
          {live && <> The current live version is <code>{live.short_sha}</code>; you can roll back to it later.</>}
        </p>
      </ConfirmDialog>
    </>
  );
}

function DiffDrawer({ version, onClose }: { version: Version | null; onClose: () => void }) {
  const diff = useQuery({
    queryKey: ["version-diff", version?.sha],
    queryFn: ({ signal }) => getVersionDiff(version?.sha ?? "", signal),
    enabled: Boolean(version),
  });
  const summary = diff.data?.summary;
  const groups = summary ? [
    { label: "Metrics added", items: summary.metrics_added },
    { label: "Metrics changed", items: summary.metrics_changed },
    { label: "Metrics removed", items: summary.metrics_removed },
    { label: "Data sets changed", items: summary.models_changed },
  ].filter((group) => group.items.length > 0) : [];
  return (
    <Drawer open={version !== null} onOpenChange={(open) => !open && onClose()} title="What changed" description={version ? `${version.subject} (${version.short_sha})` : undefined}>
      {diff.error && <ErrorNotice error={diff.error} action="see version changes" onRetry={() => void diff.refetch()} />}
      {diff.isPending && <p role="status">Loading changes…</p>}
      {summary && (
        <section aria-label="Summary">
          {groups.length === 0 && <p>No metric definitions changed in this version.</p>}
          {groups.map((group) => (
            <div key={group.label}>
              <h3>{group.label}</h3>
              <ul>{group.items.map((item) => <li key={item}>{humanize(item)} <code className="hint">{item}</code></li>)}</ul>
            </div>
          ))}
        </section>
      )}
      {diff.data?.files.map((file) => (
        <details key={file.path} className="file-diff">
          <summary><span className={`badge ${file.status}`}>{humanize(file.status)}</span> <code>{file.path}</code></summary>
          <pre className="diff" aria-label={`Changes in ${file.path}`}>
            {file.diff.split("\n").map((line, index) => (
              <span key={index} className={line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : undefined}>{line}{"\n"}</span>
            ))}
          </pre>
        </details>
      ))}
    </Drawer>
  );
}

function DraftsPanel() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const drafts = useQuery({ queryKey: ["drafts"], queryFn: ({ signal }) => listDrafts(signal) });
  const [createOpen, setCreateOpen] = useState(false);
  const [previewFor, setPreviewFor] = useState<Draft | null>(null);
  const [submitted, setSubmitted] = useState<{ draft: Draft; result: SubmitResult } | null>(null);
  const submit = useMutation({
    mutationFn: (draft: Draft) => submitDraft(draft.id),
    onSuccess: (result, draft) => {
      void queryClient.invalidateQueries({ queryKey: ["drafts"] });
      void queryClient.invalidateQueries({ queryKey: ["versions"] });
      setSubmitted({ draft, result });
    },
    onError: (error) => toast({ title: "Couldn't submit", description: humanError(error, "submit drafts", "Analyst").message, tone: "error" }),
  });
  const patch = async (draft: Draft) => {
    try {
      downloadText(await downloadDraftPatch(draft.id), `${draft.name}.patch`, "text/x-patch");
    } catch (error) {
      toast({ title: "Couldn't download the patch", description: humanError(error, "download patches").message, tone: "error" });
    }
  };
  return (
    <>
      <div className="card-header">
        <p className="lead">Propose a new metric built from existing ones. Submitting creates a Git commit on its own branch for review.</p>
        <button type="button" className="button primary" onClick={() => setCreateOpen(true)}>New metric draft</button>
      </div>
      {drafts.error && <ErrorNotice error={drafts.error} action="see drafts" onRetry={() => void drafts.refetch()} />}
      {drafts.isPending && <p role="status">Loading drafts…</p>}
      {drafts.data?.length === 0 && (
        <EmptyState title="No drafts yet" action={<button type="button" className="button primary" onClick={() => setCreateOpen(true)}>New metric draft</button>}>
          Drafts let you try a new metric on real data before anyone else sees it.
        </EmptyState>
      )}
      {drafts.data && drafts.data.length > 0 && (
        <table className="data-table list-table">
          <caption className="visually-hidden">Metric drafts</caption>
          <thead>
            <tr><th scope="col">Metric</th><th scope="col">Data set</th><th scope="col">Status</th><th scope="col">Created</th><th scope="col"><span className="visually-hidden">Actions</span></th></tr>
          </thead>
          <tbody>
            {drafts.data.map((draft) => (
              <tr key={draft.id}>
                <td><strong>{draft.label}</strong> <code className="hint">{draft.name}</code></td>
                <td>{humanize(draft.model)}</td>
                <td>
                  <span className={`badge ${draft.status}`}>{draft.status === "submitted" ? "Submitted" : "Draft"}</span>
                  {draft.branch && <div className="hint">Branch <code>{draft.branch}</code>{draft.commit && <> · <code>{draft.commit.slice(0, 8)}</code></>}</div>}
                </td>
                <td>{formatDate(draft.created_at)} <span className="hint">by {draft.created_by}</span></td>
                <td className="row-actions">
                  <button type="button" className="button small" onClick={() => setPreviewFor(draft)} aria-label={`Preview ${draft.label}`}>Preview</button>
                  {draft.status === "draft" && (
                    <button type="button" className="button small primary" disabled={submit.isPending} onClick={() => submit.mutate(draft)} aria-label={`Submit ${draft.label}`}>
                      Submit
                    </button>
                  )}
                  <button type="button" className="button small" onClick={() => void patch(draft)} aria-label={`Download patch for ${draft.label}`}>Download patch</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {createOpen && <DraftDialog open={createOpen} onOpenChange={setCreateOpen} />}
      <PreviewDrawer draft={previewFor} onClose={() => setPreviewFor(null)} />
      <Dialog
        open={submitted !== null}
        onOpenChange={(open) => !open && setSubmitted(null)}
        title="Draft submitted"
        footer={
          <>
            {submitted && !submitted.result.pushed && (
              <button type="button" className="button" onClick={() => void patch(submitted.draft)}>Download patch</button>
            )}
            <button type="button" className="button primary" onClick={() => setSubmitted(null)}>Done</button>
          </>
        }
      >
        {submitted && (
          <>
            <p>
              “{submitted.draft.label}” was committed to branch <code>{submitted.result.branch}</code> as <code>{submitted.result.commit.slice(0, 8)}</code>.
            </p>
            <p>
              {submitted.result.pushed
                ? <>It was pushed to <code>{submitted.result.remote}</code>. Open a review there; once merged and synced, a steward can make it live.</>
                : "There is no Git remote, so it was not pushed. Download the patch and share it for review."}
            </p>
          </>
        )}
      </Dialog>
    </>
  );
}

function PreviewDrawer({ draft, onClose }: { draft: Draft | null; onClose: () => void }) {
  const preview = useQuery({
    queryKey: ["draft-preview", draft?.id],
    queryFn: ({ signal }) => previewDraft(draft as Draft, signal),
    enabled: Boolean(draft),
    retry: false,
  });
  return (
    <Drawer open={draft !== null} onOpenChange={(open) => !open && onClose()} title="Preview draft" description={draft?.label}>
      {preview.error && <ErrorNotice error={preview.error} action="preview drafts" role="Analyst" onRetry={() => void preview.refetch()} />}
      {preview.isPending && <p role="status">Running the draft metric…</p>}
      {preview.data && <DataTable result={preview.data} caption={`Preview of ${draft?.label ?? "draft"}`} />}
      {draft && (
        <details>
          <summary>Definition (YAML)</summary>
          <pre className="mono">{draft.yaml}</pre>
        </details>
      )}
    </Drawer>
  );
}

const EMPTY_DRAFT: DraftInput = {
  model: "",
  name: "",
  label: "",
  source_metric: "",
  aggregation: "sum",
  denominator_metric: null,
  owner: "",
  stakeholder_summary: "",
  analyst_guidance: "",
  glossary_refs: [],
};

function DraftDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const auth = useAuth();
  const catalog = useCatalog();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<DraftInput>({ ...EMPTY_DRAFT, owner: auth.user?.subject ?? "" });
  const [touched, setTouched] = useState(false);
  const model = catalog.data?.models.find((entry) => entry.name === draft.model);
  const set = (patch: Partial<DraftInput>) => setDraft({ ...draft, ...patch });
  const problems = [
    !draft.model && "Choose a data set.",
    !/^[a-z][a-z0-9_]*$/.test(draft.name) && "Use lowercase letters, numbers and underscores for the name (for example net_revenue).",
    !draft.label.trim() && "Give the metric a label.",
    !draft.source_metric && "Choose the metric to build on.",
    draft.aggregation === "ratio" && !draft.denominator_metric && "Choose the metric to divide by.",
    !draft.stakeholder_summary.trim() && "Describe the metric in plain words.",
  ].filter(Boolean) as string[];
  const create = useMutation({
    mutationFn: () => createDraft({ ...draft, denominator_metric: draft.aggregation === "ratio" ? draft.denominator_metric : null }),
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ["drafts"] });
      toast({ title: "Draft created", description: created.label });
      onOpenChange(false);
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="New metric draft"
      description="Build a metric from metrics that already exist. Nobody else sees it until it is submitted and made live."
      className="wide"
      footer={
        <>
          <button type="button" className="button" onClick={() => onOpenChange(false)}>Cancel</button>
          <button type="submit" form="draft-form" className="button primary" disabled={create.isPending}>
            {create.isPending ? "Creating…" : "Create draft"}
          </button>
        </>
      }
    >
      <form
        id="draft-form"
        className="form-grid"
        onSubmit={(event) => {
          event.preventDefault();
          setTouched(true);
          if (problems.length === 0) create.mutate();
        }}
      >
        <div className="field">
          <label htmlFor="draft-model">Data set</label>
          <select id="draft-model" value={draft.model} onChange={(event) => set({ model: event.currentTarget.value, source_metric: "", denominator_metric: null })}>
            <option value="">Choose a data set</option>
            {catalog.data?.models.map((entry) => <option key={entry.name} value={entry.name}>{entry.label}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor="draft-label">Label</label>
          <input
            id="draft-label"
            value={draft.label}
            onChange={(event) => {
              const label = event.currentTarget.value;
              const autoName = draft.name === slug(draft.label);
              set({ label, ...(autoName ? { name: slug(label) } : {}) });
            }}
          />
        </div>
        <div className="field">
          <label htmlFor="draft-name">Name in YAML</label>
          <input id="draft-name" className="mono" value={draft.name} onChange={(event) => set({ name: event.currentTarget.value })} aria-describedby="draft-name-hint" />
          <p className="hint" id="draft-name-hint">Lowercase letters, numbers and underscores.</p>
        </div>
        <div className="field">
          <label htmlFor="draft-aggregation">Calculation</label>
          <select id="draft-aggregation" value={draft.aggregation} onChange={(event) => set({ aggregation: event.currentTarget.value as DraftInput["aggregation"] })}>
            <option value="sum">Total (sum)</option>
            <option value="avg">Average</option>
            <option value="ratio">Ratio (one metric divided by another)</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="draft-source">{draft.aggregation === "ratio" ? "Numerator metric" : "Based on metric"}</label>
          <select id="draft-source" value={draft.source_metric} onChange={(event) => set({ source_metric: event.currentTarget.value })} disabled={!model}>
            <option value="">Choose a metric</option>
            {model?.metrics.map((metric) => <option key={metric.name} value={metric.name}>{metric.label}</option>)}
          </select>
        </div>
        {draft.aggregation === "ratio" && (
          <div className="field">
            <label htmlFor="draft-denominator">Divide by metric</label>
            <select id="draft-denominator" value={draft.denominator_metric ?? ""} onChange={(event) => set({ denominator_metric: event.currentTarget.value || null })} disabled={!model}>
              <option value="">Choose a metric</option>
              {model?.metrics.map((metric) => <option key={metric.name} value={metric.name}>{metric.label}</option>)}
            </select>
          </div>
        )}
        <div className="field span-2">
          <label htmlFor="draft-summary">Plain-language description</label>
          <textarea id="draft-summary" rows={2} value={draft.stakeholder_summary} onChange={(event) => set({ stakeholder_summary: event.currentTarget.value })} />
        </div>
        <div className="field span-2">
          <label htmlFor="draft-guidance">Notes for analysts (optional)</label>
          <textarea id="draft-guidance" rows={2} value={draft.analyst_guidance} onChange={(event) => set({ analyst_guidance: event.currentTarget.value })} />
        </div>
        <div className="field">
          <label htmlFor="draft-owner">Owner</label>
          <input id="draft-owner" value={draft.owner} onChange={(event) => set({ owner: event.currentTarget.value })} />
        </div>
      </form>
      {touched && problems.length > 0 && (
        <div className="field-error" role="alert">
          <ul>{problems.map((problem) => <li key={problem}>{problem}</li>)}</ul>
        </div>
      )}
      {create.error && <ErrorNotice error={create.error} action="create drafts" role="Analyst" />}
    </Dialog>
  );
}

function slug(text: string): string {
  return text.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").replace(/^(\d)/, "m_$1");
}
