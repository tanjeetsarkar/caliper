import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { createAnnotation, listAnnotations } from "../../api/dashboards";
import { ErrorNotice } from "../../ui/ErrorNotice";

interface PointAnnotationProps {
  dashboardId?: string;
  target: Record<string, unknown>;
  filterContext: Record<string, unknown>;
  readOnly?: boolean;
}

/** Notes attached to a dashboard item; shown inside "Explain this number". */
export function PointAnnotation({ dashboardId, target, filterContext, readOnly }: PointAnnotationProps) {
  const [note, setNote] = useState("");
  const queryClient = useQueryClient();
  const notes = useQuery({
    queryKey: ["annotations", dashboardId],
    queryFn: ({ signal }) => listAnnotations(dashboardId ?? "", signal),
    enabled: Boolean(dashboardId),
  });
  const mutation = useMutation({
    mutationFn: () => createAnnotation({ dashboard_id: dashboardId ?? "", target, note, filter_context: filterContext }),
    onSuccess: async () => {
      setNote("");
      await queryClient.invalidateQueries({ queryKey: ["annotations", dashboardId] });
    },
  });

  if (!dashboardId) return null;
  const itemNotes = (notes.data ?? []).filter((item) => item.target.item_id === target.item_id);
  return (
    <section className="notes" aria-label="Notes">
      <h3>Notes</h3>
      {itemNotes.length === 0 && <p className="hint">No notes yet.</p>}
      <ul>
        {itemNotes.map((item) => <li key={item.id}>{item.note} <span className="hint">— {item.author_id}</span></li>)}
      </ul>
      {readOnly ? (
        <p className="hint">Read-only access: notes cannot be added.</p>
      ) : (
        <form
          className="inline-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (note.trim()) mutation.mutate();
          }}
        >
          <label htmlFor="point-note">Add a note for your team</label>
          <div className="row">
            <input id="point-note" value={note} maxLength={4000} onChange={(event) => setNote(event.currentTarget.value)} />
            <button type="submit" className="button" disabled={!note.trim() || mutation.isPending}>
              {mutation.isPending ? "Saving…" : "Add note"}
            </button>
          </div>
          {mutation.error && <ErrorNotice error={mutation.error} action="add notes" role="Analyst" />}
        </form>
      )}
    </section>
  );
}
