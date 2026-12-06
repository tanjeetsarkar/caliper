import type { EChartsOption } from "echarts";
import { useEffect, useRef } from "react";

import { echarts } from "./echarts";

const NO_EVENTS: Record<string, (event: unknown) => void> = {};

export function EChartCanvas({
  option,
  onEvents = NO_EVENTS,
  height,
  ariaLabel,
}: {
  option: EChartsOption;
  onEvents?: Record<string, (event: unknown) => void>;
  height: number | string;
  ariaLabel?: string;
}) {
  const element = useRef<HTMLDivElement>(null);
  const instance = useRef<ReturnType<typeof echarts.init> | null>(null);

  useEffect(() => {
    if (!element.current) throw new Error("Chart container is unavailable");
    const dark = Boolean(element.current.closest('[data-theme="dark"]'));
    const chart = echarts.init(element.current, dark ? "dark" : undefined);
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
    const reduceMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const base = { backgroundColor: "transparent", ...option };
    instance.current?.setOption(reduceMotion ? { ...base, animation: false } : base, { notMerge: true });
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

  return <div
    ref={element}
    className="echart"
    style={{ height }}
    role={ariaLabel ? "img" : undefined}
    aria-label={ariaLabel}
    aria-hidden={ariaLabel ? undefined : true}
  />;
}
