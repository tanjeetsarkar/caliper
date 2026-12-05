import type { EChartsOption } from "echarts";
import { memo, useMemo, useState } from "react";

import type { QueryResult } from "../../api/client";
import { ChartTile } from "./ChartTile";
import { EChartCanvas } from "./EChartCanvas";

interface CohortPoint {
  origin: string;
  age: number;
  rate: number | null;
  numerator: number | null;
  denominator: number | null;
  count: number | null;
  calendarMonth: string;
}

interface CohortMatrixTileProps {
  result?: QueryResult;
  isPending: boolean;
  isFetching: boolean;
  error: Error | null;
  onRetry: () => void;
  onGlossarySelect?: (term: string) => void;
  onSelectPoint?: (point: {
    metric: string;
    origin_month: string;
    age: number;
    calendar_month: string;
  }) => void;
}

export const CohortMatrixTile = memo(function CohortMatrixTile(props: CohortMatrixTileProps) {
  const [mode, setMode] = useState<"curve" | "triangle">("triangle");
  const [selectedMonth, setSelectedMonth] = useState<string | null>(null);
  const [hoveredMonth, setHoveredMonth] = useState<string | null>(null);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const highlightedMonth = hoveredMonth ?? selectedMonth;
  const points = useMemo(() => readPoints(props.result), [props.result]);
  const threshold =
    props.result?.data.schema.find((column) => column.ratio_parts?.min_sample_size_threshold != null)
      ?.ratio_parts?.min_sample_size_threshold ?? null;
  const { origins, ages, months } = useMemo(() => ({
    origins: [...new Set(points.map((point) => point.origin))].sort(),
    ages: [...new Set(points.map((point) => point.age))].sort((a, b) => a - b),
    months: [...new Set(points.map((point) => point.calendarMonth))].sort(),
  }), [points]);
  const option = useMemo(
    () => buildOption(points, origins, ages, mode, highlightedMonth, threshold),
    [points, origins, ages, mode, highlightedMonth, threshold],
  );
  const selectPoint = (point: CohortPoint) => {
    setSelectedMonth(point.calendarMonth);
    props.onSelectPoint?.({
      metric: "cohort_loss_or_churn_rate",
      origin_month: point.origin,
      age: point.age,
      calendar_month: point.calendarMonth,
    });
  };
  const chartEvents = {
    mouseover: (event: unknown) => setHoveredMonth(readChartPoint(event)?.calendarMonth ?? null),
    globalout: () => setHoveredMonth(null),
    click: (event: unknown) => {
      const point = readChartPoint(event);
      if (point) selectPoint(point);
    },
  };

  return (
    <ChartTile
      title="Cohort health · calendar-month view"
      {...props}
      onResetFilters={undefined}
    >
      <div className="cohort-controls">
        <div className="segmented-control" role="group" aria-label="Cohort visualization">
          <button
            type="button"
            className={mode === "triangle" ? "selected" : ""}
            aria-pressed={mode === "triangle"}
            onClick={() => setMode("triangle")}
          >
            Triangle
          </button>
          <button
            type="button"
            className={mode === "curve" ? "selected" : ""}
            aria-pressed={mode === "curve"}
            onClick={() => setMode("curve")}
          >
            Curves
          </button>
        </div>
        <label className="cohort-month-select">
          Highlight calendar month
          <select
            value={selectedMonth ?? ""}
            onChange={(event) => setSelectedMonth(event.currentTarget.value || null)}
          >
            <option value="">None</option>
            {months.map((month) => <option key={month} value={month}>{month}</option>)}
          </select>
        </label>
        <span className="muted" aria-live="polite">
          {highlightedMonth ? `Diagonal: ${highlightedMonth}` : "Hover to follow a calendar-month diagonal"}
        </span>
      </div>
      <EChartCanvas
        option={option}
        onEvents={chartEvents}
        height={mode === "triangle" ? 420 : 360}
        ariaLabel="Cohort performance chart"
      />
      <p className="chart-footnote">
        {threshold !== null && <>Points with fewer than {threshold} accounts are dimmed. </>}
        Hover or select a point for the exact rate,
        numerator, denominator, and sample size.
      </p>
      <details className="cohort-data" onToggle={(event) => setDetailsOpen(event.currentTarget.open)}>
        <summary>View cohort point details and annotate</summary>
        {detailsOpen && (
          <div className="table-scroll">
            <table aria-label="Cohort point details">
              <thead>
                <tr><th>Origin</th><th>Age</th><th>Calendar month</th><th>Rate</th>
                  <th>Numerator</th><th>Denominator</th><th>N</th><th>Sample</th></tr>
              </thead>
              <tbody>
                {points.map((point) => (
                  <tr key={`${point.origin}-${point.age}`}>
                    <td>
                      <button
                        type="button"
                        aria-label={`${point.origin}, age ${point.age}`}
                        onFocus={() => setHoveredMonth(point.calendarMonth)}
                        onBlur={() => setHoveredMonth(null)}
                        onClick={() => selectPoint(point)}
                      >
                        {point.origin}
                      </button>
                    </td>
                    <td>{point.age}</td><td>{point.calendarMonth}</td><td>{formatPercent(point.rate)}</td>
                    <td>{formatNumber(point.numerator)}</td><td>{formatNumber(point.denominator)}</td>
                    <td>{formatNumber(point.count)}</td>
                    <td>{isLowSample(point, threshold) ? "Low N" : point.count === null ? "Unknown" : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </details>
    </ChartTile>
  );
});

function readPoints(result?: QueryResult): CohortPoint[] {
  if (!result) return [];
  const { columns } = result.data;
  const origins = columns.origin_month ?? [];
  const ages = columns.__cohort_age__ ?? [];
  const rates = columns.cohort_loss_or_churn_rate ?? [];
  const nums = columns.__num_cohort_loss_or_churn_rate ?? [];
  const dens = columns.__den_cohort_loss_or_churn_rate ?? [];
  const counts = columns.__n_cohort_loss_or_churn_rate ?? [];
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

function buildOption(
  points: CohortPoint[],
  origins: string[],
  ages: number[],
  mode: "curve" | "triangle",
  highlightedMonth: string | null,
  threshold: number | null,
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
              color: onDiagonal ? "#c27b25" : "#536c85",
              borderColor: onDiagonal ? "#c27b25" : "#536c85",
              borderWidth: onDiagonal || lowSample ? 2 : 0,
              borderType: lowSample ? "dotted" : "solid",
            },
          };
        }),
        lineStyle: { width: 1.5, color: "#8193a6" },
        itemStyle: { color: "#536c85" },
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
      inRange: { color: ["#edf2f5", "#9aaebe", "#536c85"] },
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
            borderColor: onDiagonal ? "#c27b25" : "transparent",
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
