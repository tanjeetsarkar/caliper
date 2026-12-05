import type { ReactNode } from "react";

import { ApiError, type QueryResult } from "../../api/client";
import { certificationLabel, ProvenancePopover } from "./ProvenancePopover";

interface ChartTileProps {
  title: string;
  result?: QueryResult;
  isPending: boolean;
  isFetching: boolean;
  error: Error | null;
  onRetry: () => void;
  filters?: string[];
  onResetFilters?: () => void;
  onGlossarySelect?: (term: string) => void;
  children?: ReactNode;
}

export function ChartTile({
  title,
  result,
  isPending,
  isFetching,
  error,
  onRetry,
  filters = [],
  onResetFilters,
  onGlossarySelect,
  children,
}: ChartTileProps) {
  const apiError = error instanceof ApiError ? error : null;
  const empty =
    result?.state_classification === "true_zero_empty" ||
    (result?.data.row_count === 0 && result !== undefined);
  const stale =
    result?.state_classification === "syncing_stale" ||
    result?.provenance.freshness_status === "stale";

  return (
    <section className="tile" aria-label={title} aria-busy={isFetching}>
      <header className="tile-header">
        <div>
          <h2>{title}</h2>
          {isFetching && result && <span className="state-pill syncing">Updating filters…</span>}
          {stale && <span className="state-pill stale">Data behind freshness target</span>}
        </div>
        {result && (
          <span className={`certification ${result.provenance.certification_tier}`}>
            {certificationLabel(result.provenance.certification_tier)}
          </span>
        )}
        {result && (
          <ProvenancePopover
            provenance={result.provenance}
            warnings={result.ux_warnings ?? []}
            onGlossarySelect={onGlossarySelect}
          />
        )}
      </header>
      {(result?.ux_warnings ?? []).map((warning) => (
        <p className="warning-inline" key={`${warning.code}-${warning.message}`}>{warning.message}</p>
      ))}
      {isPending && <div className="tile-message">Loading verified data…</div>}
      {error && (
        <div className="tile-message error-state" role="alert">
          <strong>We couldn’t load this data.</strong>
          <p>{error.message}</p>
          {result && <p>Showing the previous view; the latest refresh failed.</p>}
          {apiError?.traceId && <small>Support trace: {apiError.traceId}</small>}
          <button type="button" onClick={onRetry}>Retry</button>
        </div>
      )}
      {empty && (
        <div className="tile-message empty-state">
          <strong>No matching records for these filters.</strong>
          {filters.length > 0 && <p>Active filters: {filters.join(", ")}</p>}
          {onResetFilters && filters.length > 0 && (
            <button type="button" onClick={onResetFilters}>Reset filters</button>
          )}
        </div>
      )}
      {!isPending && !empty && result && children}
      {!error && !isPending && !result && (
        <div className="tile-message">No data is available yet.</div>
      )}
    </section>
  );
}
