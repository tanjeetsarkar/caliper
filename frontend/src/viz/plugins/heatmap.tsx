import type { EChartsOption } from "echarts";
import { useMemo } from "react";

import type { ChartQuery } from "../../api/charts";
import type { QueryResult } from "../../api/query";
import { EChartCanvas } from "../EChartCanvas";
import { categoryLabel, column, formatValue, numberOrNull } from "../data";
import { buildBaseIntent } from "../intent";
import type { VizPlugin, VizRenderProps } from "../types";

export function buildHeatmapOption(result: QueryResult, query: ChartQuery, palette: string[]): EChartsOption {
  const [xDimension, yDimension] = query.dimensions;
  const xs = column(result, xDimension?.name ?? "").map(categoryLabel);
  const ys = column(result, yDimension?.name ?? "").map(categoryLabel);
  const values = column(result, query.metrics[0]).map(numberOrNull);
  const xCategories = [...new Set(xs)];
  const yCategories = [...new Set(ys)];
  const numeric = values.filter((value): value is number => value !== null);
  return {
    aria: { enabled: true },
    tooltip: { trigger: "item", valueFormatter: (value) => formatValue(value) },
    grid: { left: 96, right: 16, top: 16, bottom: 64 },
    xAxis: { type: "category", data: xCategories },
    yAxis: { type: "category", data: yCategories },
    visualMap: {
      min: numeric.length ? Math.min(...numeric) : 0,
      max: numeric.length ? Math.max(...numeric) : 1,
      calculable: true,
      orient: "horizontal",
      left: "center",
      bottom: 0,
      inRange: { color: ["#f2f5f7", palette[0]] },
    },
    series: [{
      type: "heatmap",
      data: xs.map((x, index) => [xCategories.indexOf(x), yCategories.indexOf(ys[index]), values[index]]),
      emphasis: { itemStyle: { borderColor: "#000", borderWidth: 1 } },
    }],
  };
}

function HeatmapRender({ result, query, palette, height }: VizRenderProps) {
  const option = useMemo(() => buildHeatmapOption(result, query, palette), [result, query, palette]);
  return <EChartCanvas option={option} height={height} />;
}

export const heatmapPlugin: VizPlugin = {
  type: "heatmap",
  label: "Heatmap",
  description: "Spot patterns across two dimensions using colour intensity.",
  icon: "▦",
  controls: { metrics: { min: 1, max: 1 }, dimensions: { min: 2, max: 2 }, timeGrain: true, hint: "Pick one metric and two dimensions." },
  buildIntent: buildBaseIntent,
  Render: HeatmapRender,
};
