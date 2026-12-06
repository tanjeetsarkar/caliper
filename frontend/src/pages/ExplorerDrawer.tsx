import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { fetchCatalog, type QueryIntent } from "../api/client";
import { ChartTile } from "../components/tiles/ChartTile";
import { useQueryIntent } from "../hooks/useQueryIntent";

interface ExplorerDrawerProps {
  intent: QueryIntent;
  onClose: () => void;
  onGlossarySelect?: (term: string) => void;
  onExplore?: () => void;
}

interface ExplorationDraft {
  model: string;
  metric: string;
  dimension: string;
  filterDimension: string;
  filterValue: string;
}

export function ExplorerDrawer({ intent, onClose, onGlossarySelect, onExplore }: ExplorerDrawerProps) {
  const firstFilter = intent.filters?.[0];
  const [draft, setDraft] = useState<ExplorationDraft>({
    model: intent.model,
    metric: intent.metrics[0] ?? "",
    dimension: intent.dimensions?.[0]?.name ?? "",
    filterDimension: firstFilter?.dimension ?? "",
    filterValue: firstFilter ? String(firstFilter.values[0] ?? "") : "",
  });
  const [formError, setFormError] = useState<string | null>(null);
  const panel = useRef<HTMLElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const catalog = useQuery({
    queryKey: ["catalog", ""],
    queryFn: ({ signal }) => fetchCatalog("", signal),
    staleTime: 60_000,
  });
  const query = useQueryIntent({ ...intent, source_surface: "explorer" }, true, false);
  const selectedModel = catalog.data?.models.find((model) => model.name === draft.model);

  useEffect(() => {
    const previous = document.activeElement;
    closeButton.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key !== "Tab" || !panel.current) return;
      const focusable = panel.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), select:not([disabled]), summary, [tabindex]:not([tabindex="-1"])',
      );
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus();
    };
  }, [onClose]);

  const run = () => {
    if (Boolean(draft.filterDimension) !== Boolean(draft.filterValue.trim())) {
      setFormError("Choose both a filter dimension and a value, or leave both empty.");
      return;
    }
    if (!selectedModel?.metrics.some((metric) => metric.name === draft.metric)) {
      setFormError("Choose an available metric.");
      return;
    }
    setFormError(null);
    const changedModel = draft.model !== intent.model;
    query.setIntent(() => ({
      ...intent,
      client_request_id: null,
      source_surface: "explorer",
      model: draft.model,
      metrics: [draft.metric],
      dimensions: draft.dimension ? [{ name: draft.dimension, granularity: null }] : [],
      time_range: changedModel ? null : intent.time_range,
      comparison: { enabled: false, mode: "previous_period" },
      filters: draft.filterDimension
        ? [{ dimension: draft.filterDimension, operator: "eq", values: [draft.filterValue.trim()] }]
        : [],
      order_by: draft.dimension ? [{ field: draft.dimension, direction: "asc" }] : [],
      as_of_date: changedModel ? null : intent.as_of_date,
    }));
    onExplore?.();
  };
  const result = query.data;
  const columns = result?.data.schema ?? [];
  const rows = result?.data.row_count ?? 0;
  const filters = (query.intent.filters ?? []).map(
    (filter) => `${filter.dimension}: ${filter.values.join(", ")}`,
  );
  return (
    <div className="drawer-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget) onClose();
    }}>
      <aside ref={panel} className="explorer-drawer" role="dialog" aria-modal="true" aria-labelledby="explorer-title">
        <header>
          <div>
            <p className="eyebrow">Tier 3 · Explorer</p>
            <h2 id="explorer-title">Explore governed data</h2>
          </div>
          <button ref={closeButton} type="button" className="icon-button" aria-label="Close explorer" onClick={onClose}>×</button>
        </header>
        {catalog.error && (
          <div role="alert" className="error-text">
            Could not load the semantic catalog. <button type="button" onClick={() => void catalog.refetch()}>Retry</button>
          </div>
        )}
        {catalog.isPending && <p className="muted">Loading the semantic catalog…</p>}
        {catalog.data && (
          <form className="explorer-controls" onSubmit={(event) => { event.preventDefault(); run(); }}>
            <label>
              Data model
              <select
                value={draft.model}
                onChange={(event) => {
                  const model = catalog.data.models.find((item) => item.name === event.currentTarget.value);
                  setDraft({
                    model: event.currentTarget.value,
                    metric: model?.metrics[0]?.name ?? "",
                    dimension: "",
                    filterDimension: "",
                    filterValue: "",
                  });
                }}
              >
                {catalog.data.models.map((model) => <option key={model.name} value={model.name}>{model.label}</option>)}
              </select>
            </label>
            <label>
              Metric
              <select value={draft.metric} onChange={(event) => setDraft({ ...draft, metric: event.currentTarget.value })}>
                {selectedModel?.metrics.map((metric) => <option key={metric.name} value={metric.name}>{metric.label}</option>)}
              </select>
            </label>
            <label>
              Group by
              <select value={draft.dimension} onChange={(event) => setDraft({ ...draft, dimension: event.currentTarget.value })}>
                <option value="">All records</option>
                {selectedModel?.dimensions.map((dimension) => <option key={dimension.name} value={dimension.name}>{dimension.name}</option>)}
              </select>
            </label>
            <label>
              Filter dimension
              <select value={draft.filterDimension} onChange={(event) => setDraft({ ...draft, filterDimension: event.currentTarget.value })}>
                <option value="">No filter</option>
                {selectedModel?.dimensions.map((dimension) => <option key={dimension.name} value={dimension.name}>{dimension.name}</option>)}
              </select>
            </label>
            <label>
              Filter value
              <input value={draft.filterValue} onChange={(event) => setDraft({ ...draft, filterValue: event.currentTarget.value })} />
            </label>
            <button type="submit" className="primary-button" disabled={!selectedModel}>Run exploration</button>
            {formError && <p className="error-text" role="alert">{formError}</p>}
          </form>
        )}
        <ChartTile
          title="Explorer results"
          result={result}
          isPending={query.isPending}
          isFetching={query.isFetching}
          error={query.error}
          onRetry={() => void query.refetch()}
          filters={filters}
          onGlossarySelect={onGlossarySelect}
          onResetFilters={() => {
            setDraft({ ...draft, filterDimension: "", filterValue: "" });
            query.setIntent((current) => ({ ...current, filters: [] }));
          }}
        >
          <p className="muted">
            {query.intent.model} · {rows.toLocaleString()} rows · secured semantic query
            {result?.data.truncated ? " · result limit reached" : ""}
          </p>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>{columns.map((column) => <th key={column.name}>{column.label ?? column.name}</th>)}</tr>
              </thead>
              <tbody>
                {Array.from({ length: rows }, (_, rowIndex) => (
                  <tr key={rowIndex}>
                    {columns.map((column) => (
                      <td key={column.name}>{formatCell(result?.data.columns[column.name]?.[rowIndex])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </ChartTile>
      </aside>
    </div>
  );
}

function formatCell(value: unknown): string {
  if (typeof value === "number") return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);
  return value == null ? "—" : String(value);
}
