import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { createDashboard, emptyDefinition, importDashboardYaml } from "../api/dashboards";
import { Dialog } from "../ui/Dialog";
import { ErrorNotice } from "../ui/ErrorNotice";
import { useToast } from "../ui/Toast";

export function NewDashboardDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [touched, setTouched] = useState(false);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const mutation = useMutation({
    mutationFn: () => createDashboard({ title: title.trim(), description, definition: emptyDefinition() }),
    onSuccess: (dashboard) => {
      void queryClient.invalidateQueries({ queryKey: ["dashboards"] });
      toast({ title: "Dashboard created", description: dashboard.title });
      onOpenChange(false);
      navigate(`/dashboards/${dashboard.id}?edit=1`);
    },
  });
  const titleError = touched && !title.trim() ? "Give the dashboard a title." : null;
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="New dashboard"
      description="You can add charts, filters and tabs next."
      footer={
        <>
          <button type="button" className="button" onClick={() => onOpenChange(false)}>Cancel</button>
          <button type="submit" form="new-dashboard-form" className="button primary" disabled={mutation.isPending}>
            {mutation.isPending ? "Creating…" : "Create dashboard"}
          </button>
        </>
      }
    >
      <form
        id="new-dashboard-form"
        onSubmit={(event) => {
          event.preventDefault();
          setTouched(true);
          if (title.trim()) mutation.mutate();
        }}
      >
        <div className="field">
          <label htmlFor="new-dashboard-title">Title</label>
          <input
            id="new-dashboard-title"
            value={title}
            onChange={(event) => setTitle(event.currentTarget.value)}
            aria-invalid={titleError ? true : undefined}
            aria-describedby={titleError ? "new-dashboard-title-error" : undefined}
          />
          {titleError && <p className="field-error" id="new-dashboard-title-error">{titleError}</p>}
        </div>
        <div className="field">
          <label htmlFor="new-dashboard-description">Description (optional)</label>
          <textarea id="new-dashboard-description" rows={2} value={description} onChange={(event) => setDescription(event.currentTarget.value)} />
        </div>
      </form>
      {mutation.error && <ErrorNotice error={mutation.error} action="create dashboards" role="Analyst" />}
    </Dialog>
  );
}

export function ImportDashboardDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [yaml, setYaml] = useState("");
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const mutation = useMutation({
    mutationFn: () => importDashboardYaml(yaml),
    onSuccess: (dashboard) => {
      void queryClient.invalidateQueries({ queryKey: ["dashboards"] });
      void queryClient.invalidateQueries({ queryKey: ["charts"] });
      toast({ title: "Dashboard imported", description: dashboard.title });
      onOpenChange(false);
      navigate(`/dashboards/${dashboard.id}`);
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Import dashboard"
      description="Paste or upload a dashboard YAML file exported from Caliper."
      footer={
        <>
          <button type="button" className="button" onClick={() => onOpenChange(false)}>Cancel</button>
          <button type="button" className="button primary" disabled={!yaml.trim() || mutation.isPending} onClick={() => mutation.mutate()}>
            {mutation.isPending ? "Importing…" : "Import"}
          </button>
        </>
      }
    >
      <div className="field">
        <label htmlFor="import-file">YAML file</label>
        <input
          id="import-file"
          type="file"
          accept=".yaml,.yml,text/yaml"
          onChange={(event) => void event.currentTarget.files?.[0]?.text().then(setYaml)}
        />
      </div>
      <div className="field">
        <label htmlFor="import-yaml">YAML</label>
        <textarea id="import-yaml" rows={10} className="mono" value={yaml} onChange={(event) => setYaml(event.currentTarget.value)} />
      </div>
      {mutation.error && <ErrorNotice error={mutation.error} action="import dashboards" role="Analyst" />}
    </Dialog>
  );
}
