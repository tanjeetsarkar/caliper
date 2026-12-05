import type { EChartsOption } from "echarts";
import { useEffect, useRef } from "react";

import { echarts } from "./chartSetup";

export function EChartCanvas({
  option,
  onEvents,
  height,
  ariaLabel,
}: {
  option: EChartsOption;
  onEvents: Record<string, (event: unknown) => void>;
  height: number;
  ariaLabel?: string;
}) {
  const element = useRef<HTMLDivElement>(null);
  const instance = useRef<ReturnType<typeof echarts.init> | null>(null);

  useEffect(() => {
    if (!element.current) throw new Error("Chart container is unavailable");
    const chart = echarts.init(element.current);
    instance.current = chart;
    const observer = new ResizeObserver(() => {
      if (!chart.isDisposed()) chart.resize();
    });
    observer.observe(element.current);
    return () => {
      observer.disconnect();
      instance.current = null;
      chart.dispose();
    };
  }, []);

  useEffect(() => {
    instance.current?.setOption(option, { notMerge: true });
  }, [option]);

  useEffect(() => {
    const chart = instance.current;
    if (!chart) return;
    for (const [name, handler] of Object.entries(onEvents)) chart.on(name, handler);
    return () => {
      if (chart.isDisposed()) return;
      for (const [name, handler] of Object.entries(onEvents)) chart.off(name, handler);
    };
  }, [onEvents]);

  return <div ref={element} style={{ height }} aria-label={ariaLabel} />;
}
