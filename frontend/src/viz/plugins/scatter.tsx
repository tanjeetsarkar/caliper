import type { EChartsOption } from "echarts";
import { useMemo } from "react";

import type { ChartQuery } from "../../api/charts";
import type { QueryResult } from "../../api/query";
import { EChartCanvas } from "../EChartCanvas";
import { categoryLabel, column, columnLabel, formatValue, numberOrNull } from "../data";
import { buildBaseIntent } from "../intent";
import type { VizPlugin, VizRenderProps } from "../types";

export function buildScatterOption(result: QueryResult, query: ChartQuery, palette: string[]): EChartsOption {
  const [xMetric, yMetric] = query.metrics;
  const dimension = query.dimensions[0]?.name;
  const xs = column(result, xMetric).map(numberOrNull);
  const ys = column(result, yMetric).map(numberOrNull);
  const names = dimension ? column(result, dimension).map(categoryLabel) : [];
  return {
    color: palette,
    aria: { enabled: true },
    tooltip: {
      trigger: "item",
      formatter: (params: unknown) => {
        const data = (params as { data?: { name?: string; value?: number[] } }).data;
        const [x, y] = data?.value ?? [];
        return `${data?.name ?? ""}<br/>${columnLabel(result, xMetric)}: ${formatValue(x)}<br/>${columnLabel(result, yMetric)}: ${formatValue(y)}`;
      },
    },
    grid: { left: 56, right: 16, top: 16, bottom: 40 },
    xAxis: { type: "value", name: columnLabel(result, xMetric), nameLocation: "middle", nameGap: 28 },
    yAxis: { type: "value", name: columnLabel(result, yMetric) },
    series: [{
      type: "scatter",
      symbolSize: 10,
      data: xs.map((x, index) => ({ name: names[index] ?? "", value: [x, ys[index]] })),
    }],
  };
}

function ScatterRender({ result, query, palette, height, onSelect }: VizRenderProps) {
  const option = useMemo(() => buildScatterOption(result, query, palette), [result, query, palette]);
  const dimension = query.dimensions[0]?.name;
  const events = useMemo(() => ({
    click: (event: unknown) => {
      const name = (event as { data?: { name?: string } }).data?.name;
      if (dimension && name && onSelect) onSelect(dimension, name);
    },
  }), [dimension, onSelect]);
  return <EChartCanvas option={option} onEvents={events} height={height} />;
}

export const scatterPlugin: VizPlugin = {
  type: "scatter",
  label: "Scatter",
  description: "See how two metrics relate, one dot per category.",
  icon: "⁘",
  controls: { metrics: { min: 2, max: 2 }, dimensions: { min: 1, max: 1 }, timeGrain: false, hint: "Pick exactly two metrics and one dimension." },
  buildIntent: buildBaseIntent,
  Render: ScatterRender,
};
