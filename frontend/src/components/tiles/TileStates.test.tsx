import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../api/client";
import { queryResult } from "../../test/fixtures";
import { ChartTile } from "./ChartTile";
import { KpiCard } from "./KpiCard";

afterEach(cleanup);

describe("tile states", () => {
  it("distinguishes a numeric zero, empty data, and an error with a support trace", () => {
    const zero = queryResult(0);
    const props = {
      title: "Revenue",
      metric: "revenue",
      direction: "higher_is_better" as const,
      isPending: false,
      isFetching: false,
      error: null,
      onRetry: vi.fn(),
    };
    const { container, rerender } = render(<KpiCard {...props} result={zero} />);
    expect(screen.getByText("0")).toBeTruthy();
    expect(container.querySelector(".kpi-topline > .certification")?.textContent).toBe("Certified");
    expect(screen.queryByText("No matching records")).toBeNull();

    const empty = queryResult();
    empty.state_classification = "true_zero_empty";
    empty.data.row_count = 0;
    empty.data.columns.revenue = [];
    rerender(<KpiCard {...props} result={empty} />);
    expect(screen.getByText("No matching records")).toBeTruthy();

    rerender(<KpiCard {...props} result={zero} error={new ApiError("Timed out", 504, "trace-123")} />);
    expect(screen.getByText(/trace-123/)).toBeTruthy();
    expect(screen.getByText("0")).toBeTruthy();
  });

  it("keeps a readable prior chart during refresh and a failed refresh", () => {
    const props = {
      title: "Region",
      result: queryResult(),
      isPending: false,
      isFetching: true,
      error: null,
      onRetry: vi.fn(),
    };
    const { container, rerender } = render(<ChartTile {...props}><p>Chart contents</p></ChartTile>);
    expect(screen.getByText("Updating filters…")).toBeTruthy();
    expect(container.querySelector(".tile-header > .certification")?.textContent).toBe("Certified");
    expect(screen.getByText("Chart contents")).toBeTruthy();
    rerender(
      <ChartTile {...props} isFetching={false} error={new ApiError("Timed out", 504, "trace-456")}>
        <p>Chart contents</p>
      </ChartTile>,
    );
    expect(screen.getByText(/trace-456/)).toBeTruthy();
    expect(screen.getByText("Chart contents")).toBeTruthy();
  });
});
