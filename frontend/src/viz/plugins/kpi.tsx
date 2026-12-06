import type { ChartQuery } from "../../api/charts";
import { column, columnLabel, formatValue, numberOrNull } from "../data";
import { buildBaseIntent } from "../intent";
import type { DashboardFilterContext, VizPlugin, VizRenderProps } from "../types";

function KpiRender({ result, query }: VizRenderProps) {
  return (
    <div className="kpi-row">
      {query.metrics.map((metric) => {
        const value = column(result, metric)[0];
        const change = numberOrNull(column(result, `__change_pct_${metric}`)[0] ?? null);
        const direction = result.data.schema.find((item) => item.name === metric)?.direction ?? "higher_is_better";
        const improved = change === null || change === 0 ? null : (change > 0) === (direction === "higher_is_better");
        return (
          <div className="kpi" key={metric}>
            <span className="kpi-label">{columnLabel(result, metric)}</span>
            <span className="kpi-value">{formatValue(value ?? null, true)}</span>
            {change !== null && (
              <span className={`delta ${improved === null ? "neutral" : improved ? "good" : "bad"}`}>
                {change >= 0 ? "▲ +" : "▼ "}{(change * 100).toFixed(1)}%
                <span className="visually-hidden"> {improved ? "(better" : improved === false ? "(worse" : "("} than the previous period)</span>
                <span aria-hidden="true"> vs previous period</span>
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}

export const kpiPlugin: VizPlugin = {
  type: "kpi",
  label: "Big number",
  description: "One headline number, compared with the previous period when a time range is set.",
  icon: "#",
  controls: { metrics: { min: 1, max: 3 }, dimensions: { min: 0, max: 0 }, timeGrain: false, hint: "Pick one to three metrics; big numbers have no grouping." },
  buildIntent: (query: ChartQuery, context?: DashboardFilterContext) => {
    const intent = buildBaseIntent({ ...query, dimensions: [], order_by: [] }, context);
    return { ...intent, comparison: { enabled: Boolean(intent.time_range) && query.comparison?.enabled !== false, mode: "previous_period" } };
  },
  Render: KpiRender,
};
