import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { createAnnotation } from "../../api/client";

interface PointAnnotationProps {
  dashboardId?: string;
  target: Record<string, unknown>;
  filterContext: Record<string, unknown>;
  readOnly?: boolean;
  onSaved?: (dashboardId: string) => void;
}

export function PointAnnotation({ dashboardId, target, filterContext, readOnly, onSaved }: PointAnnotationProps) {
  const [note, setNote] = useState("");
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => createAnnotation(dashboardId ?? "", target, note, filterContext),
    onSuccess: async (annotation) => {
      setNote("");
      onSaved?.(annotation.dashboard_id);
      await queryClient.invalidateQueries({ queryKey: ["annotations", dashboardId] });
    },
  });

  if (!dashboardId) return null;
  if (readOnly) return <p className="muted">Read-only access: annotations cannot be added.</p>;
  return (
    <form
      className="annotation-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (note.trim()) mutation.mutate();
      }}
    >
      <label htmlFor="point-note">Add a contextual note</label>
      <div>
        <input
          id="point-note"
          value={note}
          maxLength={4000}
          onChange={(event) => setNote(event.currentTarget.value)}
          placeholder="Explain this point for your team"
        />
        <button type="submit" disabled={!note.trim() || mutation.isPending}>
          {mutation.isPending ? "Saving…" : "Add note"}
        </button>
      </div>
      {mutation.error && <p className="error-text">{mutation.error.message}</p>}
      {mutation.isSuccess && <p className="success-text">Note saved.</p>}
    </form>
  );
}
