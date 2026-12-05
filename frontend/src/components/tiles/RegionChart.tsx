import type { EChartsOption } from "echarts";
import { memo, useMemo } from "react";

import type { QueryResult } from "../../api/client";
import { EChartCanvas } from "./EChartCanvas";

export default memo(function RegionChart({
  result,
  onSelect,
}: {
  result?: QueryResult;
  onSelect: (region: string) => void;
}) {
  const regions = result?.data.columns.region ?? [];
  const revenue = result?.data.columns.revenue ?? [];
  const option: EChartsOption = {
    animationDuration: 250,
    tooltip: { trigger: "axis" },
    grid: { left: 58, right: 24, top: 24, bottom: 36 },
    xAxis: {
      type: "category",
      data: regions.map(String),
      axisLabel: { color: "#7d8a98", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      axisLabel: {
        color: "#7d8a98",
        formatter: (value: number) => new Intl.NumberFormat(undefined, { notation: "compact" }).format(value),
      },
      splitLine: { lineStyle: { color: "#edf0f3" } },
    },
    series: [{
      type: "bar",
      data: revenue.map((value) => (typeof value === "number" ? value : null)),
      barMaxWidth: 42,
      itemStyle: { color: "#6d8499", borderRadius: [5, 5, 0, 0] },
      emphasis: { itemStyle: { color: "#c27b25" } },
    }],
  };
  const onEvents = useMemo(() => ({
    click: (event: unknown) => {
      if (typeof event !== "object" || event === null || !("name" in event)) return;
      if (typeof event.name === "string") onSelect(event.name);
    },
  }), [onSelect]);
  return (
    <div className="chart-click-area" aria-label="Revenue by region; select a bar to filter">
      <EChartCanvas option={option} onEvents={onEvents} height={280} />
    </div>
  );
});
