import { act, cleanup, render } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, expect, it, vi } from "vitest";

import { queryResult } from "../../test/fixtures";
import { EChartCanvas } from "./EChartCanvas";
import RegionChart from "./RegionChart";

const charts = vi.hoisted(() => ({
  instances: [] as {
    setOption: ReturnType<typeof vi.fn>;
    on: ReturnType<typeof vi.fn>;
    off: ReturnType<typeof vi.fn>;
    resize: ReturnType<typeof vi.fn>;
    dispose: ReturnType<typeof vi.fn>;
    isDisposed: ReturnType<typeof vi.fn>;
  }[],
}));

vi.mock("./chartSetup", () => ({
  echarts: {
    init: () => {
      let disposed = false;
      const chart = {
        setOption: vi.fn(),
        on: vi.fn(),
        off: vi.fn(),
        resize: vi.fn(),
        dispose: vi.fn(() => { disposed = true; }),
        isDisposed: vi.fn(() => disposed),
      };
      charts.instances.push(chart);
      return chart;
    },
  },
}));

afterEach(() => {
  cleanup();
  charts.instances.length = 0;
  vi.unstubAllGlobals();
});

it("recreates safely in strict mode and cleans up listeners and resize callbacks", () => {
  const observers: { callback: () => void; disconnect: ReturnType<typeof vi.fn> }[] = [];
  vi.stubGlobal("ResizeObserver", class {
    disconnect = vi.fn();
    observe = vi.fn();
    constructor(callback: () => void) {
      observers.push({ callback, disconnect: this.disconnect });
    }
  });
  const click = vi.fn();
  const firstOption = { series: [] };
  const nextOption = { title: { text: "Updated" }, series: [] };
  const view = render(
    <StrictMode><EChartCanvas option={firstOption} onEvents={{ click }} height={280} /></StrictMode>,
  );
  expect(charts.instances).toHaveLength(2);
  expect(charts.instances[0].dispose).toHaveBeenCalledOnce();
  const active = charts.instances[1];
  expect(active.setOption).toHaveBeenCalledWith(firstOption, { notMerge: true });
  expect(active.on).toHaveBeenCalledWith("click", click);

  const nextClick = vi.fn();
  view.rerender(
    <StrictMode><EChartCanvas option={nextOption} onEvents={{ click: nextClick }} height={360} /></StrictMode>,
  );
  expect(active.setOption).toHaveBeenCalledWith(nextOption, { notMerge: true });
  expect(active.off).toHaveBeenCalledWith("click", click);
  expect(active.on).toHaveBeenCalledWith("click", nextClick);
  act(() => observers[1].callback());
  expect(active.resize).toHaveBeenCalledOnce();

  view.unmount();
  expect(active.dispose).toHaveBeenCalledOnce();
  expect(observers[1].disconnect).toHaveBeenCalledOnce();
  act(() => observers[1].callback());
  expect(active.resize).toHaveBeenCalledOnce();
});

it("updates the region chart only when its result changes", () => {
  vi.stubGlobal("ResizeObserver", class {
    disconnect() {}
    observe() {}
  });
  const onSelect = vi.fn();
  const result = queryResult();
  result.data.columns.region = ["north"];
  const view = render(<RegionChart result={result} onSelect={onSelect} />);
  const chart = charts.instances[0];
  expect(chart.setOption).toHaveBeenCalledOnce();

  view.rerender(<RegionChart result={result} onSelect={onSelect} />);
  expect(chart.setOption).toHaveBeenCalledOnce();

  const next = {
    ...result,
    data: { ...result.data, columns: { ...result.data.columns, region: ["south"] } },
  };
  view.rerender(<RegionChart result={next} onSelect={onSelect} />);
  expect(chart.setOption).toHaveBeenCalledTimes(2);
  const click = chart.on.mock.calls.find(([name]) => name === "click")?.[1];
  act(() => click({ name: "south" }));
  expect(onSelect).toHaveBeenCalledWith("south");
});
