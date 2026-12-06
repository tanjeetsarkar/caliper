import { useMemo, useRef, useState, type ReactNode } from "react";

import type { ChartQuery, VizType } from "../api/charts";
import { downloadText } from "../api/client";
import { humanError } from "../api/errors";
import { exportCsv } from "../api/query";
import { useAuth } from "../auth/AuthContext";
import { useOverflow } from "../hooks/useOverflow";
import { useQueryIntent } from "../hooks/useQueryIntent";
import { ErrorNotice } from "../ui/ErrorNotice";
import { useToast } from "../ui/Toast";
import { DataTable } from "./DataTable";
import { describeResult } from "./data";
import { ExplainDrawer } from "./ExplainDrawer";
import { getViz } from "./registry";
import { THEMES } from "./themes";
import type { DashboardFilterContext } from "./types";

export interface ChartCardProps {
  title: string;
  description?: string;
  vizType: VizType;
  query: ChartQuery;
  options?: Record<string, unknown>;
  context?: DashboardFilterContext;
  palette?: string[];
  height?: number | string;
  headingLevel?: 2 | 3;
  onSelect?: (dimension: string, value: string) => void;
  /** Extra toolbar actions (e.g. "Edit"). */
  actions?: ReactNode;
  /** Extra content inside the "Explain this number" drawer (e.g. notes). */
  explainExtra?: ReactNode;
}

export function ChartCard({
  title, description, vizType, query, options = {}, context, palette = THEMES.default.palette,
  height = 280, headingLevel = 3, onSelect, actions, explainExtra,
}: ChartCardProps) {
  const plugin = getViz(vizType);
  const intent = useMemo(() => plugin.buildIntent(query, context), [plugin, query, context]);
  const result = useQueryIntent(intent);
  const auth = useAuth();
  const toast = useToast();
  const [showTable, setShowTable] = useState(false);
  const [explainOpen, setExplainOpen] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const figureRef = useRef<HTMLElement>(null);
  const figureScrolls = useOverflow(figureRef);
  const data = result.data;
  const empty = data && (data.state_classification === "true_zero_empty" || data.data.row_count === 0);
  const stale = data?.state_classification === "syncing_stale" || data?.provenance.freshness_status === "stale";
  const Heading = headingLevel === 2 ? "h2" : "h3";
  const Render = plugin.Render;

  const download = async () => {
    setDownloading(true);
    try {
      const csv = await exportCsv({ ...intent, client_request_id: crypto.randomUUID(), source_surface: "csv_export" });
      downloadText(csv, `${title.replace(/[^\w-]+/g, "_") || "chart"}.csv`, "text/csv");
      toast({ title: "CSV downloaded", description: title });
    } catch (error) {
      toast({ title: "Couldn't download CSV", description: humanError(error, "download CSV files", "Analyst").message, tone: "error" });
    } finally {
      setDownloading(false);
    }
  };

  return (
    <section className="chart-card" aria-label={title} aria-busy={result.isFetching}>
      <header className="chart-card-header">
        <div className="chart-card-title">
          <Heading>{title}</Heading>
          {description && <p className="hint">{description}</p>}
        </div>
        <div className="chart-card-actions">
          {result.isFetching && data && <span className="pill">Updating…</span>}
          {stale && <span className="pill warning">Showing cached data</span>}
          {data && (
            <>
              <button type="button" className="button small" onClick={() => setExplainOpen(true)} aria-label={`Explain this number: ${title}`}>
                Explain
              </button>
              <button type="button" className="button small" aria-pressed={showTable} onClick={() => setShowTable(!showTable)}>
                View as table
              </button>
              {auth.can("analyst") && (
                <button type="button" className="button small" onClick={() => void download()} disabled={downloading}>
                  {downloading ? "Preparing…" : "Download CSV"}
                </button>
              )}
            </>
          )}
          {actions}
        </div>
      </header>
      <div className="chart-card-body">
        {result.isPending && <div className="skeleton" role="status">Loading…</div>}
        {result.error && (
          <ErrorNotice error={result.error} action="view this chart" onRetry={() => void result.refetch()} />
        )}
        {(data?.ux_warnings ?? []).map((warning) => (
          <p className="hint warning-text" key={`${warning.code}-${warning.message}`}>{warning.message}</p>
        ))}
        {data && empty && <p className="empty-chart">No data matches these filters.</p>}
        {data && !empty && (
          <figure
            ref={figureRef}
            className="chart-figure"
            aria-label={describeResult(plugin.label, data, query)}
            tabIndex={figureScrolls ? 0 : undefined}
          >
            {showTable ? (
              <DataTable result={data} caption={title} />
            ) : (
              <Render result={data} query={query} options={options} palette={palette} height={height} onSelect={onSelect} />
            )}
          </figure>
        )}
      </div>
      {data && (
        <ExplainDrawer
          open={explainOpen}
          onOpenChange={setExplainOpen}
          title={title}
          provenance={data.provenance}
          warnings={data.ux_warnings ?? []}
        >
          {explainExtra}
        </ExplainDrawer>
      )}
    </section>
  );
}
