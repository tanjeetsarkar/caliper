import type { EChartsOption } from "echarts";
import { useMemo } from "react";

import type { ChartQuery } from "../../api/charts";
import type { QueryResult } from "../../api/query";
import { EChartCanvas } from "../EChartCanvas";
import { categoryLabel, column, columnLabel, formatValue, numberOrNull } from "../data";
import { buildBaseIntent } from "../intent";
import type { VizPlugin, VizRenderProps } from "../types";

type Kind = "line" | "bar" | "area";

export function buildCartesianOption(kind: Kind, result: QueryResult, query: ChartQuery, palette: string[]): EChartsOption {
  const [first, second] = query.dimensions;
  const xValues = first ? column(result, first.name) : [null];
  const categories = [...new Set(xValues.map(categoryLabel))];
  const seriesType = kind === "bar" ? "bar" : "line";
  const base = { type: seriesType, areaStyle: kind === "area" ? { opacity: 0.25 } : undefined, smooth: false };
  let series: EChartsOption["series"];
  if (second && query.metrics.length > 0) {
    const metric = query.metrics[0];
    const groups = [...new Set(column(result, second.name).map(categoryLabel))];
    const values = column(result, metric);
    const groupColumn = column(result, second.name).map(categoryLabel);
    series = groups.map((group) => {
      const data: (number | null)[] = categories.map(() => null);
      xValues.forEach((x, index) => {
        if (groupColumn[index] === group) data[categories.indexOf(categoryLabel(x))] = numberOrNull(values[index]);
      });
      return { ...base, name: group, data, stack: kind === "area" ? "total" : undefined };
    }) as EChartsOption["series"];
  } else {
    series = query.metrics.map((metric) => ({
      ...base,
      name: columnLabel(result, metric),
      data: column(result, metric).map(numberOrNull),
    })) as EChartsOption["series"];
  }
  return {
    color: palette,
    aria: { enabled: true },
    animationDuration: 250,
    tooltip: { trigger: "axis", valueFormatter: (value) => formatValue(value) },
    legend: { type: "scroll", bottom: 0 },
    grid: { left: 56, right: 16, top: 16, bottom: 48, containLabel: false },
    xAxis: { type: "category", data: categories, boundaryGap: kind === "bar" },
    yAxis: { type: "value", axisLabel: { formatter: (value: number) => formatValue(value, true) } },
    series,
  };
}

function cartesianRender(kind: Kind) {
  return function CartesianRender({ result, query, palette, height, onSelect }: VizRenderProps) {
    const option = useMemo(() => buildCartesianOption(kind, result, query, palette), [result, query, palette]);
    const dimension = query.dimensions[0]?.name;
    const events = useMemo(() => ({
      click: (event: unknown) => {
        if (!dimension || !onSelect || typeof event !== "object" || event === null) return;
        const index = (event as { dataIndex?: number }).dataIndex;
        if (typeof index !== "number") return;
        const categories = [...new Set(column(result, dimension).map(categoryLabel))];
        const raw = column(result, dimension).find((value) => categoryLabel(value) === categories[index]);
        if (raw !== undefined && raw !== null) onSelect(dimension, String(raw));
      },
    }), [dimension, onSelect, result]);
    return <EChartCanvas option={option} onEvents={events} height={height} />;
  };
}

const controls = {
  metrics: { min: 1, max: 5 },
  dimensions: { min: 1, max: 2 },
  timeGrain: true,
  hint: "Pick at least one metric and one dimension (a date works best).",
};

export const linePlugin: VizPlugin = {
  type: "line",
  label: "Line",
  description: "Show how a number changes over time.",
  icon: "📈",
  controls,
  buildIntent: buildBaseIntent,
  Render: cartesianRender("line"),
};

export const areaPlugin: VizPlugin = {
  type: "area",
  label: "Area",
  description: "Trend over time with the total stacked by group.",
  icon: "⛰",
  controls,
  buildIntent: buildBaseIntent,
  Render: cartesianRender("area"),
};

export const barPlugin: VizPlugin = {
  type: "bar",
  label: "Bar",
  description: "Compare a number across categories.",
  icon: "📊",
  controls,
  buildIntent: buildBaseIntent,
  Render: cartesianRender("bar"),
};
