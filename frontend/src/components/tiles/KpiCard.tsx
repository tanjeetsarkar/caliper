import { ApiError, type QueryResult } from "../../api/client";
import { certificationLabel, ProvenancePopover } from "./ProvenancePopover";

interface KpiCardProps {
  title: string;
  metric: string;
  result?: QueryResult;
  direction: "higher_is_better" | "lower_is_better";
  isPending: boolean;
  isFetching: boolean;
  error: Error | null;
  onRetry: () => void;
  trend?: number[];
  onGlossarySelect?: (term: string) => void;
}

export function KpiCard({
  title,
  metric,
  result,
  direction,
  isPending,
  isFetching,
  error,
  onRetry,
  trend = [],
  onGlossarySelect,
}: KpiCardProps) {
  const index = result?.data.schema.findIndex((column) => column.name === metric) ?? -1;
  const value = index >= 0 ? result?.data.columns[metric]?.[0] : undefined;
  const change = result?.data.columns[`__change_pct_${metric}`]?.[0];
  const numericChange = typeof change === "number" ? change : null;
  const stale =
    result?.state_classification === "syncing_stale" ||
    result?.provenance.freshness_status === "stale";
  const empty = result?.state_classification === "true_zero_empty" || result?.data.row_count === 0;
  const improved =
    numericChange === null || numericChange === 0
      ? null
      : (numericChange > 0) === (direction === "higher_is_better");

  return (
    <article className={`kpi-card${isFetching ? " is-refreshing" : ""}`}>
      <div className="kpi-topline">
        <span className="eyebrow">{title}</span>
        {result && (
          <span className={`certification ${result.provenance.certification_tier}`}>
            {certificationLabel(result.provenance.certification_tier)}
          </span>
        )}
        {stale && <span className="state-pill stale">Showing cached data</span>}
        {isFetching && result && <span className="state-pill syncing">Updating…</span>}
        {result && (
          <ProvenancePopover
            provenance={result.provenance}
            warnings={result.ux_warnings ?? []}
            onGlossarySelect={onGlossarySelect}
          />
        )}
      </div>
      {(result?.ux_warnings ?? []).map((warning) => (
        <p className="warning-inline" key={`${warning.code}-${warning.message}`}>{warning.message}</p>
      ))}
      {isPending && <p className="kpi-value skeleton">Loading</p>}
      {error && (
        <div className="kpi-error" role="alert">
          <div>
            <span>{error.message}</span>
            {result && <small>Showing the previous view.</small>}
            {error instanceof ApiError && error.traceId && <small>Support trace: {error.traceId}</small>}
          </div>
          <button type="button" onClick={onRetry}>Retry</button>
        </div>
      )}
      {!isPending && (!error || result) && (
        <>
          {empty ? (
            <p className="kpi-value empty-kpi">No matching records</p>
          ) : (
            <>
              <p className="kpi-value">{formatValue(value)}</p>
              <div className="kpi-bottomline">
                <Sparkline values={trend} />
                <span className={improved === null ? "delta neutral" : improved ? "delta good" : "delta bad"}>
                  {numericChange === null ? "No comparison" : `${numericChange >= 0 ? "+" : ""}${(numericChange * 100).toFixed(1)}%`}
                </span>
                <span className="muted">vs. previous period</span>
              </div>
            </>
          )}
        </>
      )}
    </article>
  );
}

function Sparkline({ values }: { values: number[] }) {
  if (values.length < 2) return <span className="sparkline-placeholder" aria-hidden="true" />;
  const minimum = Math.min(...values);
  const range = Math.max(...values) - minimum || 1;
  const points = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * 64;
      const y = 22 - ((value - minimum) / range) * 18;
      return `${x},${y}`;
    })
    .join(" ");
  return (
    <svg className="sparkline" viewBox="0 0 64 24" role="img" aria-label="Recent metric trend">
      <polyline points={points} fill="none" stroke="#71889b" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function formatValue(value: unknown): string {
  if (typeof value !== "number") return value == null ? "—" : String(value);
  return new Intl.NumberFormat(undefined, {
    maximumFractionDigits: 0,
    notation: Math.abs(value) >= 1_000_000 ? "compact" : "standard",
  }).format(value);
}
