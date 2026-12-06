import type { EChartsOption } from "echarts";
import { useMemo } from "react";

import type { ChartQuery } from "../../api/charts";
import type { QueryResult } from "../../api/query";
import { EChartCanvas } from "../EChartCanvas";
import { categoryLabel, column, formatValue, numberOrNull, readClickName } from "../data";
import { buildBaseIntent } from "../intent";
import type { VizPlugin, VizRenderProps } from "../types";

export function buildPieOption(result: QueryResult, query: ChartQuery, palette: string[]): EChartsOption {
  const dimension = query.dimensions[0]?.name ?? "";
  const names = column(result, dimension).map(categoryLabel);
  const values = column(result, query.metrics[0]).map(numberOrNull);
  return {
    color: palette,
    aria: { enabled: true },
    tooltip: { trigger: "item", valueFormatter: (value) => formatValue(value) },
    legend: { type: "scroll", bottom: 0 },
    series: [{
      type: "pie",
      radius: ["35%", "70%"],
      data: names.flatMap((name, index) => (values[index] === null ? [] : [{ name, value: values[index] as number }])),
      label: { formatter: "{b}: {d}%" },
    }],
  };
}

function PieRender({ result, query, palette, height, onSelect }: VizRenderProps) {
  const option = useMemo(() => buildPieOption(result, query, palette), [result, query, palette]);
  const dimension = query.dimensions[0]?.name;
  const events = useMemo(() => ({
    click: (event: unknown) => {
      const name = readClickName(event);
      if (dimension && name && onSelect) onSelect(dimension, name);
    },
  }), [dimension, onSelect]);
  return <EChartCanvas option={option} onEvents={events} height={height} />;
}

export const piePlugin: VizPlugin = {
  type: "pie",
  label: "Pie",
  description: "Show each category's share of a total. Best with a few categories.",
  icon: "🥧",
  controls: { metrics: { min: 1, max: 1 }, dimensions: { min: 1, max: 1 }, timeGrain: false, hint: "Pick one metric and one dimension." },
  buildIntent: buildBaseIntent,
  Render: PieRender,
};
