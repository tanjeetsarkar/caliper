import type { EChartsOption } from "echarts";
import { useMemo, useState } from "react";

import type { ChartQuery } from "../../api/charts";
import type { QueryResult } from "../../api/query";
import { EChartCanvas } from "../EChartCanvas";
import { buildBaseIntent } from "../intent";
import type { DashboardFilterContext, VizPlugin, VizRenderProps } from "../types";

interface CohortPoint {
  origin: string;
  age: number;
  rate: number | null;
  numerator: number | null;
  denominator: number | null;
  count: number | null;
  calendarMonth: string;
}

function CohortRender({ result, query, palette, height }: VizRenderProps) {
  const [mode, setMode] = useState<"curve" | "triangle">("triangle");
  const [hoveredMonth, setHoveredMonth] = useState<string | null>(null);
  const [selectedMonth, setSelectedMonth] = useState<string | null>(null);
  const highlightedMonth = hoveredMonth ?? selectedMonth;
  const origin = query.dimensions[0]?.name ?? "";
  const metric = query.metrics[0];
  const points = useMemo(() => readPoints(result, origin, metric), [result, origin, metric]);
  const threshold =
    result.data.schema.find((item) => item.ratio_parts?.min_sample_size_threshold != null)
      ?.ratio_parts?.min_sample_size_threshold ?? null;
  const origins = useMemo(() => [...new Set(points.map((point) => point.origin))].sort(), [points]);
  const ages = useMemo(() => [...new Set(points.map((point) => point.age))].sort((a, b) => a - b), [points]);
  const option = useMemo(
    () => buildCohortOption(points, origins, ages, mode, highlightedMonth, threshold, palette),
    [points, origins, ages, mode, highlightedMonth, threshold, palette],
  );
  const events = useMemo(() => ({
    mouseover: (event: unknown) => setHoveredMonth(readChartPoint(event)?.calendarMonth ?? null),
    globalout: () => setHoveredMonth(null),
    click: (event: unknown) => setSelectedMonth(readChartPoint(event)?.calendarMonth ?? null),
  }), []);
  return (
    <div className="cohort">
      <div className="segmented" role="group" aria-label="Cohort view">
        <button type="button" aria-pressed={mode === "triangle"} onClick={() => setMode("triangle")}>Triangle</button>
        <button type="button" aria-pressed={mode === "curve"} onClick={() => setMode("curve")}>Curves</button>
        <span className="hint" aria-live="polite">
          {highlightedMonth ? `Highlighting calendar month ${highlightedMonth}` : "Hover a cell to follow its calendar month."}
        </span>
      </div>
      <EChartCanvas option={option} onEvents={events} height={height} />
      {threshold !== null && <p className="hint">Cells with fewer than {threshold} accounts are dimmed.</p>}
    </div>
  );
}

export const cohortPlugin: VizPlugin = {
  type: "cohort",
  label: "Cohort matrix",
  description: "Compare groups that started in the same month as they age.",
  icon: "◿",
  controls: {
    metrics: { min: 1, max: 1 },
    dimensions: { min: 1, max: 1 },
    timeDimension: true,
    timeGrain: false,
    hint: "Pick one rate metric and the cohort start date (a time dimension).",
  },
  buildIntent: (query: ChartQuery, context?: DashboardFilterContext) => {
    const origin = query.dimensions[0]?.name ?? "";
    const intent = buildBaseIntent(
      { ...query, dimensions: [{ name: origin, granularity: "month" }, { name: "__cohort_age__", granularity: null }], order_by: [] },
      context,
    );
    return { ...intent, time_range: null, comparison: { enabled: false, mode: "previous_period" }, as_of_date: new Date().toISOString().slice(0, 10) };
  },
  Render: CohortRender,
};

export function readPoints(result: QueryResult, origin: string, metric: string): CohortPoint[] {
  const { columns } = result.data;
  const origins = columns[origin] ?? [];
  const ages = columns.__cohort_age__ ?? [];
  const rates = columns[metric] ?? [];
  const nums = columns[`__num_${metric}`] ?? [];
  const dens = columns[`__den_${metric}`] ?? [];
  const counts = columns[`__n_${metric}`] ?? [];
  return origins.flatMap((origin, index) => {
    const originMonth = typeof origin === "string" ? origin.slice(0, 7) : "";
    const age = ages[index];
    if (
      !/^\d{4}-(0[1-9]|1[0-2])$/.test(originMonth) ||
      typeof age !== "number" ||
      !Number.isInteger(age) ||
      age < 0
    ) return [];
    return [{
      origin: originMonth,
      age,
      rate: typeof rates[index] === "number" ? rates[index] : null,
      numerator: typeof nums[index] === "number" ? nums[index] : null,
      denominator: typeof dens[index] === "number" ? dens[index] : null,
      count: typeof counts[index] === "number" ? counts[index] : null,
      calendarMonth: addMonths(originMonth, age),
    }];
  });
}

function addMonths(month: string, offset: number): string {
  const [year, value] = month.split("-").map(Number);
  const index = year * 12 + value - 1 + offset;
  const nextYear = Math.floor(index / 12);
  return `${nextYear}-${String((index % 12) + 1).padStart(2, "0")}`;
}

export function buildCohortOption(
  points: CohortPoint[],
  origins: string[],
  ages: number[],
  mode: "curve" | "triangle",
  highlightedMonth: string | null,
  threshold: number | null,
  palette: string[],
): EChartsOption {
  const tooltip = {
    trigger: "item" as const,
    formatter: (params: unknown) => {
      const point = readChartPoint(params);
      if (!point) return "";
      return [
        `<strong>${point.origin} · Age ${point.age}</strong>`,
        `Calendar month: ${point.calendarMonth}`,
        `Rate: ${formatPercent(point.rate)}`,
        `Numerator: ${formatNumber(point.numerator)}`,
        `Denominator: ${formatNumber(point.denominator)}`,
        `N: ${formatNumber(point.count)}`,
      ].join("<br/>");
    },
  };

  if (mode === "curve") {
    const pointsByOriginAndAge = new Map(
      points.map((point) => [`${point.origin}:${point.age}`, point]),
    );
    return {
      animationDuration: 200,
      tooltip,
      legend: { type: "scroll", bottom: 0 },
      grid: { left: 58, right: 24, top: 24, bottom: 72 },
      xAxis: { type: "category", name: "Age (months)", data: ages },
      yAxis: { type: "value", axisLabel: { formatter: (value: number) => `${(value * 100).toFixed(0)}%` } },
      series: origins.map((origin) => ({
        name: origin,
        type: "line",
        connectNulls: false,
        data: ages.map((age) => {
          const point = pointsByOriginAndAge.get(`${origin}:${age}`);
          if (!point || point.rate === null) return null;
          const lowSample = isLowSample(point, threshold);
          const onDiagonal = highlightedMonth === point.calendarMonth;
          return {
            value: [ages.indexOf(age), point.rate],
            symbol: lowSample ? "emptyCircle" : "circle",
            symbolSize: onDiagonal ? 11 : lowSample ? 5 : 7,
            origin: point.origin,
            age: point.age,
            calendarMonth: point.calendarMonth,
            rate: point.rate,
            numerator: point.numerator,
            denominator: point.denominator,
            count: point.count,
            itemStyle: {
              opacity: lowSample ? 0.4 : 1,
              color: onDiagonal ? palette[1] : palette[0],
              borderColor: onDiagonal ? palette[1] : palette[0],
              borderWidth: onDiagonal || lowSample ? 2 : 0,
              borderType: lowSample ? "dotted" : "solid",
            },
          };
        }),
        lineStyle: { width: 1.5, color: "#8193a6" },
        itemStyle: { color: palette[0] },
      })),
    };
  }

  const originIndex = new Map(origins.map((origin, index) => [origin, index]));
  const ageIndex = new Map(ages.map((age, index) => [age, index]));
  return {
    animationDuration: 200,
    tooltip,
    grid: { left: 72, right: 30, top: 24, bottom: 42 },
    xAxis: { type: "category", name: "Age (months)", data: ages },
    yAxis: { type: "category", name: "Origin cohort", data: origins },
    visualMap: {
      min: 0,
      max: 0.35,
      calculable: true,
      orient: "horizontal",
      left: "center",
      bottom: 0,
      inRange: { color: ["#edf2f5", "#9aaebe", palette[0]] },
    },
    series: [{
      type: "heatmap",
      data: points.flatMap((point) => {
        const x = ageIndex.get(point.age);
        const y = originIndex.get(point.origin);
        if (x === undefined || y === undefined || point.rate === null) return [];
        const lowSample = isLowSample(point, threshold);
        const onDiagonal = highlightedMonth === point.calendarMonth;
        return [{
          value: [x, y, point.rate],
          origin: point.origin,
          age: point.age,
          rate: point.rate,
          numerator: point.numerator,
          denominator: point.denominator,
          count: point.count,
          calendarMonth: point.calendarMonth,
          itemStyle: {
            opacity: lowSample ? 0.32 : 1,
            borderColor: onDiagonal ? palette[1] : "transparent",
            borderWidth: onDiagonal ? 2 : 0,
          },
        }];
      }),
      emphasis: { itemStyle: { borderColor: "#22384d", borderWidth: 2 } },
    }],
  };
}

function readChartPoint(value: unknown): CohortPoint | null {
  if (typeof value !== "object" || value === null || !("data" in value)) return null;
  const data = value.data;
  if (typeof data !== "object" || data === null) return null;
  const item = data as Partial<CohortPoint>;
  if (
    typeof item.origin !== "string" ||
    typeof item.age !== "number" ||
    typeof item.calendarMonth !== "string"
  ) return null;
  return {
    origin: item.origin,
    age: item.age,
    calendarMonth: item.calendarMonth,
    rate: typeof item.rate === "number" ? item.rate : null,
    numerator: typeof item.numerator === "number" ? item.numerator : null,
    denominator: typeof item.denominator === "number" ? item.denominator : null,
    count: typeof item.count === "number" ? item.count : null,
  };
}

function isLowSample(point: CohortPoint, threshold: number | null): boolean {
  return threshold !== null && point.count !== null && point.count < threshold;
}

function formatPercent(value: number | null): string {
  return value === null
    ? "n/a"
    : `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 }).format(value * 100)}% (${value})`;
}

function formatNumber(value: number | null): string {
  return value === null
    ? "n/a"
    : new Intl.NumberFormat(undefined, { maximumFractionDigits: 20 }).format(value);
}
